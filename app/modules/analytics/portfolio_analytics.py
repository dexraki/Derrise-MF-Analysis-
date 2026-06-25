"""
Transforms a client's portfolio list into all data structures the dashboard
needs: summary totals, chart datasets, and projection tables.

No HTTP calls happen here — all data comes from the portfolio JSON.
"""


def build_dashboard_data(portfolio: list[dict]) -> dict:
    """
    Returns a dict consumed directly by the dashboard template via JSON.
    """
    if not portfolio:
        return _empty()

    summary = _summary(portfolio)
    charts = {
        "portfolio_allocation": _portfolio_allocation(portfolio),
        "invested_vs_current": _invested_vs_current(portfolio),
        "gain_loss_per_fund": _gain_loss_per_fund(portfolio),
        "category_exposure": _category_exposure(portfolio),
        "sector_exposure": _sector_exposure(portfolio),
        "returns_comparison": _returns_comparison(portfolio),
        "projection": _projection(portfolio),
    }

    flags = _flags(portfolio)

    return {
        "summary": summary,
        "charts": charts,
        "flags": flags,
    }


# ---------------------------------------------------------------------------
# Summary cards
# ---------------------------------------------------------------------------

def _summary(portfolio: list[dict]) -> dict:
    total_invested = sum(f.get("invested_value") or 0 for f in portfolio)
    total_market = sum(f.get("market_value") or 0 for f in portfolio)
    total_gain = total_market - total_invested
    gain_pct = round((total_gain / total_invested) * 100, 2) if total_invested else 0

    return {
        "total_invested": round(total_invested, 2),
        "total_market_value": round(total_market, 2),
        "total_gain_loss": round(total_gain, 2),
        "total_gain_loss_pct": gain_pct,
        "num_funds": len(portfolio),
    }


# ---------------------------------------------------------------------------
# Chart 1 — Portfolio Allocation (Donut)
# ---------------------------------------------------------------------------

def _portfolio_allocation(portfolio: list[dict]) -> dict:
    labels, values = [], []
    for f in portfolio:
        labels.append(_short_name(f.get("scheme_name", "")))
        values.append(f.get("market_value") or 0)
    return {"labels": labels, "values": values}


# ---------------------------------------------------------------------------
# Chart 2 — Invested vs Current Value (Grouped Bar)
# ---------------------------------------------------------------------------

def _invested_vs_current(portfolio: list[dict]) -> dict:
    labels, invested, current = [], [], []
    for f in portfolio:
        labels.append(_short_name(f.get("scheme_name", "")))
        invested.append(f.get("invested_value") or 0)
        current.append(f.get("market_value") or 0)
    return {"labels": labels, "invested": invested, "current": current}


# ---------------------------------------------------------------------------
# Chart 3 — Gain/Loss per Fund (Horizontal Bar)
# ---------------------------------------------------------------------------

def _gain_loss_per_fund(portfolio: list[dict]) -> dict:
    labels, values, colors = [], [], []
    for f in portfolio:
        gl = f.get("gain_loss") or 0
        labels.append(_short_name(f.get("scheme_name", "")))
        values.append(gl)
        colors.append("#10b981" if gl >= 0 else "#ef4444")
    return {"labels": labels, "values": values, "colors": colors}


# ---------------------------------------------------------------------------
# Chart 4 — Category Exposure (Donut)
# ---------------------------------------------------------------------------

def _category_exposure(portfolio: list[dict]) -> dict:
    buckets: dict[str, float] = {}
    for f in portfolio:
        cat = f.get("category") or "Uncategorised"
        buckets[cat] = buckets.get(cat, 0) + (f.get("market_value") or 0)
    return {
        "labels": list(buckets.keys()),
        "values": [round(v, 2) for v in buckets.values()],
    }


# ---------------------------------------------------------------------------
# Chart 4b — Sector Exposure (Broad asset class buckets)
# ---------------------------------------------------------------------------

_SECTOR_MAP = [
    ("equity",       "Equity"),
    ("elss",         "Equity"),
    ("index",        "Index / ETF"),
    ("etf",          "Index / ETF"),
    ("exchange traded", "Index / ETF"),
    ("balanced",     "Hybrid"),
    ("hybrid",       "Hybrid"),
    ("multi asset",  "Hybrid"),
    ("arbitrage",    "Hybrid"),
    ("debt",         "Debt"),
    ("bond",         "Debt"),
    ("duration",     "Debt"),
    ("gilt",         "Debt"),
    ("credit",       "Debt"),
    ("overnight",    "Debt"),
    ("liquid",       "Debt"),
    ("money market", "Debt"),
    ("gold",         "Gold / Commodities"),
    ("silver",       "Gold / Commodities"),
    ("commodity",    "Gold / Commodities"),
    ("international","International"),
    ("overseas",     "International"),
    ("global",       "International"),
    ("fund of fund", "Fund of Funds"),
    ("fof",          "Fund of Funds"),
]


def _cat_to_sector(category: str) -> str:
    low = category.lower()
    for kw, sector in _SECTOR_MAP:
        if kw in low:
            return sector
    return "Others"


def _sector_exposure(portfolio: list[dict]) -> dict:
    buckets: dict[str, float] = {}
    for f in portfolio:
        cat    = f.get("category") or "Uncategorised"
        sector = _cat_to_sector(cat)
        buckets[sector] = buckets.get(sector, 0) + (f.get("market_value") or 0)
    return {
        "labels": list(buckets.keys()),
        "values": [round(v, 2) for v in buckets.values()],
    }


# ---------------------------------------------------------------------------
# Chart 5 — Current vs Recommended Returns (Dropdown Comparison Table)
# ---------------------------------------------------------------------------

def _returns_comparison(portfolio: list[dict]) -> dict:
    funds = []
    for f in portfolio:
        rec = f.get("recommendation") or {}
        if not rec:
            continue
        r = f.get("returns") or {}
        rr = rec.get("returns") or {}
        funds.append({
            "current_name": f.get("matched_name") or _short_name(f.get("scheme_name", "")),
            "rec_name": rec.get("scheme_name") or "—",
            "current": {
                "1yr": r.get("1yr"),
                "3yr": r.get("3yr"),
                "5yr": r.get("5yr"),
            },
            "rec": {
                "1yr": rr.get("1yr"),
                "3yr": rr.get("3yr"),
                "5yr": rr.get("5yr"),
            },
        })
    return {"funds": funds}


# ---------------------------------------------------------------------------
# Chart 6 — Projected Growth (Line)
# Simulates portfolio value over 10 years at current CAGR vs recommended CAGR
# ---------------------------------------------------------------------------

PROJECTION_YEARS = 10


def _projection(portfolio: list[dict]) -> dict:
    years        = list(range(0, PROJECTION_YEARS + 1))
    total_market = sum(f.get("market_value") or 0 for f in portfolio)

    current_cagr = _weighted_avg_cagr(portfolio, use_rec=False)
    rec_cagr     = _weighted_avg_cagr(portfolio, use_rec=True)

    current_values = [round(total_market * ((1 + current_cagr / 100) ** y), 2) for y in years]
    rec_values     = [round(total_market * ((1 + rec_cagr     / 100) ** y), 2) for y in years]

    return {
        "years":               years,
        "current_values":      current_values,
        "recommended_values":  rec_values,
        "current_cagr":        round(current_cagr, 2),
        "rec_cagr":            round(rec_cagr, 2),
    }


def _fund_return(fund_or_metrics: dict) -> float | None:
    """
    Best available return figure for CAGR projection.
    Prefers rolling 3yr avg (more robust) over point-to-point.
    Priority: rolling_3yr_avg → 3yr → 5yr → 1yr.
    """
    risk = fund_or_metrics.get("risk") or {}
    rolling = risk.get("rolling_3yr_avg")
    if rolling is not None:
        return rolling
    returns = fund_or_metrics.get("returns") or {}
    for period in ("3yr", "5yr", "1yr"):
        v = returns.get(period)
        if v is not None:
            return v
    return None


def _weighted_avg_cagr(portfolio: list[dict], use_rec: bool = False) -> float:
    """
    Market-value-weighted average CAGR across the portfolio.
    Uses rolling 3yr avg CAGR per fund where available; falls back to
    point-to-point 3yr → 5yr → 1yr.
    For recommended portfolio: funds without a recommendation keep their
    current return (no switch = no change in projected growth).
    """
    total_market = sum(f.get("market_value") or 0 for f in portfolio)
    if total_market == 0:
        return 8.0

    weighted_sum = 0.0
    for f in portfolio:
        weight = (f.get("market_value") or 0) / total_market
        if use_rec:
            rec = f.get("recommendation") or {}
            ret = _fund_return(rec) if rec else None
            if ret is None:
                ret = _fund_return(f)
        else:
            ret = _fund_return(f)
        weighted_sum += weight * (ret if ret is not None else 8.0)

    return weighted_sum


# ---------------------------------------------------------------------------
# Flags — funds with low match confidence
# ---------------------------------------------------------------------------

def _flags(portfolio: list[dict]) -> list[dict]:
    flags = []
    for f in portfolio:
        if f.get("match_status") in ("needs_review", "not_found"):
            flags.append({
                "scheme_name": f.get("scheme_name"),
                "match_status": f.get("match_status"),
                "match_score": f.get("match_score"),
                "matched_name": f.get("matched_name"),
            })
    return flags


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _short_name(name: str) -> str:
    """Truncate long fund names for chart labels."""
    words = name.split()
    return " ".join(words[:5]) if len(words) > 5 else name


def _empty() -> dict:
    return {
        "summary": {
            "total_invested": 0, "total_market_value": 0,
            "total_gain_loss": 0, "total_gain_loss_pct": 0, "num_funds": 0,
        },
        "charts": {},
        "flags": [],
    }
