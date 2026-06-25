from flask import Flask
from app.config import SECRET_KEY, UPLOAD_FOLDER, MAX_CONTENT_LENGTH
import os
import threading


def create_app():
    app = Flask(__name__, template_folder="templates", static_folder="static")

    app.config["SECRET_KEY"] = SECRET_KEY
    app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
    app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

    # Register route blueprints
    from app.routes.client_routes import client_bp
    from app.routes.upload_routes import upload_bp
    from app.routes.dashboard_routes import dashboard_bp
    from app.routes.recommendation_routes import recommendation_bp
    from app.routes.goal_routes import goal_bp
    from app.routes.sip_routes import sip_bp

    app.register_blueprint(client_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(recommendation_bp)
    app.register_blueprint(goal_bp)
    app.register_blueprint(sip_bp)

    # Pre-warm the local fund index in the background so the first upload is fast.
    # Runs in a daemon thread — harmless if it fails (matching falls back to HTTP search).
    def _warm_index():
        import logging
        _log = logging.getLogger("fund_index.warmup")
        try:
            from app.modules.funds.fund_index import load_index
            _log.info("Pre-warming fund index...")
            ok = load_index()
            _log.info("Fund index warm-up %s", "OK" if ok else "FAILED")
        except Exception as e:
            _log.warning("Fund index warm-up error: %s", e)

    threading.Thread(target=_warm_index, daemon=True).start()

    return app
