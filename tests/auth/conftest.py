import sys
from pathlib import Path

import pytest
from flask import Blueprint
from flask_wtf.csrf import generate_csrf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from app import create_app  # noqa: E402
from app.auth import current_user, login_required, roles_required  # noqa: E402
from app.extensions import db  # noqa: E402


def sample_pages():
    """Small pages that use the module the way Portal and AI do."""
    pages = Blueprint("sample", __name__, url_prefix="/sample")

    @pages.get("/csrf")
    def csrf():
        return generate_csrf()

    @pages.get("/any")
    @login_required
    def any_role():
        return f"{current_user.email} {current_user.role}"

    @pages.get("/patient")
    @roles_required("patient")
    def patient():
        return "patient page"

    @pages.get("/provider")
    @roles_required("provider")
    def provider():
        return "provider page"

    @pages.get("/both")
    @roles_required("patient", "provider")
    def both():
        return "shared page"

    @pages.post("/save")
    @login_required
    def save():
        return "saved"

    return pages


@pytest.fixture
def make_app():
    contexts = []

    def make(**config):
        settings = {
            "TESTING": True,
            "SECRET_KEY": "test-only",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SESSION_COOKIE_SECURE": False,
            "AUTH_MODE": "local",
            **config,
        }
        app = create_app(settings)
        app.register_blueprint(sample_pages())
        with app.app_context():
            db.create_all()
        contexts.append(app)
        return app

    yield make
    for app in contexts:
        with app.app_context():
            db.session.remove()
            db.drop_all()


@pytest.fixture
def app(make_app):
    return make_app()


@pytest.fixture
def client(app):
    return app.test_client()
