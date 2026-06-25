"""
Local fund index: one call to mfapi.in/mf fetches ALL ~15,000 fund names+codes.
Cached to disk for FUND_CACHE_TTL_HOURS; served from memory after first load.

Matching improvements vs plain fuzzy:
  1. Cap-term normalisation  — "mid cap" / "mid-cap" → "midcap" in BOTH query
     and candidate names so "Axis Mid Cap Fund" doesn't outscore "Axis Midcap Fund"
     when matched against a different-AMC fund that happens to use the two-word form.
  2. AMC anchor bonus       — if the first significant word of the query matches
     the first word of the candidate (+15 pts), mismatching AMC names are penalised
     so "JM Midcap Fund" can't beat "Axis Midcap Fund" for the query "Axis Mid Cap".
  3. Plan-type boosting     — growth/idcw hint nudges the ranked list toward the
     correct plan variant.
"""

import json
import os
import re
import time
import requests
from rapidfuzz import fuzz, process

from app.config import FUND_CACHE_DIR, FUND_CACHE_TTL_HOURS
from app.modules.utils.logger import get_logger

log = get_logger(__name__)

_INDEX_PATH = os.path.join(FUND_CACHE_DIR, "_all_funds.json")

_memory: list[dict] = []     # raw records from mfapi [{schemeCode, schemeName}]
_names: list[str] = []       # original schemeName (for display / plan-type hints)
_names_norm: list[str] = []  # cap-normalised schemeName (for scoring)


# ---------------------------------------------------------------------------
# Cap-term normalisation
# ---------------------------------------------------------------------------

_CAP_SUBS = [
    (re.compile(r'\bmid[\s\-]+cap\b',   re.IGNORECASE), 'midcap'),
    (re.compile(r'\blarge[\s\-]+cap\b', re.IGNORECASE), 'largecap'),
    (re.compile(r'\bsmall[\s\-]+cap\b', re.IGNORECASE), 'smallcap'),
    (re.compile(r'\bmulti[\s\-]+cap\b', re.IGNORECASE), 'multicap'),
    (re.compile(r'\bflexi[\s\-]+cap\b', re.IGNORECASE), 'flexicap'),
]


def _cap_norm(s: str) -> str:
    for pat, rep in _CAP_SUBS:
        s = pat.sub(rep, s)
    return s


def _amc_first_word(name: str) -> str:
    """Lower-cased first word — used as an AMC anchor for bonus scoring."""
    w = name.strip().split()
    return w[0].lower() if w else ""


# ---------------------------------------------------------------------------
# Index load / refresh
# ---------------------------------------------------------------------------

def load_index(force: bool = False) -> bool:
    """
    Populate the in-memory fund index.
    Returns True on success, False if both download and cache are unavailable.
    """
    global _memory, _names, _names_norm

    if _memory and not force:
        return True

    if not force and os.path.exists(_INDEX_PATH):
        age_hours = (time.time() - os.path.getmtime(_INDEX_PATH)) / 3600
        if age_hours < FUND_CACHE_TTL_HOURS:
            t0 = time.perf_counter()
            with open(_INDEX_PATH, "r", encoding="utf-8") as f:
                _memory = json.load(f)
            _names      = [f["schemeName"] for f in _memory]
            _names_norm = [_cap_norm(n) for n in _names]
            log.info("Fund index loaded from disk  funds=%d  elapsed=%.2fs",
                     len(_memory), time.perf_counter() - t0)
            return bool(_memory)

    try:
        log.info("Downloading full fund list from mfapi.in/mf ...")
        t0   = time.perf_counter()
        resp = requests.get("https://api.mfapi.in/mf", timeout=45)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list) or not data:
            raise ValueError("Empty response from mfapi /mf")

        os.makedirs(FUND_CACHE_DIR, exist_ok=True)
        with open(_INDEX_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f)

        _memory      = data
        _names       = [f["schemeName"] for f in _memory]
        _names_norm  = [_cap_norm(n) for n in _names]
        log.info("Fund index downloaded  funds=%d  elapsed=%.2fs",
                 len(_memory), time.perf_counter() - t0)
        return True

    except Exception as e:
        log.warning("Fund index download failed: %s", e)
        if os.path.exists(_INDEX_PATH):
            with open(_INDEX_PATH, "r", encoding="utf-8") as f:
                _memory = json.load(f)
            _names      = [f["schemeName"] for f in _memory]
            _names_norm = [_cap_norm(n) for n in _names]
            log.info("Falling back to stale disk cache  funds=%d", len(_memory))
            return bool(_memory)
        log.error("No fund index available — matching will fall back to HTTP search")
        return False


# ---------------------------------------------------------------------------
# Local search
# ---------------------------------------------------------------------------

def local_search(query: str, plan_hint: str = "", limit: int = 15) -> list[dict]:
    """
    Fuzzy-search the full local fund index.

    query      — raw (or already normalised) fund name to look up
    plan_hint  — 'growth' | 'idcw' — boosts candidates of the same plan type
    limit      — how many results to return

    Returns list of {schemeCode (str), schemeName, score}, sorted best-first.
    """
    if not _memory:
        load_index()
    if not _memory:
        return []

    norm_query = _cap_norm(query)
    query_amc  = _amc_first_word(norm_query)

    # Score against the cap-normalised name list (much more accurate for
    # "Axis Mid Cap" vs "Axis Midcap" vs "JM Mid Cap" comparisons).
    raw = process.extract(
        norm_query, _names_norm, scorer=fuzz.token_sort_ratio, limit=60
    )

    scored: list[dict] = []
    for norm_name, score, idx in raw:
        orig_name = _names[idx]
        nl = orig_name.lower()
        adj = float(score)

        # --- AMC anchor bonus/penalty ---
        cand_amc = _amc_first_word(norm_name)
        if query_amc and cand_amc:
            if cand_amc == query_amc:
                adj = min(100.0, adj + 15)   # same AMC — strong boost
            elif adj < 90:
                adj = max(0.0, adj - 8)      # different AMC — penalise unless near-perfect

        # --- Plan-type adjustment ---
        if plan_hint == "idcw":
            if "idcw" in nl or "dividend" in nl:
                adj = min(100.0, adj + 20)
            elif "growth" in nl:
                adj = max(0.0, adj - 5)
        elif plan_hint == "growth":
            if "growth" in nl and "idcw" not in nl and "dividend" not in nl:
                adj = min(100.0, adj + 8)
            elif "idcw" in nl or "dividend" in nl:
                adj = max(0.0, adj - 5)

        scored.append({
            "schemeCode": str(_memory[idx]["schemeCode"]),
            "schemeName": orig_name,
            "score": adj,
        })

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]
