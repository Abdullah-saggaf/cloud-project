"""Sign-in, registration and sign-out pages."""
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, logout_user
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import PATIENT, PROVIDER

from .accounts import (
    create_user,
    find_by_email,
    go_to_next_page,
    normalise_email,
    start_session,
)
from .oidc import sign_out_url

bp = Blueprint("auth", __name__, url_prefix="/auth", template_folder="templates")

MIN_PASSWORD = 10
MAX_PASSWORD = 128  # hashing a huge password would tie up the server

# Checked when the email is unknown, so both kinds of failure take equally long.
UNKNOWN_USER_HASH = generate_password_hash("no account has this password")


def cloud_mode():
    return current_app.config["AUTH_MODE"] == "oidc"


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return go_to_next_page(current_user, request.args.get("next"))
    if request.method == "GET":
        return render_template("auth/login.html", email="", cloud=cloud_mode())
    if cloud_mode():
        abort(404)  # passwords are checked by the identity provider, not here

    email = normalise_email(request.form.get("email"))
    password = request.form.get("password", "")[:MAX_PASSWORD]
    user = find_by_email(email)
    stored_hash = (user and user.password_hash) or UNKNOWN_USER_HASH
    password_matches = check_password_hash(stored_hash, password)

    if user and user.password_hash and password_matches:
        start_session(user)
        return go_to_next_page(user, request.args.get("next"))

    current_app.logger.warning("Failed sign-in from %s", request.remote_addr)
    # The same message for both cases, so it does not reveal who has an account.
    error = "Email or password is incorrect."
    return render_template("auth/login.html", email=email, error=error), 401


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return go_to_next_page(current_user, request.args.get("next"))
    if cloud_mode():
        return redirect(url_for("auth.login"))  # new accounts start there too
    if request.method == "GET":
        form = {"role": request.args.get("role", PATIENT)}
        return render_template("auth/register.html", form=form, errors=[])

    form = {
        "full_name": request.form.get("full_name", "").strip(),
        "email": normalise_email(request.form.get("email")),
        "role": request.form.get("role", ""),
    }
    password = request.form.get("password", "")
    errors = registration_errors(form, password, request.form.get("confirm_password"))

    if not errors:
        try:
            user = create_user(**form, password_hash=generate_password_hash(password))
            db.session.commit()
        except IntegrityError:  # someone registered this email a moment ago
            db.session.rollback()
            errors = [EMAIL_TAKEN]
        else:
            start_session(user)
            return go_to_next_page(user, request.args.get("next"))

    return render_template("auth/register.html", form=form, errors=errors), 400


EMAIL_TAKEN = "This email already has an account. Sign in instead."


def registration_errors(form, password, confirm_password):
    errors = []
    if not 1 <= len(form["full_name"]) <= 120:
        errors.append("Enter your full name.")
    name, _, domain = form["email"].partition("@")
    if not name or "." not in domain or " " in form["email"] or len(form["email"]) > 255:
        errors.append("Enter a valid email address.")
    elif find_by_email(form["email"]):
        errors.append(EMAIL_TAKEN)
    if form["role"] not in (PATIENT, PROVIDER):
        errors.append("Choose patient or healthcare provider.")
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        errors.append(
            f"Use a password of at least {MIN_PASSWORD} characters "
            f"and at most {MAX_PASSWORD}."
        )
    elif password != confirm_password:
        errors.append("The passwords do not match.")
    return errors


@bp.post("/logout")
def logout():
    kept_token = session.get("id_token_parts")
    session.clear()
    logout_user()
    # In cloud mode, also end the session at the identity provider. Otherwise
    # the next person at this computer could sign in without a password.
    cloud_url = sign_out_url(kept_token) if cloud_mode() else None
    if cloud_url:
        # The address holds the ID token, which can be too long for a redirect header.
        response = make_response(render_template("auth/signing_out.html", url=cloud_url))
        response.headers["Cache-Control"] = "no-store"
    else:
        response = redirect(url_for("auth.login"))
    flash("You are signed out.", "success")  # last, so that the sign-in page shows it
    return response
