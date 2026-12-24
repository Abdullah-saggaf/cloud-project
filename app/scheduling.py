"""Working out free times, and saving an appointment into one."""
import secrets
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from flask import current_app
from flask_wtf import FlaskForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from wtforms import RadioField, TextAreaField
from wtforms.validators import Length

from .clock import format_time, now
from .extensions import db
from .models import CANCELLED, Appointment

# Every clinic keeps the same hours: Monday to Friday, 9 am to 5 pm, closed 1 pm to 2 pm.
SLOT_LENGTH = timedelta(minutes=30)
OPENING_HOURS = (9, 10, 11, 12, 14, 15, 16)
BOOKING_DAYS = 60


def clean(value):
    """Trim typed text. Empty text becomes None, which every database stores the same way."""
    return (value or "").strip() or None


class AppointmentForm(FlaskForm):
    starts_at = RadioField("Time", validate_choice=True)
    reason = TextAreaField("Reason for the visit", [Length(max=500)], filters=[clean])


def day_slots(day):
    """All the times on one day, whether taken or not."""
    if day.weekday() >= 5:
        return []
    return [
        datetime.combine(day, time(hour)) + half * SLOT_LENGTH
        for hour in OPENING_HOURS
        for half in (0, 1)
    ]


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


def free_slots(provider, day, moving=None):
    """Free times on a day. When moving an appointment, its own time counts as free."""
    if not now().date() <= day <= last_booking_day():
        return []
    start = datetime.combine(day, time())
    taken = taken_times([provider.id], start, start + timedelta(days=1))[provider.id]
    if moving:
        taken.discard(moving.starts_at)
    return [slot for slot in day_slots(day) if slot > now() and slot not in taken]


def next_free_slots(providers, count=3):
    """The first few free times for each provider within the next two weeks."""
    today = now().date()
    days = [today + timedelta(days=n) for n in range(15)]
    start = datetime.combine(today, time())
    taken = taken_times([p.id for p in providers], start, start + timedelta(days=15))
    upcoming = [slot for day in days for slot in day_slots(day) if slot > now()]
    return {
        p.id: [slot for slot in upcoming if slot not in taken[p.id]][:count] for p in providers
    }


def requested_day(text, provider, default=None):
    """Read the day from the page address, or pick the first day with a free time."""
    try:
        return date.fromisoformat(text)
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


def new_meeting_url():
    """A video room with a name that cannot be guessed."""
    base = current_app.config["MEETING_BASE_URL"].rstrip("/")
    return f"{base}/mediconnect-{secrets.token_urlsafe(16)}"


def save_appointment(appointment):
    """Save, and return False if someone else took the time first."""
    db.session.add(appointment)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False
    return True
