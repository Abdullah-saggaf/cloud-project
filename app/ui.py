"""Small helpers that only the templates use. They format data for display."""
from datetime import timedelta
from itertools import groupby

from .clock import now
from .scheduling import day_slots

TITLES = {"dr", "mr", "mrs", "ms", "prof"}


def initials(name):
    """Dr Farah Aziz becomes FA."""
    words = [w for w in (name or "").split() if w.strip(".").lower() not in TITLES]
    letters = [words[0][0], words[-1][0]] if len(words) > 1 else [w[0] for w in words]
    return "".join(letters).upper() or "?"


def tone(record):
    """One of four avatar colours, always the same one for the same person."""
    return record.id % 4 if record else 0


def day_name(value):
    """Today, Tomorrow, or a short date such as Mon 28 Dec."""
    day = value.date() if hasattr(value, "date") else value
    names = {0: "Today", 1: "Tomorrow", -1: "Yesterday"}
    return names.get((day - now().date()).days) or f"{day:%a} {day.day} {day:%b}"


def by_day(appointments):
    """Group a list that is already in time order: [(date, appointments), ...]"""
    return [(day, list(rows)) for day, rows in groupby(appointments, lambda a: a.starts_at.date())]


def age(born):
    today = now().date()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def week_of(day, last_day, provider=None):
    """The Monday to Sunday around a day, for the day picker, with links to the weeks beside it.

    With a provider, days they do not work are closed.
    """
    today = now().date()
    monday = day - timedelta(days=day.weekday())
    days = [monday + timedelta(days=n) for n in range(7)]

    def is_open(d):
        works = provider is None or d == day or day_slots(provider, d)
        return today <= d <= last_day and bool(works)

    return {
        "days": [{"date": d, "open": is_open(d)} for d in days],
        "previous": max(monday - timedelta(days=7), today) if monday > today else None,
        "next": monday + timedelta(days=7) if monday + timedelta(days=7) <= last_day else None,
    }


def soonest(clinics, free, count=3):
    """The doctors with the earliest free times: [(time, doctor), ...]"""
    first = [(free[d.id][0], d) for _, doctors in clinics for d in doctors if free.get(d.id)]
    return sorted(first, key=lambda pair: pair[0])[:count]


def init_ui(app):
    app.jinja_env.filters.update(
        initials=initials, tone=tone, day_name=day_name, by_day=by_day, age=age
    )
    app.jinja_env.globals.update(week_of=week_of, soonest=soonest, clinic_now=now)
