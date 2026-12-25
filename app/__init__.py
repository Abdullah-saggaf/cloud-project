"""MediConnect: teleconsultation and patient management portal."""
from flask import Flask, current_app, render_template
from flask_wtf.csrf import CSRFError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.routing import IntegerConverter

from . import consultation, files, patient, practice, provider, public, seed, storage
from .ai import init_ai
from .auth import init_auth
from .clock import format_date, format_time
from .config import load_settings
from .extensions import csrf, db
from .ui import init_ui

LARGEST_ID = 2**31 - 1  # what a number column holds in every database


class RecordId(IntegerConverter):
    """The <int:...> in page addresses. A number no record can have gives a 404."""

    def __init__(self, map, **options):
        super().__init__(map, **{"max": LARGEST_ID, **options})


def create_app(config=None):
    app = Flask(__name__)
    app.url_map.converters["int"] = RecordId
    app.logger.setLevel("INFO")  # so successful sign-ins are logged too
    app.config.from_mapping(load_settings())
    app.config.update(config or {})
    for name, setting in (("SECRET_KEY", "SECRET_KEY"), ("DATABASE_URL", "SQLALCHEMY_DATABASE_URI")):
        if not app.config[setting]:
            raise RuntimeError(f"Set {name} before running in production.")

    storage.check_settings(app.config, production=app.config["PRODUCTION"])

    # The cloud load balancer ends HTTPS, so trust one hop of its headers.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    csrf.init_app(app)

    app.jinja_env.filters.update(date=format_date, time=format_time)
    init_ui(app)

    init_auth(app)
    init_ai(app)
    for module in (public, patient, provider, practice, files, consultation, seed):
        app.register_blueprint(module.bp)

    register_error_pages(app)
    app.after_request(add_security_headers)
    return app


def register_error_pages(app):
    # The login module provides the 403 page.
    @app.errorhandler(404)
    @app.errorhandler(405)  # the address of a button, opened as a page
    def not_found(error):
        return render_template("errors/404.html"), error.code

    @app.errorhandler(413)
    def too_large(error):
        return render_template("errors/too_large.html"), 413

    @app.errorhandler(CSRFError)
    def expired_form(error):
        return render_template("errors/expired.html"), 400

    @app.errorhandler(IntegrityError)
    @app.errorhandler(StaleDataError)
    def changed_meanwhile(error):
        """Two people, or a double click, changed the same record at the same moment."""
        db.session.rollback()
        return render_template("errors/changed.html"), 409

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
    response.headers.setdefault(
        "Permissions-Policy", "camera=(self), microphone=(self), display-capture=(self)"
    )
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if current_app.config["PRODUCTION"]:
        # After the first visit, browsers use only HTTPS for this site for a year.
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response
