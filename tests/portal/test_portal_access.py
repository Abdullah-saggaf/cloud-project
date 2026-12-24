"""Nobody can reach another person's records, whatever address they type."""
import pytest

from app.extensions import db
from app.models import CANCELLED, ClinicalNote, Prescription

PATIENT_PAGES = ["/patient/", "/patient/records", "/patient/profile", "/patient/profile/delete"]
PROVIDER_PAGES = ["/provider/", "/provider/patients", "/provider/profile", "/provider/profile/delete",
                  "/provider/hours", "/provider/clinic"]


@pytest.mark.parametrize("path", PATIENT_PAGES + PROVIDER_PAGES)
def test_signed_out_visitors_are_sent_to_sign_in(app, path):
    response = app.test_client().get(path)
    assert response.status_code == 302
    assert "/login" in response.location


@pytest.mark.parametrize("path", PATIENT_PAGES)
def test_providers_cannot_open_patient_pages(client_for, path):
    assert client_for("lim").get(path).status_code == 403
    assert client_for("aina").get(path).status_code == 200


@pytest.mark.parametrize("path", PROVIDER_PAGES)
def test_patients_cannot_open_provider_pages(client_for, path):
    assert client_for("aina").get(path).status_code == 403
    assert client_for("lim").get(path).status_code == 200


def test_every_portal_route_refuses_the_wrong_role(app, client_for, appointment):
    """Walks the real route list, so a new page is covered automatically."""
    checked = 0
    for rule in app.url_map.iter_rules():
        portal = rule.endpoint.split(".")[0]
        if portal not in ("patient", "provider", "practice"):
            continue
        with app.test_request_context():
            path = app.url_for(rule.endpoint, **{name: 1 for name in rule.arguments})
        client = client_for("lim" if portal == "patient" else "aina")
        for method in rule.methods & {"GET", "POST"}:
            assert client.open(path, method=method).status_code == 403, (method, path)
            checked += 1
    assert checked > 32


@pytest.mark.parametrize(
    "method, path",
    [("GET", ""), ("GET", "/edit"), ("POST", "/edit"), ("POST", "/cancel"), ("POST", "/delete")],
)
@pytest.mark.parametrize("name, portal", [("ben", "patient"), ("siva", "provider")])
def test_other_peoples_appointments_are_not_found(
    client_for, appointment, name, portal, method, path
):
    url = f"/{portal}/appointments/{appointment.id}{path}"
    assert client_for(name).open(url, method=method).status_code == 404


def test_other_providers_cannot_touch_notes_or_prescriptions(client_for, appointment):
    appointment.note = ClinicalNote(body="Private")
    appointment.prescriptions = [Prescription(medicine="Aspirin", dosage="100 mg")]
    db.session.commit()
    client = client_for("siva")
    base = f"/provider/appointments/{appointment.id}"
    prescription = f"/provider/prescriptions/{appointment.prescriptions[0].id}"
    for url in [f"{base}/note", f"{base}/note/delete", f"{base}/prescriptions", f"{base}/complete",
                prescription, f"{prescription}/delete"]:
        assert client.post(url, data={"body": "x"}).status_code == 404, url
    assert client.get(prescription).status_code == 404


def test_providers_see_only_their_own_patients(client_for, people, appointment):
    url = f"/provider/patients/{people['aina'].patient.id}"
    assert client_for("siva").get(url).status_code == 404
    assert client_for("siva").get(f"{url}/book").status_code == 404
    assert "Aina" not in client_for("siva").get("/provider/patients").text


def test_cancelled_appointment_gives_no_access_to_history(client_for, people, appointment):
    appointment.status = CANCELLED
    db.session.commit()
    assert client_for("lim").get(f"/provider/patients/{people['aina'].patient.id}").status_code == 404


def test_forms_need_a_csrf_token(app, client_for, appointment):
    app.config["WTF_CSRF_ENABLED"] = True
    client_for("aina").post(f"/patient/appointments/{appointment.id}/cancel")
    db.session.refresh(appointment)
    assert appointment.status == "booked"


def test_forms_last_as_long_as_the_session(app):
    """A long note or a long video call must not fail because the page is an hour old."""
    assert app.config["WTF_CSRF_TIME_LIMIT"] is None
