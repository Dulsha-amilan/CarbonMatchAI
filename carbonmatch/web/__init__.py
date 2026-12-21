"""Flask web application factory for CarbonMatchAI."""

from __future__ import annotations

from pathlib import Path

from flask import Flask

from carbonmatch.config import cfg


def create_app() -> Flask:
    """Create and configure the CarbonMatchAI Flask application."""
    web_dir = Path(__file__).resolve().parent
    app = Flask(
        __name__,
        template_folder=str(web_dir / "templates"),
        static_folder=str(web_dir / "static"),
    )
    app.config["MAX_CONTENT_LENGTH"] = cfg.max_ifc_size_mb * 1024 * 1024
    app.config["JSON_SORT_KEYS"] = False

    from carbonmatch.web.routes import web_bp

    app.register_blueprint(web_bp)
    return app
