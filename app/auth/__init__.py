"""Sign-in, sessions and role checks for MediConnect.

Other modules import only these names:

    from app.auth import current_user, init_auth, login_required, roles_required

See MODULE.md for the settings and for how each request is checked.
"""
from datetime import timedelta

from flask_login import current_user, login_required

from .access import login_manager, no_store_when_signed_in, roles_required, show_403

__all__ = ["current_user", "init_auth", "login_required", "roles_required"]

DEFAULTS = {
    "AUTH_MODE": "local",
    "AUTH_SESSION_MINUTES": "60",
    "AUTH_MAX_HOURS": "8",
    "OIDC_SCOPES": "openid profile email",
    "OIDC_ROLE_CLAIM": "roles",
    "OIDC_PROVIDER_VALUE": "provider",
}


def init_auth(app):
    """Connect this module to the app. Call it after db.init_app(app)."""
    from .oidc import init_oidc
    from .routes import bp

    for name, default in DEFAULTS.items():
        app.config[name] = app.config.get(name) or default

    mode = app.config["AUTH_MODE"]
    if mode == "oidc":
        init_oidc(app)
    elif mode != "local":
        raise ValueError(f"AUTH_MODE must be 'local' or 'oidc', not {mode!r}")

    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(
        minutes=int(app.config["AUTH_SESSION_MINUTES"])
    )
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    login_manager.init_app(app)
    app.register_blueprint(bp)
    app.register_error_handler(403, show_403)
    app.after_request(no_store_when_signed_in)
