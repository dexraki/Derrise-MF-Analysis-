"""
TTL-based cache for mfapi fund data to avoid redundant API calls.
"""

import json
import os
from datetime import datetime, timedelta
from app.config import FUND_CACHE_DIR, FUND_CACHE_TTL_HOURS


def _cache_path(scheme_code: str) -> str:
    return os.path.join(FUND_CACHE_DIR, f"{scheme_code}.json")


def is_cache_valid(scheme_code: str) -> bool:
    path = _cache_path(scheme_code)
    if not os.path.exists(path):
        return False
    with open(path, "r", encoding="utf-8") as f:
        cached = json.load(f)
    cached_at = datetime.fromisoformat(cached.get("cached_at", "2000-01-01"))
    return datetime.now() - cached_at < timedelta(hours=FUND_CACHE_TTL_HOURS)


def get_cached_fund(scheme_code: str) -> dict | None:
    if not is_cache_valid(scheme_code):
        return None
    path = _cache_path(scheme_code)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_cached_fund(scheme_code: str, data: dict) -> None:
    os.makedirs(FUND_CACHE_DIR, exist_ok=True)
    data["cached_at"] = datetime.now().isoformat()
    path = _cache_path(scheme_code)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
