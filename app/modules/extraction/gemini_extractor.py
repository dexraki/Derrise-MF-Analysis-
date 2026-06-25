"""
Gemini multimodal extraction module.

Reads any supported file type, converts it to base64 (for binary formats)
or plain text (for CSV/XLSX), and sends it to Gemini with a robust extraction
prompt. Returns a list of fund dicts with scheme_name, search_query,
invested_value, and market_value.

Model fallback: tries each model in GEMINI_MODELS in order; retries up to
MAX_RETRIES times per model before moving to the next.
"""

import base64
import json
import os
import re
import time
import requests

from app.config import GEMINI_API_KEY, GEMINI_BASE_URL, GEMINI_MODELS
from .document_reader import read_as_text
from app.modules.utils.logger import get_logger

log = get_logger(__name__)

MAX_RETRIES = 3          # attempts per model before trying next
RETRY_BACKOFF = 3        # base seconds between retries (doubles each attempt)
QUOTA_WAIT = 65          # seconds to wait on 429 before retrying same model


def _quota_wait(response) -> int:
    """Extract retry delay from a 429 response, or fall back to QUOTA_WAIT."""
    try:
        details = response.json().get("error", {}).get("details", [])
        for d in details:
            if d.get("@type", "").endswith("RetryInfo"):
                delay_str = d.get("retryDelay", "")
                # format: "30s" or "65s"
                if delay_str.endswith("s"):
                    return int(delay_str[:-1]) + 2
    except Exception:
        pass
    return QUOTA_WAIT


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

EXTRACTION_PROMPT = """
You are a financial document parser specialising in Indian Mutual Fund portfolios.

Your task is to extract ALL mutual fund holdings from the document provided.

For each holding, extract:
1. scheme_name  — the full scheme/fund name EXACTLY as it appears in the document.

2. search_query — a CLEAN version of the name for searching mfapi.in. Apply ALL of:
   a) Remove the AMC/distributor prefix. Many documents use the format:
         "AMC NAME MF-ACTUAL FUND NAME-PLAN-OPTION"
      Strip everything up to and including the LAST "MF-", "AMC-", or "MUTUAL FUND-" prefix.
      Example: "ICICI PRUDENTIAL MF-ICICI PRUDENTIAL NASDAQ 100 INDEX FUND-DIRECT-GROWTH"
               → strip "ICICI PRUDENTIAL MF-" → "ICICI PRUDENTIAL NASDAQ 100 INDEX FUND-DIRECT-GROWTH"
   b) Remove trailing plan/option suffixes such as:
      -DIRECT-GROWTH, -DIR-GROWTH, -DIR-GROW, -DIRECT-PLAN-GROWTH,
      -REGULAR-GROWTH, -REG-GROWTH, -REG-GROW, -REGULAR-PLAN-GROWTH,
      -GROWTH, -DIVIDEND, -DIRECT, -REGULAR, GROWTH OPTION, DIVIDEND OPTION
   c) Replace hyphens (-) with spaces.
   d) Convert to Title Case.
   e) Keep fund-identity words intact: "Small Cap", "Mid Cap", "Large Cap",
      "ELSS", "ETF", "FOF", "Index", "Nasdaq", "S&P", "Nifty", "Sensex",
      "Multi Asset", "Flexi Cap", "Gold", "Silver", "Arbitrage", etc.

   Example transformations for search_query:
   "ICICI PRUDENTIAL MF-ICICI PRUDENTIAL NASDAQ 100 INDEX FUND-DIRECT-GROWTH"
     → "ICICI Prudential Nasdaq 100 Index Fund"
   "NIPPON INDIA MF-NIPPON INDIA MULTI ASSET FUND-DIR-GROWTH"
     → "Nippon India Multi Asset Fund"
   "EDELWEISS MF-EDELWEISS GOLD & SILVER ETF FOF-DIRECT-GROWTH"
     → "Edelweiss Gold Silver ETF FOF"
   "MOTILAL OSWAL MF-MOTILAL OSWAL NASDAQ 100 ETF"
     → "Motilal Oswal Nasdaq 100 ETF"
   "TATA MF-TATA GOLD EXCHANGE TRADED FUND"
     → "Tata Gold Exchange Traded Fund"

3. invested_value — the amount originally invested (numeric only, no currency symbol)
4. market_value  — the current/market value (numeric only, no currency symbol)

These fields may appear under many different labels in documents:
- scheme_name:    "Scheme Name", "Fund Name", "Mutual Fund", "Plan", "Script"
- invested_value: "Invested Value", "Cost Value", "Purchase Value", "Amount Invested",
                  "Book Value", "Cost", "Purchase Cost"
- market_value:   "Market Value", "Current Value", "Present Value", "Portfolio Value",
                  "Current Market Value", "Mkt Value"

Rules:
- Return ONLY a valid JSON array. No markdown, no explanation, no extra text.
- If a value is missing or not determinable, use null.
- Numbers must be plain floats/integers (not strings, not formatted with commas).
- If a row represents a total/subtotal/grand total, skip it.
- Do not merge rows — each fund is a separate object.

Output format (strict):
[
  {
    "scheme_name": "NIPPON INDIA MF-NIPPON INDIA SMALL CAP FUND-DIR-GROWTH",
    "search_query": "Nippon India Small Cap Fund",
    "invested_value": 50000.00,
    "market_value": 72000.00
  }
]
"""


# ---------------------------------------------------------------------------
# MIME helpers
# ---------------------------------------------------------------------------

TEXT_EXTENSIONS = {".csv", ".txt"}
SPREADSHEET_EXTENSIONS = {".xlsx", ".xls"}
WORD_EXTENSIONS = {".docx", ".doc"}

MIME_MAP = {
    ".pdf":  "application/pdf",
    ".png":  "image/png",
    ".jpg":  "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif":  "image/gif",
    ".webp": "image/webp",
}


def _file_to_part(file_path: str) -> dict:
    """
    Convert a file into the appropriate Gemini content part.
    - Images / PDFs → inline_data (base64)
    - CSV / XLSX / DOCX / TXT → extracted as plain text, sent as text part
    """
    ext = os.path.splitext(file_path)[1].lower()

    if ext in TEXT_EXTENSIONS or ext in SPREADSHEET_EXTENSIONS or ext in WORD_EXTENSIONS:
        text_content = read_as_text(file_path)
        return {"text": f"Document content:\n{text_content}"}

    mime = MIME_MAP.get(ext)
    if not mime:
        # Fallback: try to read as text
        text_content = read_as_text(file_path)
        return {"text": f"Document content:\n{text_content}"}

    with open(file_path, "rb") as f:
        encoded = base64.b64encode(f.read()).decode("utf-8")

    return {"inline_data": {"mime_type": mime, "data": encoded}}


# ---------------------------------------------------------------------------
# Gemini call — with model fallback and per-model retries
# ---------------------------------------------------------------------------

def _call_gemini(file_path: str) -> str:
    file_part = _file_to_part(file_path)

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": EXTRACTION_PROMPT},
                    file_part,
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    last_error = None

    for model in GEMINI_MODELS:
        url = f"{GEMINI_BASE_URL}/{model}:generateContent?key={GEMINI_API_KEY}"

        for attempt in range(1, MAX_RETRIES + 1):
            log.info("Gemini call  model=%-22s  attempt=%d", model, attempt)
            t0 = time.perf_counter()
            try:
                response = requests.post(
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=120,
                )
                elapsed = time.perf_counter() - t0

                if response.status_code in (400, 401, 403, 404):
                    last_error = f"{model}: HTTP {response.status_code}"
                    log.warning("Gemini hard fail  model=%s  status=%d", model, response.status_code)
                    break

                if response.status_code == 429:
                    wait = _quota_wait(response)
                    last_error = f"{model}: quota (429), waiting {wait}s"
                    log.warning("Gemini quota hit  model=%s  waiting=%ds", model, wait)
                    if attempt < MAX_RETRIES:
                        time.sleep(wait)
                    continue

                response.raise_for_status()
                data = response.json()
                log.info("Gemini responded  model=%s  elapsed=%.2fs", model, elapsed)

                try:
                    return data["candidates"][0]["content"]["parts"][0]["text"]
                except (KeyError, IndexError) as e:
                    last_error = f"{model}: bad response structure — {e}"
                    log.warning("Gemini bad structure  %s", last_error)
                    break

            except requests.exceptions.Timeout:
                elapsed = time.perf_counter() - t0
                last_error = f"{model}: timeout after {elapsed:.0f}s"
                log.warning("Gemini timeout  model=%s  attempt=%d", model, attempt)
            except requests.exceptions.RequestException as e:
                last_error = f"{model}: {e}"
                log.warning("Gemini request error  model=%s  %s", model, e)

            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF * attempt)

    raise ValueError(
        f"Gemini extraction failed after all models. Last: {last_error}"
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_portfolio_from_file(file_path: str) -> list[dict]:
    """
    Sends the file to Gemini and returns a list of fund dicts.
    Raises ValueError on extraction failure.
    """
    log.info("Extraction started  file=%s", os.path.basename(file_path))
    t0 = time.perf_counter()

    raw = _call_gemini(file_path)

    raw = re.sub(r"```(?:json)?", "", raw).strip()

    try:
        funds = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"Gemini returned non-JSON: {raw[:500]}") from e

    if not isinstance(funds, list):
        raise ValueError(f"Expected JSON array from Gemini, got: {type(funds)}")

    validated = []
    for item in funds:
        if not isinstance(item, dict):
            continue
        validated.append({
            "scheme_name": item.get("scheme_name", "Unknown Fund"),
            "search_query": item.get("search_query") or item.get("scheme_name", ""),
            "invested_value": _to_float(item.get("invested_value")),
            "market_value": _to_float(item.get("market_value")),
        })

    elapsed = time.perf_counter() - t0
    log.info("Extraction done  funds=%d  elapsed=%.2fs", len(validated), elapsed)
    for i, f in enumerate(validated, 1):
        log.info("  [%d] scheme_name=%r  search_query=%r", i, f["scheme_name"], f["search_query"])

    return validated


def _to_float(val) -> float | None:
    if val is None:
        return None
    try:
        return float(str(val).replace(",", ""))
    except (ValueError, TypeError):
        return None
