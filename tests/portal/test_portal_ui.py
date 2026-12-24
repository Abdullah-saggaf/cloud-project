"""The template helpers, and a check that pages obey the security policy."""
import re
from datetime import date, timedelta

import pytest

from app.clock import now
from app.ui import age, day_name, initials, week_of


@pytest.mark.parametrize(
    "name, expected",
    [("Dr Farah Aziz", "FA"), ("Aina", "A"), ("Dr", "?"), ("Nur Siti binti Ali", "NA"), (None, "?")],
)
def test_initials(name, expected):
    assert initials(name) == expected


def test_day_name():
    today = now()
    assert day_name(today) == "Today"
    assert day_name(today.date() + timedelta(days=1)) == "Tomorrow"
    assert day_name(date(2020, 1, 6)) == "Mon 6 Jan"


def test_age_counts_only_birthdays_that_have_passed():
    today = now().date()
    assert age(date(today.year - 30, 1, 1)) == 30
    assert age(date(today.year - 30, 12, 31)) == (30 if (today.month, today.day) == (12, 31) else 29)


def test_week_opens_only_days_that_can_be_booked():
    today = now().date()
    last = today + timedelta(days=60)
    week = week_of(today, last)
    assert len(week["days"]) == 7 and week["days"][0]["date"].weekday() == 0
    assert all(d["open"] == (d["date"] >= today) for d in week["days"])
    assert week["previous"] is None
    # Going back never lands on a day that has passed.
    assert week_of(today + timedelta(days=7), last)["previous"] == today
    assert week_of(last, last)["next"] is None


def test_week_closes_days_the_doctor_does_not_work(people):
    monday = now().date() + timedelta(days=14 - now().weekday())
    days = week_of(monday, monday + timedelta(days=30), people["lim"].provider)["days"]
    assert [d["open"] for d in days] == [True] * 5 + [False] * 2


def test_pages_have_no_inline_styles_or_scripts(app, client_for, appointment):
    pages = {
        None: ["/", "/auth/login", "/auth/register", "/clinics/1"],
        "aina": ["/patient/", "/patient/records", "/patient/assistant", f"/consultation/{appointment.id}", f"/patient/appointments/{appointment.id}/edit"],
        "lim": ["/provider/", "/provider/patients", "/provider/hours", "/provider/clinic", "/provider/profile", f"/provider/appointments/{appointment.id}"],
    }
    for name, paths in pages.items():
        client = client_for(name) if name else app.test_client()
        for path in paths:
            html = client.get(path).text
            assert not re.search(r"<style|\sstyle=|\son\w+=|<script(?![^>]*\ssrc=)", html), path
