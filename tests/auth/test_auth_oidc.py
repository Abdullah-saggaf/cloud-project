"""Cloud sign-in (AUTH_MODE=oidc) against the stand-in identity provider."""
import html
import re
import secrets
import time
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from auth_helpers import PASSWORD, add_user, post
from fake_idp import FakeIdP
from joserfc.jwk import RSAKey

from app.extensions import db
from app.models import PatientProfile, ProviderProfile, User


@pytest.fixture
def idp():
    provider = FakeIdP()
    provider.claims = {"email": "aina@example.com", "name": "Aina Rahman"}
    yield provider
    provider.stop()


@pytest.fixture
def app(make_app, idp):
    return make_app(**idp.settings())


def path_of(url):
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}"


def cloud_sign_in(client, query=""):
    """Follow the redirects a browser would: app, identity provider, app."""
    to_provider = client.get(f"/auth/oidc/start{query}")
    back_to_app = requests.get(to_provider.location, allow_redirects=False, timeout=5)
    return client.get(path_of(back_to_app.headers["Location"]))


def is_signed_in(client):
    return client.get("/sample/any").status_code == 200


def all_users(app):
    with app.app_context():
        return [(u.email, u.role, u.external_id) for u in db.session.scalars(db.select(User))]


# --- First sign-in and roles ---


def test_first_sign_in_creates_a_patient(app, client):
    assert cloud_sign_in(client).status_code == 302

    assert client.get("/sample/any").text == "aina@example.com patient"
    assert all_users(app) == [("aina@example.com", "patient", "user-1")]
    with app.app_context():
        assert db.session.scalar(db.select(PatientProfile)).full_name == "Aina Rahman"


@pytest.mark.parametrize(
    "roles",
    [
        ["Provider"],
        "provider",
        ["staff", "PROVIDER"],
        [{"name": "Provider", "id": "abc"}],
    ],
    ids=["list", "text", "several", "objects"],
)
def test_provider_role_in_the_token_gives_the_provider_role(app, client, idp, roles):
    idp.claims["roles"] = roles
    cloud_sign_in(client)
    assert client.get("/sample/provider").status_code == 200
    assert client.get("/sample/patient").status_code == 403


@pytest.mark.parametrize("roles", [["not-a-provider"], [], None, 7, [None]])
def test_any_other_role_value_gives_only_patient_access(client, idp, roles):
    idp.claims["roles"] = roles
    cloud_sign_in(client)
    assert client.get("/sample/provider").status_code == 403
    assert client.get("/sample/patient").status_code == 200


def test_role_claim_and_value_can_be_set(make_app, idp):
    app = make_app(
        **idp.settings(), OIDC_ROLE_CLAIM="groups", OIDC_PROVIDER_VALUE="MediConnect-Doctors"
    )
    idp.claims["groups"] = ["MediConnect-Doctors"]
    client = app.test_client()
    cloud_sign_in(client)
    assert client.get("/sample/provider").status_code == 200


def test_details_missing_from_the_id_token_come_from_userinfo(client, idp):
    del idp.claims["email"]
    idp.userinfo = {"email": "Aina@Example.com", "roles": ["provider"]}
    cloud_sign_in(client)
    assert client.get("/sample/any").text == "aina@example.com provider"


def test_role_follows_the_identity_provider_at_each_sign_in(app, client, idp):
    cloud_sign_in(client)
    idp.claims["roles"] = ["provider"]
    cloud_sign_in(app.test_client())

    # The first browser's session changes too, because the role is in the database.
    assert client.get("/sample/provider").status_code == 200
    assert all_users(app) == [("aina@example.com", "provider", "user-1")]
    with app.app_context():
        assert db.session.scalar(db.select(ProviderProfile)).full_name == "Aina Rahman"


def test_second_sign_in_uses_the_same_account_after_an_email_change(app, client, idp):
    cloud_sign_in(client)
    idp.claims["email"] = "new@example.com"
    cloud_sign_in(app.test_client())
    assert len(all_users(app)) == 1


# --- Accounts that already exist with the same email ---


@pytest.mark.parametrize("verified", [False, None, "false"])
def test_unverified_email_cannot_take_over_an_account(app, client, idp, verified):
    add_user(app, "aina@example.com", "patient")
    idp.claims["email_verified"] = verified
    response = cloud_sign_in(client)
    assert response.location == "/auth/login"
    assert not is_signed_in(client)
    assert "already used by another account" in client.get("/auth/login").text


def test_verified_email_links_the_account_and_removes_its_password(app, client, idp):
    user_id = add_user(app, "aina@example.com", "patient")
    idp.claims["email_verified"] = True
    cloud_sign_in(client)
    assert is_signed_in(client)
    with app.app_context():
        user = db.session.get(User, user_id)
        assert user.external_id == "user-1"
        assert user.password_hash is None


def test_account_linked_to_someone_else_is_not_taken_over(app, client, idp):
    add_user(app, "aina@example.com", "patient", external_id="user-2")
    idp.claims["email_verified"] = True
    cloud_sign_in(client)
    assert not is_signed_in(client)


def test_missing_email_gives_a_clear_message(app, client, idp):
    del idp.claims["email"]
    cloud_sign_in(client)
    assert all_users(app) == []
    assert "did not share an email address" in client.get("/auth/login").text


# --- Answers that must be refused ---


@pytest.mark.parametrize(
    "bad_claims",
    [
        {"nonce": "replayed"},
        {"aud": "another-app"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 3600},
    ],
    ids=["nonce", "audience", "issuer", "expired"],
)
def test_bad_id_token_is_refused(app, client, idp, bad_claims):
    idp.claims.update(bad_claims)
    assert cloud_sign_in(client).location == "/auth/login"
    assert not is_signed_in(client)
    assert all_users(app) == []


def test_id_token_signed_by_another_key_is_refused(app, client, idp):
    idp.signing_key = RSAKey.generate_key(2048, {"kid": "test-key"}, private=True)
    cloud_sign_in(client)
    assert not is_signed_in(client)
    assert all_users(app) == []


def test_callback_from_another_browser_is_refused(app, client):
    start = app.test_client().get("/auth/oidc/start")
    back = requests.get(start.location, allow_redirects=False, timeout=5)
    response = client.get(path_of(back.headers["Location"]))
    assert response.location == "/auth/login"
    assert not is_signed_in(client)


def test_cancelled_sign_in_returns_to_the_sign_in_page(client):
    client.get("/auth/oidc/start")
    response = client.get("/auth/oidc/callback?error=access_denied&state=x")
    assert response.location == "/auth/login"
    assert "Sign-in did not finish" in client.get("/auth/login").text


def test_provider_that_is_down_gives_a_message(app, client, idp):
    idp.stop()
    assert client.get("/auth/oidc/start").location == "/auth/login"
    assert "Sign-in did not finish" in client.get("/auth/login").text


# --- Pages, redirects and sign-out ---


def test_sign_in_page_has_a_button_and_no_password_form(client):
    page = client.get("/auth/login?next=/sample/any").text
    assert 'href="/auth/oidc/start?next=/sample/any"' in page
    assert 'type="password"' not in page


def test_passwords_do_not_work_in_cloud_mode(app, client):
    add_user(app, "aina@example.com", "patient")
    response = post(client, "/auth/login", email="aina@example.com", password=PASSWORD)
    assert response.status_code == 404
    assert client.get("/auth/register").location == "/auth/login"
    assert post(client, "/auth/register").location == "/auth/login"


def test_cloud_sign_in_returns_to_the_page_that_was_asked_for(client):
    assert cloud_sign_in(client, "?next=/sample/any").location == "/sample/any"


def test_cloud_sign_in_never_redirects_to_another_site(client):
    response = cloud_sign_in(client, "?next=//evil.example")
    assert "evil" not in response.location


def test_callback_address_is_https_behind_the_cloud_proxy(client):
    response = client.get(
        "/auth/oidc/start",
        headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "clinic.example"},
    )
    query = parse_qs(urlsplit(response.location).query)
    assert query["redirect_uri"] == ["https://clinic.example/auth/oidc/callback"]


def sign_out(client):
    """Press Sign out, and go where the page sends the browser."""
    page = post(client, "/auth/logout")
    target = html.unescape(re.search(r'http-equiv="refresh" content="0; url=([^"]+)"', page.text)[1])
    return page, requests.get(target, timeout=5)


def test_sign_out_also_signs_out_of_the_identity_provider(client, idp):
    cloud_sign_in(client)
    page, answer = sign_out(client)
    assert not is_signed_in(client)
    assert page.headers["Cache-Control"] == "no-store"  # its address holds the ID token
    assert answer.status_code == 200
    [sent] = idp.logout_requests
    assert sent["post_logout_redirect_uri"] == "http://localhost/auth/login"
    assert sent["id_token_hint"] == idp.id_token
    assert "You are signed out." in client.get("/auth/login").text


# About what Oracle puts in a token, which makes it longer than 2,000 characters.
ORACLE_CLAIMS = {
    f"user_{name}": f"https://idcs-0123456789abcdef.identity.example/{name}/{n * 7919:032x}"
    for n, name in enumerate(["home", "tenant", "locale", "zone", "id", "app", "ca", "session", "domain", "display",
                              "region", "guid", "mapping", "client", "resource"])
}


def test_a_token_as_long_as_oracles_is_kept_for_sign_out(client, idp):
    idp.claims.update(ORACLE_CLAIMS)
    cloud_sign_in(client)
    assert len(idp.id_token) > 2000
    page, answer = sign_out(client)
    assert answer.status_code == 200
    assert idp.logout_requests[0]["id_token_hint"] == idp.id_token
    # The web server in front refuses an answer with more than 4 KB of headers.
    assert len(str(page.headers)) < 2000


def test_a_token_too_long_for_the_cookie_still_signs_out(client, idp):
    idp.claims["groups"] = [secrets.token_hex(20) for _ in range(200)]
    signed_in = cloud_sign_in(client)
    assert len(str(signed_in.headers)) < 4000
    assert is_signed_in(client)
    _, answer = sign_out(client)
    assert answer.status_code == 200
    assert idp.logout_requests == [{}]
    assert not is_signed_in(client)


def test_sign_out_works_when_the_identity_provider_is_down(client, idp):
    cloud_sign_in(client)
    idp.stop()
    assert post(client, "/auth/logout").status_code < 400
    assert not is_signed_in(client)


@pytest.mark.parametrize(
    "name", ["OIDC_DISCOVERY_URL", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET"]
)
def test_missing_setting_stops_the_app_from_starting(make_app, idp, name):
    with pytest.raises(ValueError, match=name):
        make_app(**{**idp.settings(), name: ""})


# --- A provider whose issuer is not its address, such as Oracle ---

SHARED_ISSUER = "https://identity.example/"


@pytest.fixture
def shared_issuer(make_app, idp):
    """Return a function that signs in with the given settings and token claims."""
    idp.issuer = SHARED_ISSUER

    def attempt(settings, **claims):
        idp.claims.update(claims)
        client = make_app(**idp.settings(), **settings).test_client()
        response = client.get("/auth/oidc/start")
        if response.location == "/auth/login":
            return False
        back = requests.get(response.location, allow_redirects=False, timeout=5)
        client.get(path_of(back.headers["Location"]))
        return is_signed_in(client)

    return attempt


def test_shared_issuer_needs_its_setting(shared_issuer):
    assert not shared_issuer({})
    assert not shared_issuer({"OIDC_ISSUER": "https://other.example/"})
    assert shared_issuer({"OIDC_ISSUER": SHARED_ISSUER})


def test_shared_issuer_may_drop_the_last_slash_in_the_token(shared_issuer):
    assert shared_issuer({"OIDC_ISSUER": SHARED_ISSUER}, iss=SHARED_ISSUER.rstrip("/"))


@pytest.mark.parametrize("claims", [{"iss": "https://evil.example"}, {"aud": "another-app"}, {"nonce": "x"}])
def test_shared_issuer_keeps_the_other_checks(shared_issuer, claims):
    assert not shared_issuer({"OIDC_ISSUER": SHARED_ISSUER}, **claims)
