import math


_SECTOR_COLORS = {
    "Equity":        "#00d4ff",
    "Debt":          "#10b981",
    "Hybrid":        "#f59e0b",
    "Gold":          "#a78bfa",
    "International": "#fb923c",
    "Others":        "#64748b",
}

_CHART_PALETTE = [
    "#00d4ff", "#10b981", "#f59e0b", "#a78bfa",
    "#fb923c", "#ec4899", "#34d399", "#818cf8",
]


def build_sip_dashboard_data(sip_funds: list) -> dict:
    if not sip_funds:
        return _empty()

    total_sip    = sum(f.get("sip_amount", 0) for f in sip_funds)
    success_ct   = sum(1 for f in sip_funds if f.get("status") == "success")
    fail_ct      = sum(1 for f in sip_funds if f.get("status") == "fail")
    pending_ct   = sum(1 for f in sip_funds if f.get("status") == "pending")

    # ── Sector / Category / Fund allocation (weighted by SIP amount) ──
    sector_map = {}
    cat_map    = {}
    fund_alloc_labels = []
    fund_alloc_values = []

    for f in sip_funds:
        amt    = f.get("sip_amount", 0)
        sector = _classify_sector(f.get("category", ""))
        cat    = _simplify_category(f.get("category", ""))
        name   = _short_name(f.get("matched_name") or f.get("fund_name", ""))

        sector_map[sector] = sector_map.get(sector, 0) + amt
        cat_map[cat]       = cat_map.get(cat, 0) + amt
        fund_alloc_labels.append(name)
        fund_alloc_values.append(amt)

    sector_labels = list(sector_map.keys())
    sector_colors = [_SECTOR_COLORS.get(s, "#64748b") for s in sector_labels]

    cat_labels = list(cat_map.keys())
    cat_colors = [_CHART_PALETTE[i % len(_CHART_PALETTE)] for i in range(len(cat_labels))]

    fa_colors = [_CHART_PALETTE[i % len(_CHART_PALETTE)] for i in range(len(fund_alloc_labels))]

    # ── Performance data ──
    perf_labels, perf_1yr, perf_3yr = [], [], []
    for f in sip_funds:
        r = f.get("returns") or {}
        perf_labels.append(_short_name(f.get("matched_name") or f.get("fund_name", "")))
        perf_1yr.append(r.get("1yr"))
        perf_3yr.append(r.get("3yr"))

    # ── NAV 52-week data ──
    nav_52w = []
    for f in sip_funds:
        hi  = f.get("nav_52w_high")
        lo  = f.get("nav_52w_low")
        cur = f.get("current_nav")
        if hi and lo and cur:
            nav_52w.append({
                "name":    _short_name(f.get("matched_name") or f.get("fund_name", "")),
                "current": cur,
                "high":    hi,
                "low":     lo,
                "pct_pos": round((cur - lo) / (hi - lo) * 100, 1) if (hi - lo) > 0 else 50,
            })

    # ── Insight cards ──
    enriched    = [f for f in sip_funds if (f.get("returns") or {}).get("3yr") is not None]
    top_perf    = max(enriched, key=lambda f: f["returns"]["3yr"]) if enriched else None
    largest_sip = max(sip_funds, key=lambda f: f.get("sip_amount", 0)) if sip_funds else None

    # ── Stress test (reference = total monthly SIP × 12) ──
    annual_ref = total_sip * 12
    stress = []
    for drop_pct, label in [(20, "Mild Crash −20%"), (35, "Moderate Crash −35%"), (50, "Severe Crash −50%")]:
        stressed = annual_ref * (1 - drop_pct / 100)
        loss     = annual_ref - stressed
        rec_yrs  = _recovery_years(drop_pct)
        stress.append({
            "label":         label,
            "drop_pct":      drop_pct,
            "reference":     annual_ref,
            "stressed":      stressed,
            "loss":          loss,
            "recovery_years": rec_yrs,
        })

    return {
        "summary": {
            "total_monthly_sip": total_sip,
            "num_funds":         len(sip_funds),
            "success_count":     success_ct,
            "fail_count":        fail_ct,
            "pending_count":     pending_ct,
        },
        "charts": {
            "sector_exposure": {
                "labels": sector_labels,
                "values": list(sector_map.values()),
                "colors": sector_colors,
            },
            "category_exposure": {
                "labels": cat_labels,
                "values": list(cat_map.values()),
                "colors": cat_colors,
            },
            "fund_allocation": {
                "labels": fund_alloc_labels,
                "values": fund_alloc_values,
                "colors": fa_colors,
            },
            "performance": {
                "labels": perf_labels,
                "1yr":    perf_1yr,
                "3yr":    perf_3yr,
            },
            "nav_52w":     nav_52w,
            "stress_test": stress,
        },
        "insights": {
            "top_performer": top_perf,
            "largest_sip":  largest_sip,
        },
    }


# ── Helpers ──

def _classify_sector(category: str) -> str:
    c = (category or "").lower()
    if "equity" in c:                          return "Equity"
    if "debt" in c or "income" in c:           return "Debt"
    if "hybrid" in c or "balanced" in c:       return "Hybrid"
    if "gold" in c:                            return "Gold"
    if "international" in c or "overseas" in c: return "International"
    return "Others"


def _simplify_category(category: str) -> str:
    if not category:
        return "Other"
    if " - " in category:
        return category.split(" - ", 1)[1].replace(" Fund", "").strip()
    return category


def _short_name(name: str, max_len: int = 22) -> str:
    if not name:
        return ""
    name = name.replace(" - Growth", "").replace(" - Direct Plan", "").strip()
    return name[:max_len] + "…" if len(name) > max_len else name


def _recovery_years(drop_pct: int) -> float:
    factor = 1 / (1 - drop_pct / 100)
    return round(math.log(factor) / math.log(1.12), 1)


def _empty() -> dict:
    return {
        "summary": {
            "total_monthly_sip": 0,
            "num_funds": 0,
            "success_count": 0,
            "fail_count": 0,
            "pending_count": 0,
        },
        "charts": {
            "sector_exposure":   {"labels": [], "values": [], "colors": []},
            "category_exposure": {"labels": [], "values": [], "colors": []},
            "fund_allocation":   {"labels": [], "values": [], "colors": []},
            "performance":       {"labels": [], "1yr": [], "3yr": []},
            "nav_52w":           [],
            "stress_test":       [],
        },
        "insights": {"top_performer": None, "largest_sip": None},
    }
