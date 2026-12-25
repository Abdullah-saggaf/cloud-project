"""Working out free times, and saving an appointment into one."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from itertools import islice

from flask_wtf import FlaskForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from wtforms import RadioField, TextAreaField
from wtforms.validators import Length

from .clock import format_time, now
from .extensions import db
from .models import CANCELLED, Appointment

SLOT_LENGTH = timedelta(minutes=30)
BOOKING_DAYS = 60


def clean(value):
    """Trim typed text. Empty text becomes None, which every database stores the same way."""
    return (value or "").strip() or None


class AppointmentForm(FlaskForm):
    starts_at = RadioField("Time", validate_choice=True)
    reason = TextAreaField("Reason for the visit", [Length(max=500)], filters=[clean])


def day_slots(provider, day):
    """All the times the doctor works on one day, whether taken or not."""
    if any(day_off.day == day for day_off in provider.days_off):
        return []
    midnight = datetime.combine(day, time())
    slots = []
    for hours in provider.hours:
        if hours.weekday == day.weekday():
            slot = midnight + timedelta(minutes=hours.starts)
            while slot + SLOT_LENGTH <= midnight + timedelta(minutes=hours.ends):
                slots.append(slot)
                slot += SLOT_LENGTH
    return slots


def last_booking_day():
    return now().date() + timedelta(days=BOOKING_DAYS)


def taken_times(provider_ids, start, end):
    """Map each provider's id to the set of times already booked."""
    rows = db.session.execute(
        select(Appointment.provider_id, Appointment.starts_at).where(
            Appointment.provider_id.in_(provider_ids),
            Appointment.starts_at >= start,
            Appointment.starts_at < end,
            Appointment.status != CANCELLED,
        )
    )
    taken = defaultdict(set)
    for provider_id, starts_at in rows:
        taken[provider_id].add(starts_at)
    return taken


def free_slots(provider, day, patient, moving=None):
    """Times on a day when both the doctor and the patient are free. When moving an
    appointment, its own time counts as free, even if the doctor no longer works then."""
    if not now().date() <= day <= last_booking_day():
        return []
    start = datetime.combine(day, time())
    taken = taken_times([provider.id], start, start + timedelta(days=1))[provider.id]
    busy = {a.starts_at for a in patient.appointments if a.status != CANCELLED}
    slots = set(day_slots(provider, day)) - taken - busy
    if moving and moving.starts_at.date() == day:
        slots.add(moving.starts_at)
    return sorted(slot for slot in slots if slot > now())


def next_free_slots(providers, count=3):
    """The first few free times for each provider within the next two weeks."""
    today = now().date()
    days = [today + timedelta(days=n) for n in range(15)]
    start = datetime.combine(today, time())
    taken = taken_times([p.id for p in providers], start, start + timedelta(days=15))
    free = {}
    for provider in providers:
        slots = (slot for day in days for slot in day_slots(provider, day))
        open_slots = (slot for slot in slots if slot > now() and slot not in taken[provider.id])
        free[provider.id] = list(islice(open_slots, count))
    return free


def requested_day(text, provider, default=None):
    """Read the day from the page address, or pick the first day with a free time."""
    try:
        return min(max(date.fromisoformat(text), now().date()), last_booking_day())
    except (TypeError, ValueError):
        pass
    if default:
        return default
    first = next_free_slots([provider], count=1)[provider.id]
    return first[0].date() if first else now().date()


def slot_choices(slots):
    return [(slot.isoformat(), format_time(slot)) for slot in slots]


def chosen_slot(form, slots):
    """The form only accepts a listed time, so this always finds one."""
    return next(slot for slot in slots if slot.isoformat() == form.starts_at.data)


def save_appointment(appointment):
    """Save, and return False if someone else took the time first."""
    db.session.add(appointment)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False
    return True
