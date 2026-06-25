"""
Thin wrapper around mfapi.in REST endpoints.
All HTTP calls live here — no other module should call mfapi directly.
"""

import requests

MFAPI_BASE = "https://api.mfapi.in/mf"
TIMEOUT = 15


def search_funds(query: str) -> list[dict]:
    """
    Search mfapi for funds matching `query`.
    Returns a list of {schemeCode, schemeName, fundHouse} dicts.
    """
    try:
        resp = requests.get(
            f"{MFAPI_BASE}/search",
            params={"q": query},
            timeout=TIMEOUT,
        )
        resp.raise_for_status()
        return resp.json() or []
    except requests.RequestException:
        return []


def fetch_fund_data(scheme_code: str | int) -> dict | None:
    """
    Fetch full fund data (meta + NAV history) from mfapi.
    Returns the parsed JSON dict or None on failure.
    """
    try:
        resp = requests.get(f"{MFAPI_BASE}/{scheme_code}", timeout=TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException:
        return None
