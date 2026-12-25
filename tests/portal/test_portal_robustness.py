"""Odd addresses, clashes and failures end in a clear page, never a crash."""
import io
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app import create_app, storage
from app.extensions import db
from app.models import Appointment, PatientProfile, StoredFile, User

HUGE = "9" * 25


@pytest.mark.parametrize("path", [
    f"/doctors/{HUGE}", f"/clinics/{HUGE}", f"/patient/appointments/{HUGE}", f"/files/{HUGE}",
])
def test_impossible_record_numbers_are_not_found(client_for, path):
    assert client_for("aina").get(path).status_code == 404


@pytest.mark.parametrize("day", ["9999-12-31", "0001-01-01", "2020-02-30", "x"])
def test_day_picker_stays_inside_the_booking_window(client_for, people, appointment, day):
    client, lim = client_for("aina"), people["lim"].provider
    assert client.get(f"/patient/book/{lim.id}?day={day}").status_code == 200
    assert client.get(f"/patient/appointments/{appointment.id}/edit?day={day}").status_code == 200


def test_huge_numbers_in_other_places(client_for, appointment):
    url = f"/consultation/{appointment.id}/signals?after={HUGE}"
    assert client_for("aina").get(url).get_json() == []
    hours = {"start-0-0": "9" * 5000, "end-0-0": "600"}
    assert client_for("lim").post("/provider/hours", data=hours).status_code == 400


def test_opening_a_button_address_shows_a_normal_page(client_for, appointment):
    response = client_for("aina").get(f"/patient/appointments/{appointment.id}/cancel")
    assert response.status_code == 405
    assert "Page not found" in response.text


def test_two_changes_at_once_give_a_clear_page(app, client_for, monkeypatch, appointment):
    client = client_for("lim")

    def clash():
        raise IntegrityError("insert", {}, Exception("duplicate"))

    monkeypatch.setattr(db.session, "commit", clash)
    response = client.post(f"/provider/appointments/{appointment.id}/note", data={"body": "Fine"})
    assert response.status_code == 409
    assert "changed at the same moment" in response.text


def test_patient_cannot_be_in_two_calls_at_once(client_for, people, appointment):
    client, siva = client_for("aina"), people["siva"].provider
    when = appointment.starts_at
    url = f"/patient/book/{siva.id}?day={when.date()}"
    assert when.isoformat() not in client.get(url).text
    client.post(url, data={"starts_at": when.isoformat()})
    assert db.session.query(Appointment).count() == 1
    # Someone else can still have that time, and Aina can keep her own.
    client_for("ben").post(url, data={"starts_at": when.isoformat()})
    assert db.session.query(Appointment).count() == 2
    assert when.isoformat() in client.get(f"/patient/appointments/{appointment.id}/edit").text


def test_doctor_cannot_book_a_follow_up_over_another_visit(client_for, people, appointment, free_time):
    aina, siva = people["aina"].patient, people["siva"].provider
    later = free_time("siva", 3)
    db.session.add(Appointment(patient=aina, provider=siva, starts_at=later))
    db.session.commit()
    page = client_for("lim").get(f"/provider/patients/{aina.id}/book?day={later.date()}").text
    assert later.isoformat() not in page


def test_search_reads_what_the_doctor_and_clinic_wrote(client_for, app, people):
    people["lim"].provider.bio = "Treats eczema and other skin conditions."
    db.session.commit()
    page = app.test_client().get("/?q=skin").text
    assert "Dr Lim" in page and "Dr Siva" not in page
    people["siva"].provider.clinic.about = "Open since 1999"
    db.session.commit()
    assert "Dr Siva" in app.test_client().get("/?q=since+1999").text


def test_doctors_see_free_times_but_no_booking_links(client_for, app, people):
    lim = people["lim"].provider
    for path in ("/", f"/doctors/{lim.id}", f"/clinics/{lim.clinic_id}"):
        assert "/patient/book/" not in client_for("siva").get(path).text
        assert "/patient/book/" in app.test_client().get(path).text


def test_a_storage_failure_keeps_the_person_on_the_page(app, client_for, people, monkeypatch):
    def broken(self, key, content, content_type):
        raise OSError("the bucket is unreachable")

    monkeypatch.setattr(storage.LocalStorage, "save", broken)
    patient = people["aina"].patient
    response = client_for("aina").post(
        f"/files/patients/{patient.id}",
        data={"file": (io.BytesIO(b"%PDF-1.7"), "a.pdf")},
        follow_redirects=True,
    )
    assert "could not be saved" in response.text
    assert db.session.query(StoredFile).count() == 0


def test_production_asks_browsers_to_stay_on_https(monkeypatch, app):
    assert "Strict-Transport-Security" not in app.test_client().get("/").headers
    for name, value in {
        "APP_ENV": "production", "SECRET_KEY": "x", "DATABASE_URL": "sqlite://", "STORAGE_BACKEND": "azure_blob",
        "AZURE_STORAGE_ACCOUNT_URL": "https://x.example", "AZURE_STORAGE_CONTAINER": "files",
    }.items():
        monkeypatch.setenv(name, value)
    assert "max-age" in create_app().test_client().get("/healthz").headers["Strict-Transport-Security"]


# --- Doctors who leave -----------------------------------------------------


def test_remove_provider_takes_effect_at_once(app, client_for, people, appointment):
    client, lim = client_for("lim"), people["lim"].provider
    assert client.get("/provider/").status_code == 200
    run = app.test_cli_runner().invoke
    assert run(args=["remove-provider", "lim@example.com"]).exit_code == 0
    assert client.get("/provider/").status_code == 403
    assert client.get(f"/provider/patients/{people['aina'].patient.id}").status_code == 403
    assert client.get("/patient/").status_code == 200  # an ordinary account from now on
    assert app.test_client().get(f"/doctors/{lim.id}").status_code == 404
    assert db.session.query(Appointment).count() == 1  # the patient keeps the record
    assert run(args=["remove-provider", "aina@example.com"]).exit_code != 0


def test_a_former_doctor_is_not_listed(app, people):
    people["lim"].role = "patient"  # what a cloud sign-in does after the group is removed
    db.session.commit()
    assert "Dr Lim" not in app.test_client().get("/").text


def test_a_former_doctor_cannot_delete_patients_records(client_for, people, appointment):
    lim = people["lim"]
    lim.role = "patient"
    lim.patient = PatientProfile(full_name="Dr Lim")
    db.session.commit()
    client_for("lim").post("/patient/profile/delete")
    assert db.session.query(Appointment).count() == 1
    assert db.session.get(User, lim.id)


def test_day_after_the_window_shows_its_last_day(client_for, people):
    from app.scheduling import last_booking_day

    late = last_booking_day() + timedelta(days=30)
    page = client_for("aina").get(f"/patient/book/{people['lim'].provider.id}?day={late}").text
    assert f'value="{last_booking_day()}"' in page
