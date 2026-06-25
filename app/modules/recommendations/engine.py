"""
Recommendation engine.

Dynamic mode:  local index search (0 HTTP) → parallel metrics fetch → best performer
               matched to same category AND same plan type (Growth vs IDCW).
Manual mode:   reads data/recommendation_lists/manual_recommendations.json.
Override:      distributor can pin any recommendation from the dashboard.
"""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

from app.config import RECOMMENDATION_MODE, RECOMMENDATION_LISTS_DIR
from app.modules.funds.fund_index import local_search
from app.modules.funds.fund_matcher import detect_plan_type
from app.modules.funds.mfapi_client import fetch_fund_data
from app.modules.funds.metrics_calculator import compute_metrics
from app.modules.storage.fund_cache_store import get_cached_fund, save_cached_fund
from app.modules.utils.logger import get_logger

log = get_logger(__name__)
_REC_WORKERS = 6

_CATEGORY_KEYWORDS = [
    ("small cap",           "Small Cap"),
    ("mid cap",             "Mid Cap"),
    ("large & mid cap",     "Large Midcap"),
    ("large and mid cap",   "Large Midcap"),
    ("large cap",           "Large Cap"),
    ("flexi cap",           "Flexi Cap"),
    ("multi cap",           "Multi Cap"),
    ("multi asset",         "Multi Asset"),
    ("elss",                "ELSS"),
    ("tax saving",          "ELSS"),
    ("arbitrage",           "Arbitrage"),
    ("overnight",           "Overnight"),
    ("liquid",              "Liquid"),
    ("ultra short",         "Ultra Short Duration"),
    ("short duration",      "Short Duration"),
    ("medium duration",     "Medium Duration"),
    ("long duration",       "Long Duration"),
    ("gilt",                "Gilt"),
    ("credit risk",         "Credit Risk"),
    ("corporate bond",      "Corporate Bond"),
    ("dynamic bond",        "Dynamic Bond"),
    ("banking and psu",     "Banking and PSU"),
    ("banking & psu",       "Banking and PSU"),
    ("balanced advantage",  "Balanced Advantage"),
    ("dynamic asset",       "Balanced Advantage"),
    ("aggressive hybrid",   "Aggressive Hybrid"),
    ("conservative hybrid", "Conservative Hybrid"),
    ("equity savings",      "Equity Savings"),
    ("focused",             "Focused"),
    ("value",               "Value Fund"),
    ("contra",              "Contra"),
    ("dividend yield",      "Dividend Yield"),
    ("international",       "International"),
    ("overseas",            "International"),
    ("global",              "Global"),
    ("gold",                "Gold"),
    ("silver",              "Silver"),
    ("fund of fund",        "Fund of Funds"),
    ("fof",                 "Fund of Funds"),
    ("index",               "Index"),
    ("etf",                 "ETF"),
    ("exchange traded",     "ETF"),
    ("sectoral",            "Sectoral"),
    ("thematic",            "Thematic"),
]


def _category_to_keyword(category: str) -> str:
    cat_lower = category.lower()
    for fragment, keyword in _CATEGORY_KEYWORDS:
        if fragment in cat_lower:
            return keyword
    if " - " in category:
        return category.rsplit(" - ", 1)[1].strip()
    return category


def _same_category(a: str, b: str) -> bool:
    return _category_to_keyword(a) == _category_to_keyword(b)


def _plan_type_of_fund(fund: dict) -> str:
    """Detect plan type from a portfolio fund entry."""
    matched = fund.get("matched_name") or fund.get("scheme_name") or ""
    return detect_plan_type(matched)


def _matches_plan_type(candidate_name: str, plan_type: str) -> bool:
    nl = candidate_name.lower()
    if plan_type == "idcw":
        return "idcw" in nl or "dividend" in nl
    else:
        return "growth" in nl and "idcw" not in nl and "dividend" not in nl


def _priority_return(returns: dict) -> float | None:
    """Best available return: 3yr → 5yr → 1yr. Returns None if no data."""
    for period in ("3yr", "5yr", "1yr"):
        v = returns.get(period)
        if v is not None:
            return v
    return None


def _composite_score(metrics: dict) -> float | None:
    """
    Risk-adjusted quality score used for ranking candidates and comparing with
    the current fund.

    Components (degrade gracefully when data is missing):
      - Rolling 3yr avg CAGR  (primary return signal — robust, smooths lucky dates)
      - Sharpe ratio × 10     (return per unit of risk, scaled to % range)
      - Max drawdown adj       (downside protection; -25% = neutral)

    Weights: 60% return, 40% risk-adjusted; drawdown shifts final score ±.
    Falls back to point-to-point 3yr→5yr→1yr when rolling/risk data absent.
    """
    risk    = metrics.get("risk") or {}
    returns = metrics.get("returns") or {}

    rolling = risk.get("rolling_3yr_avg")
    r3 = rolling if rolling is not None else (
        returns.get("3yr") or returns.get("5yr") or returns.get("1yr")
    )
    if r3 is None:
        return None

    sharpe = risk.get("sharpe_ratio")
    max_dd = risk.get("max_drawdown_pct")

    # Blend raw return with Sharpe when available
    score = r3 * 0.60 + (sharpe * 10) * 0.40 if sharpe is not None else r3

    # Drawdown: -25% = neutral, better → bonus (max +1.5), worse → penalty (max -3)
    if max_dd is not None:
        score += (max_dd + 25) * 0.15

    return round(score, 4)


def _pick_best_candidate(metrics_list: list, codes: list, category: str) -> tuple:
    """
    Score all candidates with _composite_score and return the best one.
    Returns (best_code, best_metrics, best_score).
    """
    best_code, best_metrics, best_score = None, None, -999.0
    for code, metrics in zip(codes, metrics_list):
        if not metrics:
            continue
        if not _same_category(metrics.get("category", ""), category):
            continue
        score = _composite_score(metrics)
        if score is None:
            continue
        if score > best_score:
            best_score   = score
            best_code    = code
            best_metrics = metrics
    return best_code, best_metrics, best_score


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def remove_recommendation(portfolio: list[dict], scheme_name: str) -> list[dict]:
    """Dismiss a recommendation so it won't be regenerated automatically."""
    for fund in portfolio:
        if fund.get("scheme_name") == scheme_name:
            fund["recommendation"] = {"source": "dismissed"}
            break
    return portfolio


def attach_recommendations(portfolio: list[dict]) -> list[dict]:
    """Attach a recommendation to every fund. Preserves existing overrides and dismissals."""
    candidate_cache: dict[str, list[dict]] = {}
    t_total = time.perf_counter()
    n = len(portfolio)
    log.info("══════════════════════════════════════════════")
    log.info("Recommendations start  funds=%d", n)

    for i, fund in enumerate(portfolio, 1):
        src = (fund.get("recommendation") or {}).get("source")
        if src in ("override", "dismissed"):
            log.info("[%d/%d] Skipping (%s)  %r", i, n, src, fund.get("scheme_name"))
            continue
        t0 = time.perf_counter()
        rec = _recommend(fund, candidate_cache)
        fund["recommendation"] = rec
        if rec:
            rec_returns = rec.get("returns") or {}
            period_val = rec_returns.get("3yr") or rec_returns.get("5yr") or rec_returns.get("1yr")
            period_label = "3yr" if rec_returns.get("3yr") else ("5yr" if rec_returns.get("5yr") else "1yr")
            log.info("[%d/%d] ✓ Recommended  %r  →  %r  (%s: %s%%)",
                     i, n, fund.get("matched_name") or fund.get("scheme_name"),
                     rec.get("scheme_name"), period_label,
                     f"{period_val:.2f}" if period_val is not None else "?")
        else:
            log.info("[%d/%d] — No better fund found  %r",
                     i, n, fund.get("matched_name") or fund.get("scheme_name"))

    log.info("Recommendations done  total=%.2fs", time.perf_counter() - t_total)
    log.info("══════════════════════════════════════════════")
    return portfolio


def override_recommendation(
    portfolio: list[dict], scheme_name: str, override_scheme_code: str
) -> list[dict]:
    metrics = _fetch_metrics(override_scheme_code)
    if not metrics:
        return portfolio
    for fund in portfolio:
        if fund.get("scheme_name") == scheme_name:
            fund["recommendation"] = _build_rec(
                override_scheme_code, metrics.get("scheme_name_mfapi", ""), metrics, "override"
            )
            break
    return portfolio


def clear_override(portfolio: list[dict], scheme_name: str) -> list[dict]:
    for fund in portfolio:
        if fund.get("scheme_name") == scheme_name:
            fund["recommendation"] = None
    return portfolio


# ---------------------------------------------------------------------------
# Internal
# ---------------------------------------------------------------------------

def _recommend(fund: dict, candidate_cache: dict) -> dict | None:
    if RECOMMENDATION_MODE == "manual":
        return _manual_recommend(fund)
    return _dynamic_recommend(fund, candidate_cache)


def _dynamic_recommend(fund: dict, candidate_cache: dict) -> dict | None:
    category     = fund.get("category") or ""
    current_code = str(fund.get("scheme_code") or "")
    plan_type    = _plan_type_of_fund(fund)

    if not category:
        log.info("  No category — skipping recommendation")
        return None

    keyword   = _category_to_keyword(category)
    cache_key = f"{keyword}:{plan_type}"

    if cache_key not in candidate_cache:
        candidates = local_search(keyword, plan_hint=plan_type, limit=20)
        candidate_cache[cache_key] = candidates
        log.info("  Candidate search  keyword=%r  plan=%s  found=%d",
                 keyword, plan_type, len(candidates))
    else:
        log.info("  Candidate cache hit  key=%r", cache_key)

    candidates = candidate_cache[cache_key]
    if not candidates:
        log.info("  No candidates found for %r", keyword)
        return None

    filtered = [
        c for c in candidates
        if str(c["schemeCode"]) != current_code and _matches_plan_type(c["schemeName"], plan_type)
    ]
    if not filtered:
        filtered = [c for c in candidates if str(c["schemeCode"]) != current_code]
    if not filtered:
        log.info("  All candidates excluded (same fund or no match)")
        return None

    top   = filtered[:10]
    codes = [str(c["schemeCode"]) for c in top]
    cached_ct = sum(1 for c in codes if get_cached_fund(c))
    log.info("  Parallel metrics  candidates=%d  cached=%d  fetch=%d",
             len(top), cached_ct, len(top) - cached_ct)

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=_REC_WORKERS) as ex:
        metrics_list = list(ex.map(_fetch_metrics, codes))
    log.info("  Parallel metrics done  elapsed=%.2fs", time.perf_counter() - t0)

    best_code, best_metrics, best_score = _pick_best_candidate(
        metrics_list, codes, category
    )

    if not best_code or not best_metrics:
        log.info("  No valid candidate with return data")
        return None

    # Compare composite scores — current fund uses its own risk metrics (from enrichment)
    # _fetch_metrics hits the cache (0 HTTP) so cost is negligible
    current_full    = _fetch_metrics(current_code) or {}
    current_score   = _composite_score(current_full) if current_full else _composite_score(fund)

    risk_c = (best_metrics.get("risk") or {})
    log.info(
        "  Best candidate  %r  "
        "composite=%.2f  rolling3yr=%s%%  sharpe=%s  maxdd=%s%%",
        best_metrics.get("scheme_name_mfapi"), best_score,
        risk_c.get("rolling_3yr_avg", "n/a"),
        risk_c.get("sharpe_ratio",    "n/a"),
        risk_c.get("max_drawdown_pct","n/a"),
    )
    log.info("  Current fund composite=%.2f",
             current_score if current_score is not None else -999)

    if current_score is not None and best_score <= current_score:
        log.info("  Current fund already better or equal — no recommendation")
        return None

    return _build_rec(best_code, best_metrics.get("scheme_name_mfapi", ""), best_metrics, "dynamic")


def _manual_recommend(fund: dict) -> dict | None:
    manual_path = os.path.join(RECOMMENDATION_LISTS_DIR, "manual_recommendations.json")
    if not os.path.exists(manual_path):
        return None
    with open(manual_path, "r", encoding="utf-8") as f:
        manual = json.load(f)
    for code in manual.get(fund.get("category", ""), []):
        metrics = _fetch_metrics(str(code))
        if metrics:
            return _build_rec(str(code), metrics.get("scheme_name_mfapi", ""), metrics, "manual")
    return None


def _fetch_metrics(scheme_code: str) -> dict | None:
    cached = get_cached_fund(scheme_code)
    if cached:
        return cached.get("metrics")
    raw = fetch_fund_data(scheme_code)
    if not raw:
        return None
    metrics = compute_metrics(raw)
    save_cached_fund(scheme_code, {"metrics": metrics, "raw_meta": raw.get("meta", {})})
    return metrics


def _build_rec(code: str, name: str, metrics: dict, source: str) -> dict:
    return {
        "scheme_code": code,
        "scheme_name": name,
        "source": source,
        "fund_house": metrics.get("fund_house"),
        "category": metrics.get("category"),
        "current_nav": metrics.get("current_nav"),
        "returns": metrics.get("returns", {}),
        "nav_52w_high": metrics.get("nav_52w_high"),
        "nav_52w_low": metrics.get("nav_52w_low"),
    }
