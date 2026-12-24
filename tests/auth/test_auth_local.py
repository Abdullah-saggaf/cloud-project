"""Email and password sign-in (AUTH_MODE=local)."""
import pytest
from flask import url_for
from auth_helpers import PASSWORD, add_user, post, sign_in

from app.extensions import db
from app.models import PatientProfile, ProviderProfile, User


def register(client, **changes):
    form = {
        "full_name": "Aina Rahman",
        "email": "aina@example.com",
        "password": PASSWORD,
        "confirm_password": PASSWORD,
        "role": "patient",
    }
    return post(client, "/auth/register", **{**form, **changes})


def find_user(email):
    return db.session.scalar(db.select(User).filter_by(email=email))


def url_for_app(app, endpoint, **values):
    with app.test_request_context():
        return url_for(endpoint, **values)


# --- Registration ---


@pytest.mark.parametrize(
    "role, profile", [("patient", PatientProfile), ("provider", ProviderProfile)]
)
def test_register_creates_user_with_matching_profile_and_signs_in(
    app, client, role, profile
):
    response = register(client, role=role)

    assert response.status_code == 302
    assert client.get("/sample/any").text == f"aina@example.com {role}"
    with app.app_context():
        user = find_user("aina@example.com")
        saved = db.session.scalar(db.select(profile).filter_by(user_id=user.id))
        assert saved.full_name == "Aina Rahman"


def test_new_provider_starts_unverified(app, client):
    register(client, role="provider")
    with app.app_context():
        assert db.session.scalar(db.select(ProviderProfile)).verified is False


def test_password_is_stored_only_as_a_hash(app, client):
    register(client)
    with app.app_context():
        assert PASSWORD not in find_user("aina@example.com").password_hash


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"full_name": "  "}, "Enter your full name."),
        ({"email": "not-an-email"}, "Enter a valid email address."),
        ({"password": "short", "confirm_password": "short"}, "at least 10 characters"),
        ({"confirm_password": "something else"}, "The passwords do not match."),
        ({"role": "admin"}, "Choose patient or healthcare provider."),
    ],
)
def test_register_rejects_bad_input(app, client, changes, message):
    response = register(client, **changes)

    assert response.status_code == 400
    assert message in response.text
    assert PASSWORD not in response.text
    with app.app_context():
        assert find_user("aina@example.com") is None


def test_register_rejects_an_email_already_used_in_another_case(app, client):
    add_user(app, "aina@example.com", "patient")
    response = register(client, email="AINA@example.com")
    assert response.status_code == 400
    assert "already has an account" in response.text


def test_register_link_can_preselect_provider(client):
    page = client.get("/auth/register?role=provider").text
    assert 'value="provider" checked' in page


def test_typed_name_is_escaped_when_the_form_is_shown_again(client):
    response = register(client, full_name="<script>x</script>", email="bad")
    assert "<script>x" not in response.text
    assert "&lt;script&gt;x" in response.text


# --- Signing in ---


def test_sign_in_with_the_right_password(app, client):
    add_user(app, "aina@example.com", "patient")
    response = sign_in(client, " Aina@Example.com ")
    assert response.status_code == 302
    assert client.get("/sample/any").text == "aina@example.com patient"


def test_wrong_password_and_unknown_email_get_the_same_answer(app, client):
    add_user(app, "aina@example.com", "patient")
    wrong = sign_in(client, "aina@example.com", "wrong password")
    unknown = sign_in(client, "nobody@example.com", "wrong password")

    for response in (wrong, unknown):
        assert response.status_code == 401
        assert "Email or password is incorrect." in response.text
    assert client.get("/sample/any").status_code == 302


def test_account_without_a_password_cannot_sign_in_locally(app, client):
    add_user(app, "sso@example.com", "patient", password_hash=None)
    assert sign_in(client, "sso@example.com", "").status_code == 401


def test_sign_in_form_needs_a_csrf_token(app, client):
    add_user(app, "aina@example.com", "patient")
    response = client.post(
        "/auth/login", data={"email": "aina@example.com", "password": PASSWORD}
    )
    assert response.status_code == 400


@pytest.mark.parametrize("path", ["/auth/login", "/auth/register"])
def test_signed_in_user_skips_the_sign_in_pages(app, client, path):
    add_user(app, "aina@example.com", "patient")
    sign_in(client, "aina@example.com")
    assert client.get(path).status_code == 302


def test_old_session_contents_are_dropped_at_sign_in(app, client):
    add_user(app, "aina@example.com", "patient")
    with client.session_transaction() as session:
        session["planted"] = "by someone else"
    sign_in(client, "aina@example.com")
    with client.session_transaction() as session:
        assert "planted" not in session


# --- Where people go after signing in ---


def test_sign_in_returns_to_the_page_that_was_asked_for(app, client):
    add_user(app, "aina@example.com", "patient")
    response = client.get("/sample/any?day=2")
    assert response.location.startswith("/auth/login?next=")

    response = post(
        client, response.location, email="aina@example.com", password=PASSWORD
    )
    assert response.location == "/sample/any?day=2"


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example",
        "//evil.example",
        "/\\evil.example",
        "/\t/evil.example",
        "javascript:alert(1)",
    ],
)
def test_sign_in_never_redirects_to_another_site(app, client, target):
    add_user(app, "aina@example.com", "patient")
    response = post(
        client,
        url_for_app(app, "auth.login", next=target),
        email="aina@example.com",
        password=PASSWORD,
    )
    assert response.status_code == 302
    assert "evil" not in response.location
    assert "alert" not in response.location


@pytest.mark.parametrize("role", ["patient", "provider"])
def test_each_role_lands_on_its_own_dashboard(app, client, role):
    add_user(app, "someone@example.com", role)
    expected = url_for_app(app, f"{role}.dashboard")
    assert sign_in(client, "someone@example.com").location == expected
