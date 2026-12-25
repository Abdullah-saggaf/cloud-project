"""Who is signed in, and what their role lets them open."""
import time
from functools import wraps

from flask import abort, current_app, redirect, render_template, request, session, url_for
from flask_login import LoginManager, current_user, login_required

from app.extensions import db
from app.models import User

login_manager = LoginManager()


@login_manager.user_loader
def load_user(user_id):
    """Read the user from the database on every request.

    The cookie holds only the user's id. The role always comes from the
    database, so a changed role or a deleted account takes effect at once.

    In cloud mode the role is copied from the provider at sign-in. A sign-in ends
    after AUTH_MAX_HOURS even in constant use, so that the copy cannot get old.
    """
    signed_in_for = time.time() - session.get("signed_in_at", 0)
    if signed_in_for > float(current_app.config["AUTH_MAX_HOURS"]) * 3600:
        return None
    return db.session.get(User, int(user_id))


@login_manager.unauthorized_handler
def ask_to_sign_in():
    """Send a signed-out visitor to sign in, then back to the page they wanted."""
    if request.method == "GET":
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
    return redirect(url_for("auth.login"))


def roles_required(*roles):
    """Allow only signed-in users with one of these roles. Others get a 403.

    @bp.get("/schedule")
    @roles_required("provider")
    def schedule(): ...
    """

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user.role not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapper

    return decorator


def show_403(error):
    current_app.logger.warning(
        "Access denied: user %s at %r", current_user.get_id(), request.path
    )
    return render_template("auth/403.html"), 403


def no_store_when_signed_in(response):
    """Keep private pages out of browser and proxy caches, so the Back button
    shows nothing after sign-out."""
    if request.endpoint != "static" and current_user.is_authenticated:
        response.headers["Cache-Control"] = "no-store"
    return response
