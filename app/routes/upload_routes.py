import time
from flask import Blueprint, render_template, request, redirect, url_for, flash
from app.modules.documents.file_handler import save_upload, is_allowed_file, delete_upload
from app.modules.extraction.gemini_extractor import extract_portfolio_from_file
from app.modules.funds.enricher import enrich_portfolio
from app.modules.storage.client_store import get_client, save_client
from app.modules.clients.client_manager import list_clients
from app.modules.utils.logger import get_logger

log = get_logger(__name__)
upload_bp = Blueprint("upload", __name__)


@upload_bp.route("/client/<client_id>/upload", methods=["GET"])
def upload_page(client_id):
    clients = list_clients()
    client = next((c for c in clients if c["client_id"] == client_id), None)
    return render_template("pages/upload.html", client_id=client_id, client=client)


@upload_bp.route("/client/<client_id>/upload", methods=["POST"])
def process_upload(client_id):
    file = request.files.get("portfolio_file")

    if not file or file.filename == "":
        flash("No file selected.", "error")
        return redirect(url_for("upload.upload_page", client_id=client_id))

    if not is_allowed_file(file.filename):
        flash("Unsupported file type. Please upload PDF, image, Excel, CSV, or Word.", "error")
        return redirect(url_for("upload.upload_page", client_id=client_id))

    t_request = time.perf_counter()
    log.info("▶ Upload  client=%s  file=%s", client_id, file.filename)
    file_path = None
    try:
        file_path, original_name = save_upload(file)

        t0 = time.perf_counter()
        extracted = extract_portfolio_from_file(file_path)
        log.info("Extraction  elapsed=%.2fs  funds=%d", time.perf_counter() - t0, len(extracted))

        if not extracted:
            flash("Could not extract any fund data from this document. Please try a different file.", "error")
            return redirect(url_for("upload.upload_page", client_id=client_id))

        t0 = time.perf_counter()
        enriched = enrich_portfolio(extracted)
        log.info("Enrichment  elapsed=%.2fs", time.perf_counter() - t0)

        existing    = get_client(client_id)
        client_name = existing["client_name"] if existing else client_id
        save_client({
            "client_id":             client_id,
            "client_name":           client_name,
            "source_file":           original_name,
            "portfolio":             enriched,
            "recommendations_ready": False,
        })
        log.info("✓ Upload complete  total=%.2fs", time.perf_counter() - t_request)

    except ValueError as e:
        log.error("Extraction error: %s", e)
        flash(f"Extraction error: {str(e)}", "error")
        return redirect(url_for("upload.upload_page", client_id=client_id))
    except Exception as e:
        log.exception("Unexpected error during upload")
        flash(f"An unexpected error occurred: {str(e)}", "error")
        return redirect(url_for("upload.upload_page", client_id=client_id))
    finally:
        if file_path:
            delete_upload(file_path)

    return redirect(url_for("dashboard.client_dashboard", client_id=client_id))
