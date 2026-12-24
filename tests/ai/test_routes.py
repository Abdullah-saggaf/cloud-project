import re

import pytest


def flashes(client):
    with client.session_transaction() as session:
        return session.get("_flashes", [])


def test_provider_on_the_appointment_saves_a_draft_and_returns_to_it(clinic):
    client = clinic.client_for("dr.a")
    response = client.post(clinic.url)
    assert response.status_code == 302
    assert response.location == clinic.page
    assert "Fever and sore throat" in clinic.saved_summary()
    [(category, message)] = flashes(client)
    assert category != "error"
    assert "mock" in message


@pytest.mark.parametrize("name, status", [("dr.b", 404), ("patient", 403)])
def test_other_users_are_refused(clinic, name, status):
    assert clinic.client_for(name).post(clinic.url).status_code == status
    assert clinic.saved_summary() is None


def test_signed_out_visitor_is_refused(clinic):
    assert clinic.client_for().post(clinic.url).status_code in (302, 401)
    assert clinic.saved_summary() is None


def test_unknown_note_is_not_found(clinic):
    assert clinic.client_for("dr.a").post("/ai/notes/999/summary").status_code == 404


def test_a_link_cannot_trigger_a_summary(clinic):
    assert clinic.client_for("dr.a").get(clinic.url).status_code == 405


def test_post_without_csrf_token_is_refused(clinic):
    clinic.app.config["WTF_CSRF_ENABLED"] = True
    assert clinic.client_for("dr.a").post(clinic.url).status_code == 400
    assert clinic.saved_summary() is None


def test_empty_note_flashes_an_error(clinic):
    clinic.set_body(" ")
    client = clinic.client_for("dr.a")
    assert client.post(clinic.url).status_code == 302
    [(category, message)] = flashes(client)
    assert category == "error"
    assert "empty" in message


def test_failure_keeps_the_previous_draft(clinic):
    clinic.client_for("dr.a").post(clinic.url)
    before = clinic.saved_summary()

    class Broken:
        model = "broken"

        def complete(self, instructions, note):
            raise RuntimeError("down")

    clinic.app.extensions["ai_backend"] = Broken()
    client = clinic.client_for("dr.a")
    assert client.post(clinic.url).status_code == 302
    assert flashes(client)[0][0] == "error"
    assert before and clinic.saved_summary() == before


def test_appointment_page_offers_the_button_before_there_is_a_draft(clinic):
    html = clinic.client_for("dr.a").get(clinic.page).text
    assert f'action="{clinic.url}"' in html
    assert "Summarize with AI" in html
    assert "AI draft" not in html


def test_appointment_page_labels_the_draft_and_escapes_it(clinic):
    clinic.set_body("<script>alert(1)</script>")
    client = clinic.client_for("dr.a")
    client.post(clinic.url)
    html = client.get(clinic.page).text
    assert "<strong>AI draft.</strong>" in html
    assert "Demo text" in html
    assert "<script>" not in html


def test_the_button_works_with_csrf_protection_on(clinic):
    clinic.app.config["WTF_CSRF_ENABLED"] = True
    client = clinic.client_for("dr.a")
    html = client.get(clinic.page).text
    form = html[html.index(f'action="{clinic.url}"'):]
    token = re.search(r'name="csrf_token" value="([^"]+)"', form).group(1)
    assert client.post(clinic.url, data={"csrf_token": token}).status_code == 302
    assert clinic.saved_summary()


@pytest.mark.parametrize("page", ["/patient/records", "/patient/appointments/{id}"])
def test_patient_reads_the_note_but_never_the_draft(clinic, page):
    clinic.client_for("dr.a").post(clinic.url)
    page = page.format(id=clinic.page.rsplit("/", 1)[1])
    html = clinic.client_for("patient").get(page).text
    assert "Fever and sore throat" in html
    assert "Demo text" not in html
    assert "AI draft" not in html
