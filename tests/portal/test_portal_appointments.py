"""Create, read, update and delete for appointments, from both sides."""
import pytest

from app.extensions import db
from app.models import BOOKED, CANCELLED, COMPLETED, Appointment, ClinicalNote
from app.scheduling import free_slots, save_appointment


def book_url(user, slot):
    return f"/patient/book/{user.provider.id}?day={slot:%Y-%m-%d}"


def test_patient_books(client_for, people, free_time):
    slot = free_time("lim")
    response = client_for("aina").post(
        book_url(people["lim"], slot),
        data={"starts_at": slot.isoformat(), "reason": "Headache"},
        follow_redirects=True,
    )
    saved = db.session.query(Appointment).one()
    assert "Headache" in response.text
    assert (saved.starts_at, saved.status, saved.reason) == (slot, BOOKED, "Headache")
    assert saved.patient.full_name == "Aina Rahman"
    assert saved.meeting_url.startswith("https://")


def test_taken_time_cannot_be_booked(client_for, people, appointment):
    client_for("ben").post(
        book_url(people["lim"], appointment.starts_at),
        data={"starts_at": appointment.starts_at.isoformat()},
    )
    assert db.session.query(Appointment).count() == 1


def test_database_refuses_a_double_booking(people, appointment):
    """Covers two people pressing Book at the same moment."""
    clash = Appointment(
        patient=people["ben"].patient,
        provider=people["lim"].provider,
        starts_at=appointment.starts_at,
    )
    assert save_appointment(clash) is False
    assert db.session.query(Appointment).count() == 1


def test_time_outside_clinic_hours_is_refused(client_for, people, free_time):
    slot = free_time("lim").replace(hour=3)
    client_for("aina").post(book_url(people["lim"], slot), data={"starts_at": slot.isoformat()})
    assert db.session.query(Appointment).count() == 0


def test_unverified_doctor_cannot_be_booked(client_for, people, free_time):
    slot = free_time("lim")
    people["lim"].provider.verified = False
    db.session.commit()
    response = client_for("aina").post(
        book_url(people["lim"], slot), data={"starts_at": slot.isoformat()}
    )
    assert response.status_code == 404


def test_patient_reads_appointment(client_for, appointment):
    client = client_for("aina")
    assert "Dr Lim" in client.get("/patient/").text
    page = client.get(f"/patient/appointments/{appointment.id}").text
    assert "Chest pain" in page and "https://meet.example/room" in page


def test_patient_reschedules(client_for, appointment, free_time):
    old, new = appointment.starts_at, free_time("lim", 2)
    client_for("aina").post(
        f"/patient/appointments/{appointment.id}/edit?day={new:%Y-%m-%d}",
        data={"starts_at": new.isoformat(), "reason": "Chest pain, worse"},
    )
    db.session.refresh(appointment)
    assert (appointment.starts_at, appointment.reason) == (new, "Chest pain, worse")
    assert old in free_slots(appointment.provider, old.date())


def test_patient_can_change_only_the_reason(client_for, appointment):
    slot = appointment.starts_at
    client_for("aina").post(
        f"/patient/appointments/{appointment.id}/edit",
        data={"starts_at": slot.isoformat(), "reason": "New reason"},
    )
    db.session.refresh(appointment)
    assert (appointment.starts_at, appointment.reason) == (slot, "New reason")


def test_cancelling_frees_the_time(client_for, appointment):
    client_for("aina").post(f"/patient/appointments/{appointment.id}/cancel")
    db.session.refresh(appointment)
    assert appointment.status == CANCELLED
    assert appointment.starts_at in free_slots(appointment.provider, appointment.starts_at.date())


@pytest.mark.parametrize("name, portal", [("aina", "patient"), ("lim", "provider")])
def test_only_cancelled_appointments_can_be_deleted(client_for, appointment, name, portal):
    client = client_for(name)
    url = f"/{portal}/appointments/{appointment.id}"
    client.post(f"{url}/delete")
    assert db.session.query(Appointment).count() == 1
    client.post(f"{url}/cancel")
    client.post(f"{url}/delete")
    assert db.session.query(Appointment).count() == 0


def test_provider_reads_schedule(client_for, appointment):
    client = client_for("lim")
    assert "Aina Rahman" in client.get("/provider/").text
    assert "Chest pain" in client.get(f"/provider/appointments/{appointment.id}").text


def test_provider_books_follow_up(client_for, people, appointment, free_time):
    slot = free_time("lim", 1)
    client_for("lim").post(
        f"/provider/patients/{people['aina'].patient.id}/book?day={slot:%Y-%m-%d}",
        data={"starts_at": slot.isoformat(), "reason": "Review"},
    )
    follow_up = db.session.query(Appointment).filter_by(reason="Review").one()
    assert follow_up.starts_at == slot


@pytest.mark.parametrize("link, saved", [("https://new.example/x", True), ("javascript:alert(1)", False)])
def test_provider_edits_video_link(client_for, appointment, link, saved):
    client_for("lim").post(
        f"/provider/appointments/{appointment.id}/edit",
        data={"starts_at": appointment.starts_at.isoformat(), "meeting_url": link},
    )
    db.session.refresh(appointment)
    assert (appointment.meeting_url == link) is saved


def test_provider_completes(client_for, appointment):
    client_for("lim").post(f"/provider/appointments/{appointment.id}/complete")
    db.session.refresh(appointment)
    assert appointment.status == COMPLETED


@pytest.mark.parametrize("name, portal", [("aina", "patient"), ("lim", "provider")])
def test_appointment_with_a_note_cannot_be_cancelled(client_for, appointment, name, portal):
    appointment.note = ClinicalNote(body="Seen")
    db.session.commit()
    client_for(name).post(f"/{portal}/appointments/{appointment.id}/cancel")
    db.session.refresh(appointment)
    assert appointment.status == BOOKED
