import json
import re
import uuid
from datetime import datetime

from flask import Blueprint, render_template, request, redirect, url_for, abort, jsonify

from app.modules.storage.sip_store import (
    get_sip_client, save_sip_client, patch_sip_client,
)
from app.modules.analytics.sip_analytics import build_sip_dashboard_data
from app.modules.funds.enricher import enrich_portfolio

sip_bp = Blueprint("sip", __name__)


def _gen_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return f"sip-{slug}-{datetime.now().strftime('%Y%m%d%H%M%S')}"


# ── Create SIP client ──────────────────────────────────────────────────────────

@sip_bp.route("/sip/new", methods=["POST"])
def new_sip_client():
    name = request.form.get("sip_client_name", "").strip()
    if not name:
        return redirect(url_for("clients.home"))
    client_id = _gen_id(name)
    save_sip_client({
        "client_id":   client_id,
        "client_name": name,
        "client_type": "sip",
        "sip_funds":   [],
        "sip_goals":   [],
        "created_at":  datetime.now().isoformat(),
    })
    return redirect(url_for("sip.sip_input_page", client_id=client_id))


# ── SIP fund input ─────────────────────────────────────────────────────────────

@sip_bp.route("/sip/<client_id>/input", methods=["GET"])
def sip_input_page(client_id):
    client = get_sip_client(client_id)
    if not client:
        abort(404)
    return render_template("pages/sip_input.html", client=client)


@sip_bp.route("/sip/<client_id>/input", methods=["POST"])
def sip_input_save(client_id):
    client = get_sip_client(client_id)
    if not client:
        abort(404)

    names    = request.form.getlist("fund_name")
    amounts  = request.form.getlist("sip_amount")
    statuses = request.form.getlist("status")

    raw = []
    for name, amt, status in zip(names, amounts, statuses):
        name = name.strip()
        if not name:
            continue
        try:
            amt = float(amt)
        except (ValueError, TypeError):
            amt = 0
        raw.append({
            "scheme_name":   name,
            "search_query":  name,
            "fund_name":     name,
            "sip_amount":    amt,
            "status":        status,
            "invested_value": amt,   # placeholder — enricher needs these fields
            "market_value":   amt,
        })

    enriched = enrich_portfolio(raw) if raw else []

    sip_funds = []
    for orig, ef in zip(raw, enriched):
        sip_funds.append({
            "fund_name":    orig["fund_name"],
            "sip_amount":   orig["sip_amount"],
            "status":       orig["status"],
            "scheme_code":  ef.get("scheme_code"),
            "matched_name": ef.get("matched_name"),
            "match_score":  ef.get("match_score"),
            "match_status": ef.get("match_status"),
            "fund_house":   ef.get("fund_house"),
            "category":     ef.get("category"),
            "scheme_type":  ef.get("scheme_type"),
            "current_nav":  ef.get("current_nav"),
            "nav_date":     ef.get("nav_date"),
            "nav_52w_high": ef.get("nav_52w_high"),
            "nav_52w_low":  ef.get("nav_52w_low"),
            "returns":      ef.get("returns", {"1yr": None, "3yr": None, "5yr": None}),
            "risk":         ef.get("risk"),
        })

    client["sip_funds"] = sip_funds
    save_sip_client(client)
    return redirect(url_for("sip.sip_dashboard", client_id=client_id))


# ── SIP dashboard ──────────────────────────────────────────────────────────────

@sip_bp.route("/sip/<client_id>/dashboard")
def sip_dashboard(client_id):
    client = get_sip_client(client_id)
    if not client:
        abort(404)
    sip_funds      = client.get("sip_funds", [])
    dashboard_data = build_sip_dashboard_data(sip_funds)
    return render_template(
        "pages/sip_dashboard.html",
        client=client,
        sip_funds=sip_funds,
        dashboard_data=dashboard_data,
        dashboard_json=json.dumps(dashboard_data),
    )


# ── SIP goal APIs ──────────────────────────────────────────────────────────────

@sip_bp.route("/api/sip/<client_id>/goals", methods=["POST"])
def save_sip_goal(client_id):
    client = get_sip_client(client_id)
    if not client:
        return jsonify({"error": "not found"}), 404

    body = request.get_json(silent=True) or {}
    goal = {
        "id":            str(uuid.uuid4()),
        "name":          body.get("name", ""),
        "target_corpus": float(body.get("target_corpus", 0)),
        "target_year":   int(body.get("target_year", datetime.now().year + 10)),
        "created_at":    datetime.now().isoformat(),
    }
    goals = client.get("sip_goals", [])
    goals.append(goal)
    patch_sip_client(client_id, {"sip_goals": goals})
    return jsonify({"ok": True, "goal": goal})


@sip_bp.route("/api/sip/<client_id>/goals/<goal_id>", methods=["DELETE"])
def delete_sip_goal(client_id, goal_id):
    client = get_sip_client(client_id)
    if not client:
        return jsonify({"error": "not found"}), 404
    goals = [g for g in client.get("sip_goals", []) if g["id"] != goal_id]
    patch_sip_client(client_id, {"sip_goals": goals})
    return jsonify({"ok": True})
