"""How a provider runs their practice: weekly hours, days off and the clinic's page."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_wtf import FlaskForm
from sqlalchemy import select
from wtforms import DateField, StringField, TextAreaField
from wtforms.validators import DataRequired, Length

from ..auth import current_user, roles_required
from ..clock import format_date, now
from ..extensions import db
from ..models import BOOKED, Appointment, DayOff, OpeningHours
from ..scheduling import clean

bp = Blueprint("practice", __name__, url_prefix="/provider")

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
RANGES_PER_DAY = 2  # such as morning and afternoon
CHOICES = range(6 * 60, 23 * 60 + 1, 30)  # half hours from 6 am to 11 pm


@bp.before_request
@roles_required("provider")
def providers_only():
    """Runs before every page in this file."""


class ClinicForm(FlaskForm):
    address = StringField("Address", [Length(max=250)], filters=[clean])
    phone = StringField("Phone number", [Length(max=30)], filters=[clean])
    about = TextAreaField("About the clinic", [Length(max=1000)], filters=[clean])


class DayOffForm(FlaskForm):
    day = DateField("Day off", [DataRequired("Pick a day.")])


@bp.route("/hours", methods=["GET", "POST"])
def hours():
    provider = current_user.provider
    week = [["", ""] for _ in range(7 * RANGES_PER_DAY)]
    if request.method == "GET":
        for day in range(7):
            saved = [h for h in provider.hours if h.weekday == day][:RANGES_PER_DAY]
            for n, h in enumerate(saved):
                week[day * RANGES_PER_DAY + n] = [h.starts, h.ends]
        return hours_page(week)

    ranges, problems = [], []
    for day, name in enumerate(WEEKDAYS):
        previous_end = 0
        for n in range(RANGES_PER_DAY):
            start, end = (request.form.get(f"{key}-{day}-{n}", "") for key in ("start", "end"))
            values = [int(v) if v.isdecimal() and len(v) < 5 else v for v in (start, end)]
            week[day * RANGES_PER_DAY + n] = values
            if not start and not end:
                continue
            if any(v not in CHOICES for v in values):
                problems.append(f"{name}: choose both a start and an end time.")
            elif values[0] >= values[1]:
                problems.append(f"{name}: the end must be after the start.")
            elif values[0] < previous_end:
                problems.append(f"{name}: the second time must start after the first one ends.")
            else:
                previous_end = values[1]
                ranges.append(OpeningHours(weekday=day, starts=values[0], ends=values[1]))
    if problems:
        return hours_page(week, problems), 400

    provider.hours = ranges
    db.session.commit()
    flash("Hours saved. Appointments already booked stay as they are.", "success")
    return redirect(url_for(".hours"))


def hours_page(week, problems=()):
    today = now().date()
    return render_template(
        "provider/hours.html",
        weekdays=WEEKDAYS,
        week=week,
        choices=CHOICES,
        problems=problems,
        days_off=[d for d in current_user.provider.days_off if d.day >= today],
        day_off_form=DayOffForm(formdata=None),
    )


@bp.post("/days-off")
def add_day_off():
    provider, form = current_user.provider, DayOffForm()
    if not form.validate_on_submit() or form.day.data < now().date():
        flash("Pick a day from today onwards.", "error")
        return redirect(url_for(".hours"))
    day = form.day.data
    if any(d.day == day for d in provider.days_off):
        flash("That day is already off.", "error")
        return redirect(url_for(".hours"))

    provider.days_off.append(DayOff(day=day))
    db.session.commit()
    times = db.session.scalars(
        select(Appointment.starts_at).where(
            Appointment.provider_id == provider.id, Appointment.status == BOOKED
        )
    )
    booked = sum(starts_at.date() == day for starts_at in times)
    if booked:
        flash(
            f"{format_date(day)} is off. {booked} booked appointment{'s' if booked > 1 else ''} "
            "that day still stand, so change or cancel them in your schedule.",
            "error",
        )
    else:
        flash(f"{format_date(day)} is off.", "success")
    return redirect(url_for(".hours"))


@bp.post("/days-off/<int:day_off_id>/delete")
def delete_day_off(day_off_id):
    day_off = db.first_or_404(
        select(DayOff).where(
            DayOff.id == day_off_id, DayOff.provider_id == current_user.provider.id
        )
    )
    db.session.delete(day_off)
    db.session.commit()
    flash("You are working that day again.", "success")
    return redirect(url_for(".hours"))


@bp.route("/clinic", methods=["GET", "POST"])
def clinic():
    clinic = current_user.provider.clinic
    if not clinic:
        flash("Add your clinic's name first.", "error")
        return redirect(url_for("provider.profile"))
    form = ClinicForm(obj=clinic)
    if request.method == "POST" and not can_edit(clinic):
        abort(403)
    if form.validate_on_submit():
        form.populate_obj(clinic)
        db.session.commit()
        flash("Clinic details saved.", "success")
        return redirect(url_for(".clinic"))
    return render_template(
        "provider/clinic.html", clinic=clinic, form=form, can_edit=can_edit(clinic)
    )


def can_edit(clinic):
    """Anyone can type a clinic's name, so only a verified doctor may change a shared one."""
    provider = current_user.provider
    return provider.verified or clinic.providers == [provider]
