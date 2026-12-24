"""Clinic time. All dates are stored as Malaysian local time, which has no daylight saving."""
from datetime import datetime
from zoneinfo import ZoneInfo

CLINIC_ZONE = ZoneInfo("Asia/Kuala_Lumpur")


def now():
    return datetime.now(CLINIC_ZONE).replace(tzinfo=None, microsecond=0)


def format_date(value):
    return f"{value:%A}, {value.day} {value:%B %Y}"


def format_time(value):
    return f"{value.hour % 12 or 12}:{value:%M} {'am' if value.hour < 12 else 'pm'}"
