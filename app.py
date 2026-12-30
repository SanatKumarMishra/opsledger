"""OpsLedger Flask application factory and Render/local entrypoint."""

from __future__ import annotations

import os
from datetime import timedelta
from flask import Flask

from config import settings
from database.seed import seed_database
from knowledge_base.retriever import get_retriever
from routes.api import api_bp
from routes.pages import pages_bp


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = settings.secret_key
    app.config["JSON_SORT_KEYS"] = False
    app.config["SESSION_COOKIE_NAME"] = settings.session_cookie_name
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = settings.session_cookie_secure
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=settings.session_lifetime_hours)

    # Auto-initialize & seed SQLite DB on cold start (zero manual setup on Render)
    seed_database(force_reset=False)
    # Warm up hybrid policy retriever index
    get_retriever()

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp)

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_DEBUG", "0") == "1")
