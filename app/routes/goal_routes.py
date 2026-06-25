import uuid
from flask import Blueprint, render_template, request, jsonify, abort
from app.modules.storage.client_store import get_client, patch_client_meta
from app.modules.analytics.portfolio_analytics import build_dashboard_data

goal_bp = Blueprint("goals", __name__)


@goal_bp.route("/client/<client_id>/goals")
def goals_page(client_id):
    client = get_client(client_id)
    if not client:
        abort(404)
    portfolio = client.get("portfolio", [])
    dashboard_data = build_dashboard_data(portfolio)
    return render_template(
        "pages/goals.html",
        client=client,
        portfolio=portfolio,
        goals=client.get("goals", []),
        dashboard_data=dashboard_data,
    )


@goal_bp.route("/api/client/<client_id>/goals", methods=["POST"])
def save_goal(client_id):
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    data = request.get_json()
    goals = client.get("goals", [])
    goal_id = data.get("id") or uuid.uuid4().hex[:8]

    goal = {
        "id": goal_id,
        "name": data.get("name", "New Goal").strip(),
        "target_corpus": float(data.get("target_corpus", 0)),
        "target_year": int(data.get("target_year", 2035)),
        "monthly_sip": float(data.get("monthly_sip", 0)),
        "lumpsum": float(data.get("lumpsum", 0)),
        "include_portfolio": bool(data.get("include_portfolio", True)),
    }

    goals = [g for g in goals if g.get("id") != goal_id]
    goals.append(goal)
    patch_client_meta(client_id, {"goals": goals})
    return jsonify({"status": "ok", "goal": goal})


@goal_bp.route("/api/client/<client_id>/goals/<goal_id>", methods=["DELETE"])
def delete_goal(client_id, goal_id):
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404
    goals = [g for g in client.get("goals", []) if g.get("id") != goal_id]
    patch_client_meta(client_id, {"goals": goals})
    return jsonify({"status": "ok"})
