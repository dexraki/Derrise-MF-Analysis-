"""
Gemini-assisted fund name matching.
Batch fallback: when fuzzy matching returns low confidence, send all uncertain
fund names to Gemini in ONE call and get clean mfapi-compatible search queries.
"""

import json
import time
import requests
from app.config import GEMINI_URL
from app.modules.utils.logger import get_logger

log = get_logger(__name__)


def gemini_batch_match(low_confidence_funds: list[dict]) -> dict[str, str]:
    """
    low_confidence_funds: [{"scheme_name": "...", "index": n}, ...]
    Returns: {"original_scheme_name": "improved_search_query", ...}
    Returns {} on any failure so callers fall back gracefully.
    """
    if not low_confidence_funds:
        return {}

    log.info("Gemini batch match  funds=%d: %s",
             len(low_confidence_funds),
             [f["scheme_name"] for f in low_confidence_funds])

    fund_list = "\n".join(
        f"{i + 1}. {f['scheme_name']}"
        for i, f in enumerate(low_confidence_funds)
    )

    prompt = (
        "You are a mutual fund expert familiar with Indian AMC naming conventions.\n"
        "The following fund names were extracted from client portfolio documents.\n"
        "Each name may contain an AMC prefix (e.g. 'ICICI PRUDENTIAL MF-') and\n"
        "plan/option suffixes (e.g. '-DIRECT-GROWTH', '-DIR-GROW', '-DIRECT PLAN-GROWTH OPTION').\n\n"
        "For each fund, return ONLY the clean fund name suitable for searching on mfapi.in.\n"
        "Rules:\n"
        "- Remove the AMC/distributor prefix before the first hyphen (e.g. 'ICICI PRUDENTIAL MF-')\n"
        "- Remove trailing plan/option tokens: Direct, Regular, Growth, Dividend, Plan, Option, Dir, Reg, Grow, Div\n"
        "- Keep the fund's unique identity words (e.g. 'Aggressive', 'Conservative', 'Nasdaq 100', 'Bluechip')\n"
        "- Use proper title case\n\n"
        f"Fund names:\n{fund_list}\n\n"
        f"Return a JSON array with exactly {len(low_confidence_funds)} objects:\n"
        '[{"index": 1, "search_query": "clean fund name"}, ...]\n'
        "Return ONLY the JSON array, no markdown, no explanation."
    )

    try:
        response = requests.post(
            GEMINI_URL,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=25,
        )
        if response.status_code != 200:
            return {}

        data = response.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"].strip()

        # Strip markdown code fences if present
        if "```" in text:
            parts = text.split("```")
            for part in parts:
                part = part.strip()
                if part.startswith("json"):
                    part = part[4:].strip()
                if part.startswith("["):
                    text = part
                    break

        parsed = json.loads(text.strip())

        result = {}
        for item in parsed:
            idx = int(item.get("index", 0)) - 1
            if 0 <= idx < len(low_confidence_funds):
                original = low_confidence_funds[idx]["scheme_name"]
                suggestion = item.get("search_query", "").strip()
                if suggestion:
                    result[original] = suggestion

        log.info("Gemini batch match result: %s", result)
        return result

    except Exception as e:
        log.warning("Gemini batch match failed: %s", e)
        return {}
