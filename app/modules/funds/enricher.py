"""
Orchestrates matching + metrics for every fund in an extracted portfolio.

Pass 1 — local fuzzy match (no HTTP calls, milliseconds per fund)
Batch  — Gemini resolves any remaining uncertain matches in ONE call
Pass 2 — mfapi metrics fetched IN PARALLEL (ThreadPoolExecutor)
"""

import time
from concurrent.futures import ThreadPoolExecutor

from .fund_matcher import match_fund
from .gemini_match import gemini_batch_match
from .mfapi_client import fetch_fund_data
from .metrics_calculator import compute_metrics
from app.modules.storage.fund_cache_store import get_cached_fund, save_cached_fund
from app.modules.utils.logger import get_logger

log = get_logger(__name__)
_MAX_WORKERS = 6


def enrich_portfolio(extracted_funds: list[dict]) -> list[dict]:
    if not extracted_funds:
        return []

    t_total = time.perf_counter()
    n = len(extracted_funds)
    log.info("══════════════════════════════════════════════")
    log.info("Enrichment start  funds=%d", n)

    # ── Pass 1: local fuzzy match (0 HTTP calls) ──
    matches: list[tuple[dict, dict]] = []
    for i, fund in enumerate(extracted_funds, 1):
        scheme_name  = fund.get("scheme_name", "")
        search_query = fund.get("search_query", scheme_name)
        t0 = time.perf_counter()
        m  = match_fund(scheme_name, search_query)
        log.info("[%d/%d] %-12s  score=%-3.0f  %r  →  %r",
                 i, n, m.get("match_status"), m.get("match_score", 0),
                 scheme_name, m.get("matched_name"))
        matches.append((fund, m))

    # ── Gemini batch for uncertain matches ──
    low_conf = [
        {"scheme_name": fund["scheme_name"], "index": i}
        for i, (fund, m) in enumerate(matches)
        if m.get("match_status") in ("needs_review", "not_found")
    ]
    if low_conf:
        log.info("Uncertain funds=%d  →  one Gemini batch call", len(low_conf))
        t0 = time.perf_counter()
        suggestions = gemini_batch_match(low_conf)
        log.info("Gemini batch  elapsed=%.2fs  suggestions=%d",
                 time.perf_counter() - t0, len(suggestions))
        for i, (fund, m) in enumerate(matches):
            if m.get("match_status") not in ("needs_review", "not_found"):
                continue
            suggestion = suggestions.get(fund["scheme_name"])
            if not suggestion:
                continue
            improved = match_fund(fund["scheme_name"], suggestion)
            if improved.get("match_score", 0) > m.get("match_score", 0):
                log.info("Gemini improved  %r  %.0f→%.0f  →  %r",
                         fund["scheme_name"], m.get("match_score", 0),
                         improved.get("match_score", 0), improved.get("matched_name"))
                matches[i] = (fund, improved)
    else:
        log.info("All funds matched confidently — no Gemini call needed")

    # ── Pass 2: parallel metrics fetch ──
    codes     = [m.get("scheme_code") for _, m in matches]
    cached_ct = sum(1 for c in codes if c and get_cached_fund(c))
    log.info("Metrics fetch  funds=%d  cached=%d  need_fetch=%d  workers=%d",
             n, cached_ct, n - cached_ct, _MAX_WORKERS)

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as ex:
        metrics_list = list(ex.map(_fetch_one_metrics, matches))
    log.info("Metrics fetch done  elapsed=%.2fs", time.perf_counter() - t0)
    log.info("Enrichment complete  total=%.2fs", time.perf_counter() - t_total)
    log.info("══════════════════════════════════════════════")

    return [
        _build_enriched(fund, match, metrics)
        for (fund, match), metrics in zip(matches, metrics_list)
    ]


def _fetch_one_metrics(pair: tuple[dict, dict]) -> dict:
    _, match = pair
    code = match.get("scheme_code")
    if not code:
        return {}
    cached = get_cached_fund(code)
    if cached:
        log.info("  cache HIT   code=%s", code)
        return cached.get("metrics", {})
    log.info("  cache MISS  code=%s  → mfapi fetch", code)
    t0  = time.perf_counter()
    raw = fetch_fund_data(code)
    if not raw:
        log.warning("  mfapi returned nothing for code=%s", code)
        return {}
    m = compute_metrics(raw)
    save_cached_fund(code, {"metrics": m, "raw_meta": raw.get("meta", {})})
    log.info("  fetched code=%s  %.2fs  fund=%r", code,
             time.perf_counter() - t0, m.get("scheme_name_mfapi", ""))
    return m


def _build_enriched(fund: dict, match: dict, metrics: dict) -> dict:
    invested = fund.get("invested_value")
    market   = fund.get("market_value")
    gain_loss = gain_loss_pct = None
    if invested is not None and market is not None:
        gain_loss     = round(market - invested, 2)
        gain_loss_pct = round((gain_loss / invested) * 100, 2) if invested else None

    return {
        "scheme_name":       fund.get("scheme_name", ""),
        "search_query":      fund.get("search_query", ""),
        "invested_value":    invested,
        "market_value":      market,
        "gain_loss":         gain_loss,
        "gain_loss_pct":     gain_loss_pct,
        "scheme_code":       match.get("scheme_code"),
        "matched_name":      match.get("matched_name"),
        "match_score":       match.get("match_score"),
        "match_status":      match.get("match_status"),
        "fund_house":        metrics.get("fund_house") or match.get("fund_house"),
        "category":          metrics.get("category"),
        "scheme_type":       metrics.get("scheme_type"),
        "current_nav":       metrics.get("current_nav"),
        "nav_date":          metrics.get("nav_date"),
        "nav_52w_high":      metrics.get("nav_52w_high"),
        "nav_52w_low":       metrics.get("nav_52w_low"),
        "returns":           metrics.get("returns", {"1yr": None, "3yr": None, "5yr": None}),
        "risk":              metrics.get("risk"),
        "alpha":             metrics.get("alpha"),
        "beta":              metrics.get("beta"),
        "recommendation":    None,
        "scheme_code_override": None,
    }
