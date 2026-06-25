from flask import Blueprint, render_template, request, redirect, url_for, flash
from app.modules.clients.client_manager import create_client, list_clients
from app.modules.storage.sip_store import get_all_sip_clients

client_bp = Blueprint("clients", __name__)


@client_bp.route("/", methods=["GET"])
def home():
    clients     = list_clients()
    sip_clients = get_all_sip_clients()
    return render_template("pages/home.html", clients=clients, sip_clients=sip_clients)


@client_bp.route("/client/new", methods=["POST"])
def new_client():
    name = request.form.get("client_name", "").strip()
    if not name:
        flash("Please enter a client name.", "error")
        return redirect(url_for("clients.home"))

    client = create_client(name)
    return redirect(url_for("upload.upload_page", client_id=client["client_id"]))
