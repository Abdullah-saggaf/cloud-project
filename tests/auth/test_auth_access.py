"""Role checks, session checks and sign-out. These apply in both modes."""
from datetime import datetime, timedelta, timezone

import pytest
from auth_helpers import add_user, post, sign_in

from app.extensions import db
from app.models import User


@pytest.fixture
def patient(app):
    add_user(app, "patient@example.com", "patient")
    client = app.test_client()
    sign_in(client, "patient@example.com")
    return client


@pytest.fixture
def provider(app):
    add_user(app, "provider@example.com", "provider")
    client = app.test_client()
    sign_in(client, "provider@example.com")
    return client


@pytest.mark.parametrize("page", ["any", "patient", "provider", "both"])
def test_signed_out_visitor_is_sent_to_sign_in(client, page):
    response = client.get(f"/sample/{page}")
    assert response.status_code == 302
    assert response.location.startswith("/auth/login")


def test_patient_opens_patient_pages_but_not_provider_pages(patient):
    assert patient.get("/sample/patient").status_code == 200
    assert patient.get("/sample/both").status_code == 200
    response = patient.get("/sample/provider")
    assert response.status_code == 403
    assert "You do not have access to this page" in response.text
    assert "provider page" not in response.text


def test_refused_page_is_logged(patient, caplog):
    patient.get("/sample/provider")
    assert "Access denied: user" in caplog.text
    assert "/sample/provider" in caplog.text


def test_provider_opens_provider_pages_but_not_patient_pages(provider):
    assert provider.get("/sample/provider").status_code == 200
    assert provider.get("/sample/both").status_code == 200
    assert provider.get("/sample/patient").status_code == 403


def test_signed_out_form_post_does_not_come_back_to_a_post_only_page(client):
    response = post(client, "/sample/save")
    assert response.location == "/auth/login"


def test_role_is_checked_against_the_database_on_every_request(app, provider):
    with app.app_context():
        db.session.scalar(db.select(User)).role = "patient"
        db.session.commit()
    assert provider.get("/sample/provider").status_code == 403


def test_deleted_user_is_signed_out(app, patient):
    with app.app_context():
        # Core delete, so the Portal's own relationships do not matter here.
        db.session.execute(db.delete(User))
        db.session.commit()
    assert patient.get("/sample/any").status_code == 302


def test_changed_session_cookie_is_rejected(patient):
    cookie = patient.get_cookie("session")
    patient.set_cookie("session", cookie.value[:-4] + "AAAA")
    assert patient.get("/sample/any").status_code == 302


def test_sign_out_ends_the_session(patient):
    assert post(patient, "/auth/logout").status_code == 302
    assert patient.get("/sample/any").status_code == 302


def test_sign_out_needs_post_and_a_csrf_token(patient):
    assert patient.get("/auth/logout").status_code == 405
    assert patient.post("/auth/logout").status_code == 400
    assert patient.get("/sample/any").status_code == 200


def test_session_cookie_is_protected_and_expires(make_app):
    app = make_app(AUTH_SESSION_MINUTES="45")
    add_user(app, "patient@example.com", "patient")
    client = app.test_client()
    sign_in(client, "patient@example.com")

    cookie = client.get_cookie("session")
    assert cookie.http_only
    assert cookie.same_site == "Lax"
    left = cookie.expires - datetime.now(timezone.utc)
    assert timedelta(minutes=43) < left < timedelta(minutes=46)


def test_signed_in_pages_are_not_cached(client, patient):
    assert patient.get("/sample/any").headers["Cache-Control"] == "no-store"
    assert "no-store" not in client.get("/sample/any").headers.get("Cache-Control", "")


def test_unknown_mode_stops_the_app_from_starting(make_app):
    with pytest.raises(ValueError, match="AUTH_MODE"):
        make_app(AUTH_MODE="lcoal")


def test_sign_in_ends_after_the_longest_time_even_when_busy(app, client):
    add_user(app, "a@example.com", "provider")
    sign_in(client, "a@example.com")
    assert client.get("/sample/provider").status_code == 200
    with client.session_transaction() as session:
        session["signed_in_at"] -= 8 * 60 * 60 + 1
    assert client.get("/sample/provider").status_code == 302
