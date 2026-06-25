"""
Computes fund performance metrics from mfapi NAV history.

mfapi returns NAV history as:
  data: [ {"date": "01-06-2024", "nav": "142.5678"}, ... ]
  (newest first)
"""

import math
from datetime import datetime, timedelta


DATE_FORMAT = "%d-%m-%Y"

# Risk-free rate used for Sharpe calculation (India 10yr G-Sec approx.)
_RISK_FREE_ANNUAL = 6.5


def compute_metrics(fund_data: dict) -> dict:
    """
    Takes a raw mfapi response dict and returns computed metrics.
    """
    meta = fund_data.get("meta", {})
    nav_history = fund_data.get("data", [])  # newest first

    if not nav_history:
        return _empty_metrics(meta)

    navs = _parse_navs(nav_history)
    if not navs:
        return _empty_metrics(meta)

    latest_date, latest_nav = navs[0]
    navs_365 = [(d, n) for d, n in navs if d >= latest_date - timedelta(days=365)]

    high_52w = max(n for _, n in navs_365) if navs_365 else None
    low_52w  = min(n for _, n in navs_365) if navs_365 else None

    risk = {
        "rolling_3yr_avg":    _rolling_cagr_avg(navs, years=3, step_days=30),
        "sharpe_ratio":       _sharpe_ratio(navs),
        "max_drawdown_pct":   _max_drawdown(navs),
        "volatility_annual":  _annual_volatility(navs),
    }

    return {
        "fund_house":        meta.get("fund_house", ""),
        "scheme_name_mfapi": meta.get("scheme_name", ""),
        "category":          meta.get("scheme_category", ""),
        "scheme_type":       meta.get("scheme_type", ""),
        "current_nav":       round(latest_nav, 4),
        "nav_date":          latest_date.strftime(DATE_FORMAT),
        "nav_52w_high":      round(high_52w, 4) if high_52w else None,
        "nav_52w_low":       round(low_52w,  4) if low_52w  else None,
        "returns": {
            "1yr": _cagr(navs, latest_date, 1),
            "3yr": _cagr(navs, latest_date, 3),
            "5yr": _cagr(navs, latest_date, 5),
        },
        "risk": risk,
        "alpha": None,
        "beta":  None,
        "sector_allocation": None,
    }


# ---------------------------------------------------------------------------
# Risk / quality metrics (computed from NAV history)
# ---------------------------------------------------------------------------

def _rolling_cagr_avg(navs: list, years: int = 3, step_days: int = 30) -> float | None:
    """
    Average of all point-to-point CAGR windows of length `years`, stepping
    backward by `step_days`. More robust than a single point-to-point figure
    because it smooths out lucky/unlucky start dates.

    Requires at least (years * 365 + step_days) days of NAV history.
    """
    if not navs:
        return None
    latest_date = navs[0][0]
    oldest_date = navs[-1][0]
    span_needed = timedelta(days=years * 365 + step_days)
    if (latest_date - oldest_date) < span_needed:
        return None  # not enough history

    values: list[float] = []
    end = latest_date
    while True:
        start = end - timedelta(days=years * 365)
        if start < oldest_date:
            break
        end_nav   = _nav_on_or_before(navs, end)
        start_nav = _nav_on_or_before(navs, start)
        if end_nav and start_nav and start_nav > 0:
            cagr = ((end_nav / start_nav) ** (1.0 / years) - 1) * 100
            values.append(cagr)
        end -= timedelta(days=step_days)

    if not values:
        return None
    return round(sum(values) / len(values), 2)


def _sharpe_ratio(navs: list, lookback_days: int = 1095) -> float | None:
    """
    Annualized Sharpe ratio computed from daily NAV returns over the last
    `lookback_days` (~3 years). Risk-free rate: _RISK_FREE_ANNUAL %.

    Sharpe = (annualised_return - rf) / annualised_std_dev
    """
    if not navs:
        return None
    latest_date = navs[0][0]
    cutoff = latest_date - timedelta(days=lookback_days)
    recent = sorted(((d, n) for d, n in navs if d >= cutoff), key=lambda x: x[0])

    if len(recent) < 60:
        return None

    daily_rets = [
        recent[i][1] / recent[i - 1][1] - 1
        for i in range(1, len(recent))
        if recent[i - 1][1] > 0
    ]
    if len(daily_rets) < 50:
        return None

    n       = len(daily_rets)
    mean_r  = sum(daily_rets) / n
    std_r   = math.sqrt(sum((r - mean_r) ** 2 for r in daily_rets) / n)

    if std_r == 0:
        return None

    ann_return = mean_r * 252
    ann_std    = std_r  * math.sqrt(252)
    rf         = _RISK_FREE_ANNUAL / 100

    return round((ann_return - rf) / ann_std, 3)


def _max_drawdown(navs: list, lookback_days: int = 1095) -> float | None:
    """
    Worst peak-to-trough drawdown (%) over the last `lookback_days`.
    Returns a negative number (e.g. -25.3 means a 25.3% drawdown).
    """
    if not navs:
        return None
    latest_date = navs[0][0]
    cutoff = latest_date - timedelta(days=lookback_days)
    recent = sorted(((d, n) for d, n in navs if d >= cutoff), key=lambda x: x[0])

    if len(recent) < 2:
        return None

    peak   = recent[0][1]
    max_dd = 0.0
    for _, nav in recent:
        if nav > peak:
            peak = nav
        if peak > 0:
            dd = (nav - peak) / peak * 100
            if dd < max_dd:
                max_dd = dd

    return round(max_dd, 2)


def _annual_volatility(navs: list, lookback_days: int = 1095) -> float | None:
    """Annualized standard deviation of daily returns (%)."""
    if not navs:
        return None
    latest_date = navs[0][0]
    cutoff = latest_date - timedelta(days=lookback_days)
    recent = sorted(((d, n) for d, n in navs if d >= cutoff), key=lambda x: x[0])

    if len(recent) < 60:
        return None

    daily_rets = [
        recent[i][1] / recent[i - 1][1] - 1
        for i in range(1, len(recent))
        if recent[i - 1][1] > 0
    ]
    if len(daily_rets) < 50:
        return None

    n      = len(daily_rets)
    mean_r = sum(daily_rets) / n
    std_r  = math.sqrt(sum((r - mean_r) ** 2 for r in daily_rets) / n)

    return round(std_r * math.sqrt(252) * 100, 2)


# ---------------------------------------------------------------------------
# Point-to-point CAGR helpers (still used for 1yr/3yr/5yr labels on UI)
# ---------------------------------------------------------------------------

def _parse_navs(nav_history: list) -> list[tuple]:
    """Parse and sort NAV history into (date, float) tuples, newest first."""
    parsed = []
    for entry in nav_history:
        try:
            date = datetime.strptime(entry["date"], DATE_FORMAT)
            nav  = float(entry["nav"])
            parsed.append((date, nav))
        except (KeyError, ValueError):
            continue
    return sorted(parsed, key=lambda x: x[0], reverse=True)


def _cagr(navs: list, latest_date: datetime, years: int) -> float | None:
    """Compute CAGR over `years` years."""
    target_date = latest_date - timedelta(days=years * 365)
    past_nav    = _nav_on_or_before(navs, target_date)
    if past_nav is None or past_nav <= 0:
        return None
    current_nav = navs[0][1]
    cagr = ((current_nav / past_nav) ** (1.0 / years) - 1) * 100
    return round(cagr, 2)


def _nav_on_or_before(navs: list, target_date: datetime) -> float | None:
    """Find the NAV closest to (and on or before) target_date."""
    for date, nav in navs:
        if date <= target_date:
            return nav
    return None


def _empty_metrics(meta: dict) -> dict:
    return {
        "fund_house":        meta.get("fund_house", ""),
        "scheme_name_mfapi": meta.get("scheme_name", ""),
        "category":          meta.get("scheme_category", ""),
        "scheme_type":       meta.get("scheme_type", ""),
        "current_nav":       None,
        "nav_date":          None,
        "nav_52w_high":      None,
        "nav_52w_low":       None,
        "returns":           {"1yr": None, "3yr": None, "5yr": None},
        "risk": {
            "rolling_3yr_avg":   None,
            "sharpe_ratio":      None,
            "max_drawdown_pct":  None,
            "volatility_annual": None,
        },
        "alpha": None,
        "beta":  None,
        "sector_allocation": None,
    }
