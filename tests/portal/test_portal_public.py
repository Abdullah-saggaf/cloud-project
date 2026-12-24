from app.extensions import db


def test_home_lists_verified_doctors(client_for, app):
    page = app.test_client().get("/").text
    assert "Dr Lim" in page
    assert "Klinik Melur" in page


def test_home_hides_unverified_doctors(app, people):
    people["siva"].provider.verified = False
    db.session.commit()
    client = app.test_client()
    assert "Dr Siva" not in client.get("/").text
    assert client.get(f"/doctors/{people['siva'].provider.id}").status_code == 404


def test_search_filters_by_name_clinic_and_specialty(app, people):
    people["siva"].provider.specialty = "Dermatology"
    db.session.commit()
    client = app.test_client()
    page = client.get("/?q=dermat").text
    assert "Dr Siva" in page and "Dr Lim" not in page
    page = client.get("/?specialty=Cardiology").text
    assert "Dr Lim" in page and "Dr Siva" not in page


def test_search_treats_percent_as_text(app, people):
    assert "Dr Lim" not in app.test_client().get("/?q=%25").text


def test_doctor_page_shows_free_times(app, people, free_time):
    page = app.test_client().get(f"/doctors/{people['lim'].provider.id}").text
    assert free_time("lim").strftime("%Y-%m-%d") in page


def test_search_text_is_escaped(app, people):
    assert "<script>x" not in app.test_client().get("/?q=<script>x").text


def test_health_check(app):
    assert app.test_client().get("/healthz").json == {"status": "ok"}


def test_security_headers(app, people):
    assert "default-src 'self'" in app.test_client().get("/").headers["Content-Security-Policy"]


def test_register_links_are_hidden_with_cloud_sign_in(app, people):
    """With cloud sign-in, the identity provider creates the account."""
    assert "/auth/register" in app.test_client().get("/").text
    app.config["AUTH_MODE"] = "oidc"
    assert "/auth/register" not in app.test_client().get("/").text
