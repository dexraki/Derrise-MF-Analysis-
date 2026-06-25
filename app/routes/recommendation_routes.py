import time
from flask import Blueprint, request, jsonify
from app.modules.storage.client_store import get_client, save_client
from app.modules.recommendations.engine import attach_recommendations, override_recommendation, clear_override, remove_recommendation
from app.modules.funds.mfapi_client import search_funds
from app.modules.utils.logger import get_logger

log = get_logger(__name__)
recommendation_bp = Blueprint("recommendations", __name__)


@recommendation_bp.route("/api/funds/search")
def fund_search():
    """Live fund search for the override modal."""
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify([])
    return jsonify(search_funds(query)[:15])


@recommendation_bp.route("/api/client/<client_id>/recommendations/generate", methods=["POST"])
def generate_recommendations(client_id):
    """
    Run dynamic mfapi-based recommendations for a client's portfolio.
    Called asynchronously from the dashboard JS after the page loads.
    """
    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    portfolio = client.get("portfolio", [])
    if not portfolio:
        return jsonify({"status": "no_portfolio"})

    try:
        t0 = time.perf_counter()
        log.info("▶ Generating recommendations  client=%s  funds=%d", client_id, len(portfolio))
        portfolio = attach_recommendations(portfolio)
        client["portfolio"] = portfolio
        client["recommendations_ready"] = True
        save_client(client)
        log.info("✓ Recommendations done  elapsed=%.2fs", time.perf_counter() - t0)
    except Exception as e:
        log.exception("Recommendation generation failed for client=%s", client_id)
        return jsonify({"error": str(e)}), 500

    return jsonify({
        "status": "ok",
        "recommendations": [
            {
                "scheme_name": f["scheme_name"],
                "recommendation": f.get("recommendation"),
            }
            for f in portfolio
        ],
    })


@recommendation_bp.route("/api/client/<client_id>/override", methods=["POST"])
def set_override(client_id):
    """Set a manual recommendation override for one fund."""
    data = request.get_json()
    scheme_name = data.get("scheme_name")
    override_code = data.get("override_scheme_code")

    if not scheme_name or not override_code:
        return jsonify({"error": "scheme_name and override_scheme_code required"}), 400

    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    portfolio = override_recommendation(client.get("portfolio", []), scheme_name, override_code)
    client["portfolio"] = portfolio
    save_client(client)
    return jsonify({"status": "ok"})


@recommendation_bp.route("/api/client/<client_id>/override/clear", methods=["POST"])
def clear_override_route(client_id):
    """Remove a manual override, restoring dynamic recommendation."""
    data = request.get_json()
    scheme_name = data.get("scheme_name")

    if not scheme_name:
        return jsonify({"error": "scheme_name required"}), 400

    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    portfolio = clear_override(client.get("portfolio", []), scheme_name)
    client["portfolio"] = portfolio
    save_client(client)
    return jsonify({"status": "ok"})


@recommendation_bp.route("/api/client/<client_id>/recommendation/dismiss", methods=["POST"])
def dismiss_recommendation_route(client_id):
    """Dismiss a recommendation — it won't be regenerated on next run."""
    data = request.get_json()
    scheme_name = data.get("scheme_name")

    if not scheme_name:
        return jsonify({"error": "scheme_name required"}), 400

    client = get_client(client_id)
    if not client:
        return jsonify({"error": "Client not found"}), 404

    portfolio = remove_recommendation(client.get("portfolio", []), scheme_name)
    client["portfolio"] = portfolio
    save_client(client)
    return jsonify({"status": "ok"})
