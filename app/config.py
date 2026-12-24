"""Settings. Every value comes from an environment variable (see .env.example)."""
import os

from dotenv import load_dotenv

# Variables with these prefixes belong to the login and AI modules.
# They are copied into app.config under the same name.
MODULE_PREFIXES = ("AUTH_", "OIDC_", "AI_", "OCI_", "AZURE_OPENAI_")


def load_settings():
    load_dotenv()
    env = os.environ
    production = env.get("APP_ENV") == "production"
    settings = {name: value for name, value in env.items() if value and name.startswith(MODULE_PREFIXES)}

    settings.update(
        SECRET_KEY=env.get("SECRET_KEY") or (None if production else "dev-only-key"),
        SQLALCHEMY_DATABASE_URI=env.get("DATABASE_URL")
        or (None if production else "sqlite:///mediconnect.db"),
        SQLALCHEMY_ENGINE_OPTIONS=engine_options(env.get("DATABASE_DSN")),
        MEETING_BASE_URL=env.get("MEETING_BASE_URL") or "https://meet.jit.si",
        # The session cookie: not readable by JavaScript, HTTPS only in production.
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=production,
        MAX_CONTENT_LENGTH=1024 * 1024,
    )
    return settings


def engine_options(dsn):
    """Check connections before use, because cloud databases close idle ones."""
    options = {"pool_pre_ping": True, "pool_recycle": 1800}
    if dsn:
        # Oracle Autonomous Database gives a long TLS connection string that
        # does not fit in a URL, so it is passed to the driver separately.
        options["connect_args"] = {"dsn": dsn}
    return options
