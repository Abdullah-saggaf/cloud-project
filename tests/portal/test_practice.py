"""Clinic details, weekly hours and days off."""
from datetime import timedelta

from app.extensions import db
from app.models import Clinic, DayOff
from app.scheduling import free_slots, next_free_slots


def test_clinic_page_shows_details_and_doctors(app, people):
    clinic = people["lim"].provider.clinic
    clinic.address = "12 Jalan Mawar"
    db.session.commit()
    page = app.test_client().get(f"/clinics/{clinic.id}").text
    assert "12 Jalan Mawar" in page and "Dr Lim" in page


def test_clinic_without_verified_doctors_is_hidden(app, people):
    for name in ("lim", "siva"):
        people[name].provider.verified = False
    db.session.commit()
    clinic_id = people["lim"].provider.clinic_id
    assert app.test_client().get(f"/clinics/{clinic_id}").status_code == 404


def test_verified_provider_edits_clinic(client_for, people):
    client_for("lim").post("/provider/clinic", data={"address": "New address", "phone": "09-1"})
    clinic = db.session.query(Clinic).one()
    db.session.refresh(clinic)
    assert (clinic.address, clinic.phone) == ("New address", "09-1")


def test_unverified_provider_cannot_edit_a_shared_clinic(client_for, people):
    people["siva"].provider.verified = False
    db.session.commit()
    response = client_for("siva").post("/provider/clinic", data={"address": "Hijacked"})
    assert response.status_code == 403
    assert db.session.query(Clinic).one().address is None


def test_provider_sets_weekly_hours(client_for, people, free_time):
    slot = free_time("lim")
    day = slot.weekday()
    client_for("lim").post(
        "/provider/hours", data={f"start-{day}-0": "600", f"end-{day}-0": "660"}
    )
    provider = people["lim"].provider
    db.session.refresh(provider)
    slots = next_free_slots([provider], count=10)[provider.id]
    assert {(s.weekday(), s.hour, s.minute) for s in slots} == {(day, 10, 0), (day, 10, 30)}


def test_impossible_hours_are_refused(client_for, people):
    before = len(people["lim"].provider.hours)
    client = client_for("lim")
    for data in (
        {"start-0-0": "660", "end-0-0": "600"},
        {"start-0-0": "600"},
        {"start-0-0": "600", "end-0-0": "720", "start-0-1": "690", "end-0-1": "780"},
        {"start-0-0": "601", "end-0-0": "720"},
        {"start-0-0": "x", "end-0-0": "720"},
    ):
        assert client.post("/provider/hours", data=data).status_code == 400, data
    db.session.refresh(people["lim"].provider)
    assert len(people["lim"].provider.hours) == before


def test_day_off_has_no_free_times(client_for, people, free_time):
    provider, slot = people["lim"].provider, free_time("lim")
    client = client_for("lim")
    client.post("/provider/days-off", data={"day": slot.date().isoformat()})
    db.session.refresh(provider)
    assert free_slots(provider, slot.date(), people["ben"].patient) == []
    other = people["siva"].provider
    assert slot in free_slots(other, slot.date(), people["ben"].patient)

    day_off = db.session.query(DayOff).one()
    client_for("siva").post(f"/provider/days-off/{day_off.id}/delete")
    assert db.session.query(DayOff).count() == 1
    client.post(f"/provider/days-off/{day_off.id}/delete")
    assert db.session.query(DayOff).count() == 0


def test_same_or_past_day_off_is_refused(client_for, people, free_time):
    client, day = client_for("lim"), free_time("lim").date()
    client.post("/provider/days-off", data={"day": day.isoformat()})
    client.post("/provider/days-off", data={"day": day.isoformat()})
    client.post("/provider/days-off", data={"day": (day - timedelta(days=400)).isoformat()})
    assert db.session.query(DayOff).count() == 1


def test_patient_keeps_a_time_the_doctor_no_longer_offers(client_for, people, appointment):
    slot = appointment.starts_at
    client_for("lim").post("/provider/hours", data={})
    client_for("aina").post(
        f"/patient/appointments/{appointment.id}/edit",
        data={"starts_at": slot.isoformat(), "reason": "Changed"},
    )
    db.session.refresh(appointment)
    assert (appointment.starts_at, appointment.reason) == (slot, "Changed")
