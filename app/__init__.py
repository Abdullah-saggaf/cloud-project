"""MediConnect: teleconsultation and patient management portal."""
from flask import Flask, render_template
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

from . import patient, provider, public, seed
from .ai import init_ai
from .auth import init_auth
from .clock import format_date, format_time
from .config import load_settings
from .extensions import csrf, db
from .ui import init_ui


def create_app(config=None):
    app = Flask(__name__)
    app.logger.setLevel("INFO")  # so successful sign-ins are logged too
    app.config.from_mapping(load_settings())
    app.config.update(config or {})
    for name, setting in (("SECRET_KEY", "SECRET_KEY"), ("DATABASE_URL", "SQLALCHEMY_DATABASE_URI")):
        if not app.config[setting]:
            raise RuntimeError(f"Set {name} before running in production.")

    # The cloud load balancer ends HTTPS, so trust one hop of its headers.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    csrf.init_app(app)

    app.jinja_env.filters.update(date=format_date, time=format_time)
    init_ui(app)

    init_auth(app)
    init_ai(app)
    for module in (public, patient, provider, seed):
        app.register_blueprint(module.bp)

    register_error_pages(app)
    app.after_request(add_security_headers)
    return app


def register_error_pages(app):
    # The login module provides the 403 page.
    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(CSRFError)
    def expired_form(error):
        return render_template("errors/expired.html"), 400

    @app.errorhandler(500)
    def server_error(error):
        db.session.rollback()
        return render_template("errors/500.html"), 500


def add_security_headers(response):
    # Scripts and styles load only from this site, which blocks injected scripts.
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; object-src 'none'; "
        "base-uri 'self'; frame-ancestors 'none'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response
