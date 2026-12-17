"""Application factory for the Examination Management Portal (EMP)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping, Optional

from flask import Flask, render_template

from emp.security import load_logged_in_account
from emp.storage import close_db, init_database


def create_app(test_config: Optional[Mapping[str, Any]] = None) -> Flask:
    """Create and configure the Flask application instance."""
    base_dir = Path(__file__).resolve().parent.parent
    app = Flask(
        __name__,
        instance_relative_config=False,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )

    app.config.from_mapping(
        SECRET_KEY=os.environ.get("EMP_SECRET_KEY", "emp-local-dev-secret-change-me"),
        DATABASE=str(base_dir / "instance" / "emp.sqlite3"),
        SEED_DEMO=True,
    )

    if test_config is not None:
        app.config.update(test_config)

    # Programmatically create SQLite tables and default Admin (+ sample data if enabled)
    init_database(app, seed_demo=bool(app.config.get("SEED_DEMO", True)))

    app.teardown_appcontext(close_db)
    app.before_request(load_logged_in_account)

    # Register blueprints
    from emp.views_admin import admin_bp
    from emp.views_api import api_bp
    from emp.views_auth import auth_bp
    from emp.views_examiner import examiner_bp
    from emp.views_student import student_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(examiner_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(api_bp)

    @app.template_filter("fmt_dt")
    def format_dt_filter(value: Optional[str]) -> str:
        if not value:
            return "-"
        return value.replace("T", " ")

    @app.errorhandler(403)
    def forbidden(_err: Any):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err: Any):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def server_error(_err: Any):
        return render_template("errors/500.html"), 500

    return app
