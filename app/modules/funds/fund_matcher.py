"""
Fund name matching pipeline — local-first, plan-type aware.

Stage 0: Detect plan type (Growth vs IDCW) from the raw document name.
Stage 1: Normalize — strip AMC prefix and plan/option suffix tokens.
Stage 2: Local fuzzy search against the full mfapi fund index (no HTTP calls).
Stage 3: Plan-type boosting is applied inside local_search.
Stage 4: Auto-accept if best score >= FUZZY_MATCH_THRESHOLD, else flag.

Fallback: if the local index is unavailable, falls back to mfapi HTTP search.
"""

import re
from rapidfuzz import fuzz
from app.config import FUZZY_MATCH_THRESHOLD
from .fund_index import local_search, load_index
from .mfapi_client import search_funds
from app.modules.utils.logger import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# Plan type detection
# ---------------------------------------------------------------------------

def detect_plan_type(name: str) -> str:
    """
    Detect whether the fund is a Growth or IDCW variant from its raw document name.
    Returns 'idcw' | 'growth'.
    """
    nl = name.lower()
    if "idcw" in nl or "income distribution" in nl:
        return "idcw"
    if "dividend" in nl:
        return "idcw"   # old SEBI naming for what is now IDCW
    return "growth"


# ---------------------------------------------------------------------------
# Name normalizer  (unchanged — strips AMC prefix + plan tokens)
# ---------------------------------------------------------------------------

_PLAN_TOKENS = {
    'DIRECT', 'DIR',
    'REGULAR', 'REG',
    'GROWTH', 'GROW',
    'DIVIDEND', 'DIV',
    'IDCW',
    'PLAN', 'PL',
    'OPTION', 'OPT',
    'WEEKLY', 'MONTHLY', 'DAILY', 'QUARTERLY',
    'INCOME', 'DISTRIBUTION', 'CUM', 'CAPITAL', 'WITHDRAWAL',
}

_AMC_PREFIX = re.compile(
    r'^[\w\s&]+?\s+(?:MUTUAL\s+FUND|AMC\s+LTD|MF|AMC)\s*-'
    r'(?:[\w\s&]+?\s+(?:MUTUAL\s+FUND|AMC\s+LTD|MF|AMC)\s*-)?',
    re.IGNORECASE,
)


def normalize_fund_name(raw: str) -> str:
    """
    Strip AMC prefix and trailing plan/option tokens.
    'ICICI PRUDENTIAL MF-ICICI PRUDENTIAL NASDAQ 100 INDEX FUND-DIRECT-GROWTH'
      -> 'ICICI Prudential Nasdaq 100 Index Fund'
    'SBI Savings Fund - Direct Plan Weekly IDCW'
      -> 'SBI Savings Fund'
    """
    name = raw.strip()

    # Step 1 — strip AMC/distributor prefix
    m = _AMC_PREFIX.match(name)
    if m:
        name = name[m.end():]

    # Step 2 — token-based suffix stripping
    segments = [s.strip() for s in re.split(r'\s*-\s*', name) if s.strip()]
    while segments:
        last = segments[-1].upper()
        words = last.split()
        if words and all(w in _PLAN_TOKENS for w in words):
            segments.pop()
        else:
            break

    name = ' '.join(segments)
    return ' '.join(name.split()).title()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def match_fund(scheme_name: str, search_query: str) -> dict:
    """
    Returns:
    {
        "scheme_code":   str | None,
        "matched_name":  str | None,
        "fund_house":    str | None,
        "match_score":   int,
        "match_status":  "matched" | "needs_review" | "not_found",
    }
    """
    plan_type  = detect_plan_type(scheme_name)
    normalized = normalize_fund_name(scheme_name)
    log.info("Matching  plan=%-6s  normalised=%r", plan_type, normalized)

    # Primary: local index search (no HTTP calls)
    candidates = local_search(normalized, plan_hint=plan_type, limit=15)

    # Fallback 1: try Gemini's search_query if it differs and primary scored low
    if (not candidates or candidates[0]["score"] < 60) and search_query and search_query != normalized:
        log.info("Low primary score (%.0f) — retrying with search_query=%r",
                 candidates[0]["score"] if candidates else 0, search_query)
        alt = local_search(search_query, plan_hint=plan_type, limit=10)
        if alt and (not candidates or alt[0]["score"] > candidates[0]["score"]):
            candidates = alt

    # Fallback 2: HTTP search if local index unavailable
    if not candidates:
        log.warning("Local index empty — falling back to HTTP search")
        http = search_funds(normalized) or search_funds(search_query or "")
        if not http:
            log.warning("No match found for %r", scheme_name)
            return _result(None, None, None, 0, "not_found")
        candidates = []
        for f in http:
            s = max(
                fuzz.token_sort_ratio(f["schemeName"], normalized),
                fuzz.token_sort_ratio(f["schemeName"], search_query or ""),
            )
            candidates.append({"schemeCode": str(f["schemeCode"]), "schemeName": f["schemeName"], "score": s})
        candidates.sort(key=lambda x: x["score"], reverse=True)

    best   = candidates[0]
    score  = best["score"]
    status = "matched" if score >= FUZZY_MATCH_THRESHOLD else ("needs_review" if score >= 55 else "not_found")

    log.info("Match result  status=%-12s  score=%.0f  matched=%r",
             status, score, best["schemeName"])

    # Log top-3 alternatives so mismatches are easy to spot
    for i, c in enumerate(candidates[1:4], 2):
        log.info("  alt[%d]  score=%.0f  name=%r", i, c["score"], c["schemeName"])

    return _result(best["schemeCode"], best["schemeName"], None, score, status)


def _result(code, name, fund_house, score, status) -> dict:
    return {
        "scheme_code": str(code) if code else None,
        "matched_name": name,
        "fund_house": fund_house,
        "match_score": score,
        "match_status": status,
    }
