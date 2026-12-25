"""The patient portal. Every query is limited to the signed-in patient's own records."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import logout_user
from flask_wtf import FlaskForm
from sqlalchemy import select
from sqlalchemy.orm import joinedload
from wtforms import DateField, StringField, TextAreaField
from wtforms.validators import DataRequired, Length, Optional, ValidationError

from ..ai.assistant import SuggestionError, suggest_for
from ..auth import current_user, roles_required
from ..clock import now
from ..extensions import db
from ..models import BOOKED, CANCELLED, COMPLETED, Appointment, ProviderProfile
from ..public import listed_providers, listed_specialties
from ..scheduling import (
    AppointmentForm,
    chosen_slot,
    clean,
    free_slots,
    last_booking_day,
    next_free_slots,
    requested_day,
    save_appointment,
    slot_choices,
)
from ..storage import delete_contents

bp = Blueprint("patient", __name__, url_prefix="/patient")


@bp.before_request
@roles_required("patient")
def patients_only():
    """Runs before every page in this file, so no page can be left unprotected."""


class ProfileForm(FlaskForm):
    full_name = StringField(
        "Full name", [DataRequired("Enter your name."), Length(max=120)], filters=[clean]
    )
    date_of_birth = DateField("Date of birth", [Optional()])
    phone = StringField("Phone number", [Length(max=30)], filters=[clean])
    medical_history = TextAreaField(
        "Medical history",
        [Length(max=5000)],
        filters=[clean],
        description="Conditions, allergies and regular medicines. "
        "Doctors you have an appointment with can read this.",
    )

    def validate_date_of_birth(self, field):
        if field.data and field.data > now().date():
            raise ValidationError("Enter a date in the past.")


class SymptomForm(FlaskForm):
    symptoms = TextAreaField(
        "What is bothering you?",
        [
            DataRequired("Describe your symptoms first."),
            Length(min=10, max=2000, message="Write between 10 and 2,000 characters."),
        ],
        filters=[clean],
        description="Say what you feel, where, and since when. Leave out your name and IC number.",
    )


def own_appointments():
    return (
        select(Appointment)
        .where(Appointment.patient_id == current_user.patient.id)
        .options(joinedload(Appointment.provider))
    )


def get_own_appointment(appointment_id):
    """Someone else's appointment gives the same 404 as one that does not exist."""
    return db.first_or_404(own_appointments().where(Appointment.id == appointment_id))


def can_change(appointment):
    return appointment.status == BOOKED and appointment.starts_at > now()


# --- Appointments ---------------------------------------------------------


@bp.get("/")
def dashboard():
    appointments = db.session.scalars(own_appointments().order_by(Appointment.starts_at)).all()
    today = now().replace(hour=0, minute=0, second=0)
    upcoming = [a for a in appointments if a.status == BOOKED and a.starts_at >= today]
    earlier = [a for a in reversed(appointments) if a not in upcoming]
    return render_template("patient/dashboard.html", upcoming=upcoming, earlier=earlier)


@bp.route("/book/<int:provider_id>", methods=["GET", "POST"])
def book(provider_id):
    provider = db.first_or_404(listed_providers().where(ProviderProfile.id == provider_id))
    day = requested_day(request.args.get("day"), provider)
    form = AppointmentForm(starts_at=request.args.get("time"))
    slots = free_slots(provider, day, current_user.patient)
    form.starts_at.choices = slot_choices(slots)

    if form.validate_on_submit():
        appointment = Appointment(
            patient=current_user.patient,
            provider=provider,
            starts_at=chosen_slot(form, slots),
            status=BOOKED,
            reason=form.reason.data,
        )
        if save_appointment(appointment):
            flash("Appointment booked.", "success")
            return redirect(url_for(".appointment", appointment_id=appointment.id))
        flash("Someone just took that time. Pick another one.", "error")
        return redirect(url_for(".book", provider_id=provider_id, day=day))

    return render_template(
        "patient/book.html", form=form, provider=provider, day=day, last_day=last_booking_day()
    )


@bp.get("/appointments/<int:appointment_id>")
def appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    return render_template(
        "patient/appointment.html", appointment=appointment, can_change=can_change(appointment)
    )


@bp.route("/appointments/<int:appointment_id>/edit", methods=["GET", "POST"])
def edit_appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    if not can_change(appointment):
        flash("This appointment can no longer be changed.", "error")
        return redirect(url_for(".appointment", appointment_id=appointment_id))

    provider = appointment.provider
    day = requested_day(request.args.get("day"), provider, default=appointment.starts_at.date())
    form = AppointmentForm(
        starts_at=appointment.starts_at.isoformat(), reason=appointment.reason
    )
    slots = free_slots(provider, day, current_user.patient, moving=appointment)
    form.starts_at.choices = slot_choices(slots)

    if form.validate_on_submit():
        appointment.starts_at = chosen_slot(form, slots)
        appointment.reason = form.reason.data
        if save_appointment(appointment):
            flash("Appointment updated.", "success")
            return redirect(url_for(".appointment", appointment_id=appointment_id))
        flash("Someone just took that time. Pick another one.", "error")
        return redirect(url_for(".edit_appointment", appointment_id=appointment_id, day=day))

    return render_template(
        "patient/book.html",
        form=form,
        provider=provider,
        day=day,
        last_day=last_booking_day(),
        appointment=appointment,
    )


@bp.post("/appointments/<int:appointment_id>/cancel")
def cancel_appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    if not can_change(appointment) or appointment.note or appointment.prescriptions:
        flash("This appointment can no longer be cancelled.", "error")
    else:
        appointment.status = CANCELLED
        appointment.signals.clear()
        db.session.commit()
        flash("Appointment cancelled.", "success")
    return redirect(url_for(".appointment", appointment_id=appointment_id))


@bp.post("/appointments/<int:appointment_id>/delete")
def delete_appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    if appointment.status != CANCELLED:
        flash("Cancel the appointment before deleting it.", "error")
        return redirect(url_for(".appointment", appointment_id=appointment_id))
    db.session.delete(appointment)
    db.session.commit()
    flash("Appointment deleted.", "success")
    return redirect(url_for(".dashboard"))


# --- Health records and personal details ----------------------------------


@bp.get("/records")
def records():
    """Notes and prescriptions, shown once the doctor completes the appointment."""
    completed = db.session.scalars(
        own_appointments()
        .where(Appointment.status == COMPLETED)
        .order_by(Appointment.starts_at.desc())
    ).all()
    return render_template(
        "patient/records.html",
        profile=current_user.patient,
        patient=current_user.patient,
        appointments=completed,
    )


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    profile = current_user.patient
    form = ProfileForm(obj=profile)
    if form.validate_on_submit():
        profile.full_name = form.full_name.data
        profile.date_of_birth = form.date_of_birth.data
        profile.phone = form.phone.data
        profile.medical_history = form.medical_history.data
        db.session.commit()
        flash("Your details are saved.", "success")
        return redirect(url_for(".profile"))
    return render_template("patient/profile.html", form=form)


@bp.route("/profile/delete", methods=["GET", "POST"])
def delete_profile():
    if request.method == "GET":
        return render_template("patient/delete.html")
    user = current_user._get_current_object()
    if user.provider and any(a.status != CANCELLED for a in user.provider.appointments):
        # A former doctor. Their visits are part of other people's health records.
        flash("Your past visits as a doctor belong to your patients too, so this account has to stay.", "error")
        return redirect(url_for(".profile"))
    logout_user()
    keys = [file.storage_key for file in user.patient.files]
    db.session.delete(user)
    db.session.commit()
    delete_contents(keys)
    flash("Your account and records are deleted.", "success")
    return redirect(url_for("public.home"))


# --- Symptom assistant ----------------------------------------------------


@bp.route("/assistant", methods=["GET", "POST"])
def assistant():
    """Suggests a kind of doctor. The answer is shown once and never stored."""
    form = SymptomForm()
    suggestion, doctors, free = None, [], {}
    if form.validate_on_submit():
        try:
            suggestion = suggest_for(current_user, form.symptoms.data, listed_specialties())
        except SuggestionError as error:
            flash(str(error), "error")
    if suggestion and suggestion.specialty:
        doctors = db.session.scalars(
            listed_providers()
            .where(ProviderProfile.specialty == suggestion.specialty)
            .order_by(ProviderProfile.full_name)
            .limit(5)
        ).all()
        free = next_free_slots(doctors)
    return render_template(
        "patient/assistant.html", form=form, suggestion=suggestion, doctors=doctors, free=free
    )
