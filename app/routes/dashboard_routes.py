import json
from flask import Blueprint, render_template, abort
from app.modules.storage.client_store import get_client
from app.modules.analytics.portfolio_analytics import build_dashboard_data

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/client/<client_id>/dashboard")
def client_dashboard(client_id):
    client = get_client(client_id)
    if not client:
        abort(404)

    dashboard_data = build_dashboard_data(client.get("portfolio", []))

    return render_template(
        "pages/dashboard.html",
        client=client,
        portfolio=client.get("portfolio", []),
        history=client.get("history", []),
        dashboard_json=json.dumps(dashboard_data),
        dashboard_data=dashboard_data,
    )
