"""Cloud sign-in with OpenID Connect (AUTH_MODE=oidc).

Works with any standard provider, such as Oracle Identity Domains or Microsoft
Entra. The steps (the "authorization code flow"):

1. /auth/oidc/start sends the browser to the provider with a random state,
   a nonce and a PKCE challenge, all remembered in the session.
2. The person signs in there. MediConnect never sees the password.
3. The provider sends the browser back to /auth/oidc/callback with a code.
4. The server swaps the code for an ID token. Authlib checks the state, and the
   token's signature, issuer, audience, nonce and expiry.
5. We find or create the matching user, set the role and start a session.
"""
from base64 import urlsafe_b64decode, urlsafe_b64encode

from authlib.integrations.flask_client import OAuth, OAuthError
from flask import Blueprint, current_app, flash, redirect, request, session, url_for
from flask_login import current_user
from requests import RequestException
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import PATIENT, PROVIDER, User, create_profile

from .accounts import (
    create_user,
    find_by_email,
    go_to_next_page,
    normalise_email,
    start_session,
)

bp = Blueprint("oidc", __name__, url_prefix="/auth/oidc")

REQUIRED_SETTINGS = ("OIDC_DISCOVERY_URL", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET")

# The session lives in a cookie. Browsers drop cookies over 4 KB, and web servers in front
# of the app often refuse an answer with more than 4 KB of headers in all.
MAX_SESSION_COOKIE = 2600


class SignInRefused(Exception):
    """The provider's answer is genuine, but we cannot use this account."""


def init_oidc(app):
    missing = [name for name in REQUIRED_SETTINGS if not app.config.get(name)]
    if missing:
        raise ValueError(f"AUTH_MODE=oidc also needs: {', '.join(missing)}")

    # Authlib expects the issuer to match the discovery address. Oracle names one issuer
    # for all its identity domains, so there it has to be given.
    issuer = app.config.get("OIDC_ISSUER")
    OAuth(app).register(
        "provider",
        **({"issuer": issuer} if issuer else {}),
        server_metadata_url=app.config["OIDC_DISCOVERY_URL"],
        client_id=app.config["OIDC_CLIENT_ID"],
        client_secret=app.config["OIDC_CLIENT_SECRET"],
        client_kwargs={
            "scope": app.config["OIDC_SCOPES"],
            "code_challenge_method": "S256",
            "default_timeout": 10,
        },
    )
    app.register_blueprint(bp)


def provider():
    return current_app.extensions["authlib.integrations.flask_client"].provider


@bp.get("/start")
def start():
    if current_user.is_authenticated:
        return go_to_next_page(current_user, request.args.get("next"))
    session.clear()  # forget earlier attempts that were not finished
    session["next"] = request.args.get("next")
    try:
        return provider().authorize_redirect(url_for("oidc.callback", _external=True))
    except (OAuthError, RequestException) as error:
        return sign_in_failed(error)


@bp.get("/callback")
def callback():
    try:
        token = provider().authorize_access_token(claims_options=issuer_check())
        user = user_from_claims(read_claims(token))
        db.session.commit()
    except SignInRefused as refused:
        db.session.rollback()
        flash(str(refused), "error")
        return redirect(url_for("auth.login"))
    except (OAuthError, RequestException, IntegrityError) as error:
        db.session.rollback()
        return sign_in_failed(error)

    next_page = session.get("next")
    start_session(user)
    remember_id_token(token["id_token"])
    return go_to_next_page(user, next_page)


def remember_id_token(id_token):
    """Keep the ID token in the session, because Oracle asks for it at sign-out.

    A token is two pieces of JSON and a signature, each written in base64. The JSON is
    kept as plain text, which Flask can compress, so a long token takes far less room.
    """
    header, claims, signature = id_token.split(".")
    session["id_token_parts"] = [urlsafe_b64decode(part + "==").decode() for part in (header, claims)]
    session["id_token_parts"].append(signature)
    cookie = current_app.session_interface.get_signing_serializer(current_app).dumps(dict(session))
    if len(cookie) > MAX_SESSION_COOKIE or recall_id_token(session["id_token_parts"]) != id_token:
        del session["id_token_parts"]  # sign_out_url() has a way without it


def recall_id_token(kept):
    header, claims, signature = kept
    parts = [urlsafe_b64encode(part.encode()).decode().rstrip("=") for part in (header, claims)]
    return ".".join([*parts, signature])


def issuer_check():
    """Accept OIDC_ISSUER with or without its last slash, since Oracle writes it both ways."""
    issuer = current_app.config.get("OIDC_ISSUER")
    if not issuer:
        return None  # Authlib then compares with the discovery document
    bare = issuer.rstrip("/")
    return {"iss": {"essential": True, "values": [bare, bare + "/"]}}


def sign_in_failed(error):
    current_app.logger.warning("Cloud sign-in failed: %s: %r", type(error).__name__, str(error))
    flash("Sign-in did not finish. Please try again.", "error")
    return redirect(url_for("auth.login"))


def read_claims(token):
    """Return the checked facts about the person.

    Some providers put the email or groups only in the userinfo endpoint, so
    ask there when they are missing from the ID token.
    """
    claims = token.get("userinfo")  # Authlib's name for the checked ID token
    if not claims:
        raise OAuthError(error="missing_id_token")
    if "email" not in claims or current_app.config["OIDC_ROLE_CLAIM"] not in claims:
        if provider().load_server_metadata().get("userinfo_endpoint"):
            claims = {**provider().userinfo(token=token), **claims}
    return claims


def user_from_claims(claims):
    """Find or create the user for these claims. The caller commits.

    People are matched by "sub", the provider's permanent id. Email is not safe
    for that, because at some providers a person can type any address.
    """
    email = normalise_email(claims.get("email"))
    role = role_from_claims(claims)
    name = (claims.get("name") or email.partition("@")[0]).strip()[:120]

    user = db.session.scalar(db.select(User).filter_by(external_id=claims["sub"]))
    if user is None:
        if not email:
            raise SignInRefused("Your sign-in service did not share an email address.")
        user = find_by_email(email)
        if user is None:
            return create_user(email, role, name, external_id=claims["sub"])
        if user.external_id or claims.get("email_verified") is not True:
            raise SignInRefused("This email is already used by another account.")
        user.external_id = claims["sub"]
        user.password_hash = None  # an old password must not stay as a way in

    user.role = role
    if user.profile is None:
        create_profile(user, name or user.email)
    return user


def role_from_claims(claims):
    """Provider if the provider's role or group is listed, otherwise patient.

    The claim can be one name, a list of names (Entra app roles), or a list of
    objects that each have a "name" (Oracle groups).
    """
    values = claims.get(current_app.config["OIDC_ROLE_CLAIM"])
    if not isinstance(values, list):
        values = [values]
    names = [value.get("name") if isinstance(value, dict) else value for value in values]
    wanted = current_app.config["OIDC_PROVIDER_VALUE"].lower()
    return PROVIDER if wanted in [str(name).lower() for name in names] else PATIENT


def sign_out_url(kept_token):
    """The provider's own sign-out page, or None if it cannot be used.

    Oracle brings the person back here only if it gets the ID token. Without one it
    refuses every other detail, so then the bare address is used. That signs the person
    out too, but leaves them on the provider's page.
    """
    try:
        if not kept_token:
            return provider().load_server_metadata().get("end_session_endpoint")
        return provider().create_logout_url(
            post_logout_redirect_uri=url_for("auth.login", _external=True),
            id_token_hint=recall_id_token(kept_token),
        )["url"]
    except (OAuthError, RequestException, RuntimeError):
        return None
