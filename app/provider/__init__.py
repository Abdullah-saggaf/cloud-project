"""The provider portal. Every query is limited to the signed-in provider's own patients."""
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import logout_user
from flask_wtf import FlaskForm
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload
from wtforms import StringField, TextAreaField
from wtforms.validators import DataRequired, Length

from ..auth import current_user, roles_required
from ..clock import now
from ..extensions import db
from ..models import (
    BOOKED,
    CANCELLED,
    COMPLETED,
    Appointment,
    Clinic,
    ClinicalNote,
    PatientProfile,
    Prescription,
)
from ..scheduling import (
    AppointmentForm,
    chosen_slot,
    clean,
    free_slots,
    last_booking_day,
    requested_day,
    save_appointment,
    slot_choices,
)
from ..storage import delete_contents

bp = Blueprint("provider", __name__, url_prefix="/provider")


@bp.before_request
@roles_required("provider")
def providers_only():
    """Runs before every page in this file, so no page can be left unprotected."""


class NoteForm(FlaskForm):
    body = TextAreaField(
        "Findings, impression and plan",
        [DataRequired("Write the note first."), Length(max=20000)],
        filters=[clean],
    )


class PrescriptionForm(FlaskForm):
    medicine = StringField(
        "Medicine", [DataRequired("Enter the medicine."), Length(max=120)], filters=[clean]
    )
    dosage = StringField(
        "Dosage",
        [DataRequired("Enter the dosage."), Length(max=120)],
        filters=[clean],
        description="Such as 500 mg, twice a day",
    )
    instructions = TextAreaField("Instructions", [Length(max=500)], filters=[clean])


class ProfileForm(FlaskForm):
    full_name = StringField(
        "Full name", [DataRequired("Enter your name."), Length(max=120)], filters=[clean]
    )
    specialty = StringField(
        "Specialty", [DataRequired("Enter your specialty."), Length(max=80)], filters=[clean]
    )
    clinic_name = StringField(
        "Clinic", [DataRequired("Enter your clinic's name."), Length(max=120)], filters=[clean]
    )
    languages = StringField(
        "Languages", [Length(max=120)], filters=[clean], description="Such as Malay, English, Tamil"
    )
    bio = TextAreaField("About you", [Length(max=1000)], filters=[clean])


def own_appointments():
    return (
        select(Appointment)
        .where(Appointment.provider_id == current_user.provider.id)
        .options(joinedload(Appointment.patient))
    )


def get_own_appointment(appointment_id):
    """Another provider's appointment gives the same 404 as one that does not exist."""
    return db.first_or_404(own_appointments().where(Appointment.id == appointment_id))


def own_patients():
    """Patients with an appointment here. A cancelled appointment gives no access."""
    return select(PatientProfile).where(
        PatientProfile.appointments.any(
            (Appointment.provider_id == current_user.provider.id)
            & (Appointment.status != CANCELLED)
        )
    )


def get_own_patient(patient_id):
    return db.first_or_404(own_patients().where(PatientProfile.id == patient_id))


def back_to(appointment_id):
    return redirect(url_for(".appointment", appointment_id=appointment_id))


# --- Schedule -------------------------------------------------------------


@bp.get("/")
def dashboard():
    appointments = db.session.scalars(own_appointments().order_by(Appointment.starts_at)).all()
    today = now().replace(hour=0, minute=0, second=0)
    # A booked appointment from an earlier day still needs its note or outcome.
    overdue = [a for a in appointments if a.status == BOOKED and a.starts_at < today]
    upcoming = [a for a in appointments if a.status == BOOKED and a.starts_at >= today]
    closed = [a for a in reversed(appointments) if a.status != BOOKED]
    return render_template(
        "provider/dashboard.html", overdue=overdue, upcoming=upcoming, closed=closed
    )


@bp.route("/patients/<int:patient_id>/book", methods=["GET", "POST"])
def book(patient_id):
    patient = get_own_patient(patient_id)
    provider = current_user.provider
    day = requested_day(request.args.get("day"), provider)
    form = AppointmentForm()
    slots = free_slots(provider, day, patient)
    form.starts_at.choices = slot_choices(slots)

    if form.validate_on_submit():
        appointment = Appointment(
            patient=patient,
            provider=provider,
            starts_at=chosen_slot(form, slots),
            status=BOOKED,
            reason=form.reason.data,
        )
        if save_appointment(appointment):
            flash("Appointment booked.", "success")
            return back_to(appointment.id)
        flash("That time was just taken. Pick another one.", "error")
        return redirect(url_for(".book", patient_id=patient_id, day=day))

    return render_template(
        "provider/book.html", form=form, patient=patient, day=day, last_day=last_booking_day()
    )


@bp.get("/appointments/<int:appointment_id>")
def appointment(appointment_id):
    return appointment_page(get_own_appointment(appointment_id))


def appointment_page(appointment, note_form=None, prescription_form=None):
    return render_template(
        "provider/appointment.html",
        appointment=appointment,
        note=appointment.note,
        note_form=note_form or NoteForm(formdata=None, obj=appointment.note),
        prescription_form=prescription_form or PrescriptionForm(formdata=None),
    )


@bp.route("/appointments/<int:appointment_id>/edit", methods=["GET", "POST"])
def edit_appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    if appointment.status != BOOKED:
        flash("Only a booked appointment can be changed.", "error")
        return back_to(appointment_id)

    provider = current_user.provider
    current_day = max(appointment.starts_at.date(), now().date())
    day = requested_day(request.args.get("day"), provider, default=current_day)
    form = AppointmentForm(
        starts_at=appointment.starts_at.isoformat(),
        reason=appointment.reason,
    )
    slots = free_slots(provider, day, appointment.patient, moving=appointment)
    form.starts_at.choices = slot_choices(slots)

    if form.validate_on_submit():
        appointment.starts_at = chosen_slot(form, slots)
        appointment.reason = form.reason.data
        if save_appointment(appointment):
            flash("Appointment updated.", "success")
            return back_to(appointment_id)
        flash("That time was just taken. Pick another one.", "error")
        return redirect(url_for(".edit_appointment", appointment_id=appointment_id, day=day))

    return render_template(
        "provider/book.html",
        form=form,
        patient=appointment.patient,
        day=day,
        last_day=last_booking_day(),
        appointment=appointment,
    )


@bp.post("/appointments/<int:appointment_id>/complete")
def complete_appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    if appointment.status == BOOKED:
        appointment.status = COMPLETED
        appointment.signals.clear()
        db.session.commit()
        flash("Appointment completed. The patient can now read the note and prescriptions.", "success")
    else:
        flash("Only a booked appointment can be completed.", "error")
    return back_to(appointment_id)


@bp.post("/appointments/<int:appointment_id>/cancel")
def cancel_appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    if appointment.status != BOOKED:
        flash("Only a booked appointment can be cancelled.", "error")
    elif appointment.note or appointment.prescriptions:
        flash("This appointment has a note or prescription. Mark it completed instead.", "error")
    else:
        appointment.status = CANCELLED
        appointment.signals.clear()
        db.session.commit()
        flash("Appointment cancelled.", "success")
    return back_to(appointment_id)


@bp.post("/appointments/<int:appointment_id>/delete")
def delete_appointment(appointment_id):
    appointment = get_own_appointment(appointment_id)
    if appointment.status != CANCELLED:
        flash("Cancel the appointment before deleting it.", "error")
        return back_to(appointment_id)
    db.session.delete(appointment)
    db.session.commit()
    flash("Appointment deleted.", "success")
    return redirect(url_for(".dashboard"))


# --- Notes and prescriptions ----------------------------------------------


def get_open_appointment(appointment_id):
    """An appointment that can hold records, which a cancelled one cannot."""
    return db.first_or_404(
        own_appointments().where(
            Appointment.id == appointment_id, Appointment.status != CANCELLED
        )
    )


@bp.post("/appointments/<int:appointment_id>/note")
def save_note(appointment_id):
    appointment = get_open_appointment(appointment_id)
    form = NoteForm()
    if not form.validate_on_submit():
        return appointment_page(appointment, note_form=form), 400

    body = form.body.data
    if not appointment.note:
        appointment.note = ClinicalNote(body=body)
    elif appointment.note.body != body:
        appointment.note.body = body
        # The old AI summary describes the old text.
        appointment.note.ai_summary = None
    db.session.commit()
    flash("Note saved.", "success")
    return back_to(appointment_id)


@bp.post("/appointments/<int:appointment_id>/note/delete")
def delete_note(appointment_id):
    appointment = get_open_appointment(appointment_id)
    appointment.note = None
    db.session.commit()
    flash("Note deleted.", "success")
    return back_to(appointment_id)


@bp.post("/appointments/<int:appointment_id>/prescriptions")
def add_prescription(appointment_id):
    appointment = get_open_appointment(appointment_id)
    form = PrescriptionForm()
    if not form.validate_on_submit():
        return appointment_page(appointment, prescription_form=form), 400
    prescription = Prescription()
    fill_prescription(prescription, form)
    appointment.prescriptions.append(prescription)
    db.session.commit()
    flash("Prescription added.", "success")
    return back_to(appointment_id)


@bp.route("/prescriptions/<int:prescription_id>", methods=["GET", "POST"])
def edit_prescription(prescription_id):
    prescription = get_own_prescription(prescription_id)
    form = PrescriptionForm(obj=prescription)
    if form.validate_on_submit():
        fill_prescription(prescription, form)
        db.session.commit()
        flash("Prescription updated.", "success")
        return back_to(prescription.appointment_id)
    return render_template("provider/prescription.html", form=form, prescription=prescription)


@bp.post("/prescriptions/<int:prescription_id>/delete")
def delete_prescription(prescription_id):
    prescription = get_own_prescription(prescription_id)
    appointment_id = prescription.appointment_id
    db.session.delete(prescription)
    db.session.commit()
    flash("Prescription deleted.", "success")
    return back_to(appointment_id)


def get_own_prescription(prescription_id):
    return db.first_or_404(
        select(Prescription)
        .join(Prescription.appointment)
        .where(
            Prescription.id == prescription_id,
            Appointment.provider_id == current_user.provider.id,
        )
    )


def fill_prescription(prescription, form):
    prescription.medicine = form.medicine.data
    prescription.dosage = form.dosage.data
    prescription.instructions = form.instructions.data


# --- Patients -------------------------------------------------------------


@bp.get("/patients")
def patients():
    patients = db.session.scalars(own_patients().order_by(PatientProfile.full_name)).all()
    return render_template("provider/patients.html", patients=patients)


@bp.get("/patients/<int:patient_id>")
def patient(patient_id):
    patient = get_own_patient(patient_id)
    appointments = db.session.scalars(
        own_appointments()
        .where(Appointment.patient_id == patient_id)
        .order_by(Appointment.starts_at.desc())
    ).all()
    return render_template("provider/patient.html", patient=patient, appointments=appointments)


# --- Clinic profile -------------------------------------------------------


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    profile = current_user.provider
    form = ProfileForm(obj=profile)
    if form.validate_on_submit():
        clinic = find_or_create_clinic(form.clinic_name.data)
        if (clinic, form.specialty.data) != (profile.clinic, profile.specialty):
            # MediConnect checked the old details, so patients cannot rely on the new ones yet.
            profile.verified = False
        profile.clinic = clinic
        profile.full_name = form.full_name.data
        profile.specialty = form.specialty.data
        profile.languages = form.languages.data
        profile.bio = form.bio.data
        db.session.commit()
        flash("Your profile is saved.", "success")
        return redirect(url_for(".profile"))
    return render_template(
        "provider/profile.html",
        form=form,
        profile=profile,
        clinics=db.session.scalars(select(Clinic.name).order_by(Clinic.name)).all(),
    )


def find_or_create_clinic(name):
    clinic = db.session.scalar(select(Clinic).where(func.lower(Clinic.name) == name.lower()))
    return clinic or Clinic(name=name)


@bp.route("/profile/delete", methods=["GET", "POST"])
def delete_profile():
    """Appointments that are booked or completed belong to patients too, so they block this."""
    live = db.session.scalars(
        own_appointments().where(Appointment.status != CANCELLED).limit(1)
    ).first()
    if request.method == "GET" or live:
        return render_template("provider/delete.html", blocked=live is not None)
    user = current_user._get_current_object()
    logout_user()
    # Someone who was a patient first also has files.
    keys = [file.storage_key for file in user.patient.files] if user.patient else []
    db.session.delete(user)
    db.session.commit()
    delete_contents(keys)
    flash("Your account is deleted.", "success")
    return redirect(url_for("public.home"))
