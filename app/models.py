"""Database tables.

Column types are portable across SQLite, Oracle Autonomous Database and Azure SQL.
Oracle stores an empty string as NULL, so optional text is nullable and
callers should save `value or None`.
"""
import uuid
from datetime import date, datetime

from flask_login import UserMixin
from sqlalchemy import CheckConstraint, ForeignKey, Identity, Index, Unicode, UnicodeText, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .clock import now
from .extensions import db

PATIENT = "patient"
PROVIDER = "provider"

BOOKED = "booked"
COMPLETED = "completed"
CANCELLED = "cancelled"


def primary_key():
    return mapped_column(Identity(), primary_key=True)


class User(UserMixin, db.Model):
    """A sign-in account. Personal details live in the matching profile."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('patient', 'provider')", name="ck_users_role"),
        # Azure SQL allows only one NULL in a unique index unless NULLs are filtered out.
        Index(
            "uq_users_external_id",
            "external_id",
            unique=True,
            mssql_where=db.text("external_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = primary_key()
    external_id: Mapped[str | None] = mapped_column(Unicode(255))
    email: Mapped[str] = mapped_column(Unicode(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Unicode(255))
    role: Mapped[str] = mapped_column(Unicode(20))
    created_at: Mapped[datetime] = mapped_column(default=now)

    patient: Mapped["PatientProfile | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    provider: Mapped["ProviderProfile | None"] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def profile(self):
        return self.patient if self.role == PATIENT else self.provider


class PatientProfile(db.Model):
    __tablename__ = "patient_profiles"

    id: Mapped[int] = primary_key()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    full_name: Mapped[str] = mapped_column(Unicode(120))
    date_of_birth: Mapped[date | None]
    phone: Mapped[str | None] = mapped_column(Unicode(30))
    medical_history: Mapped[str | None] = mapped_column(UnicodeText)

    user: Mapped[User] = relationship(back_populates="patient")
    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan"
    )


class ProviderProfile(db.Model):
    __tablename__ = "provider_profiles"

    id: Mapped[int] = primary_key()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    full_name: Mapped[str] = mapped_column(Unicode(120))
    specialty: Mapped[str | None] = mapped_column(Unicode(80))
    clinic_name: Mapped[str | None] = mapped_column(Unicode(120))
    # Only verified providers appear in the public list and can be booked.
    verified: Mapped[bool] = mapped_column(default=False)

    user: Mapped[User] = relationship(back_populates="provider")
    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="provider", cascade="all, delete-orphan"
    )


class Appointment(db.Model):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('booked', 'completed', 'cancelled')", name="ck_appointments_status"
        ),
    )

    id: Mapped[int] = primary_key()
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("provider_profiles.id"), index=True)
    starts_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(Unicode(20), default=BOOKED)
    reason: Mapped[str | None] = mapped_column(Unicode(500))
    meeting_url: Mapped[str | None] = mapped_column(Unicode(500))
    # Filled in automatically below. Being unique, it stops two people who
    # press "Book" at the same moment from both getting the slot.
    slot_key: Mapped[str] = mapped_column(Unicode(80), unique=True)

    patient: Mapped[PatientProfile] = relationship(back_populates="appointments")
    provider: Mapped[ProviderProfile] = relationship(back_populates="appointments")
    note: Mapped["ClinicalNote | None"] = relationship(
        back_populates="appointment", cascade="all, delete-orphan"
    )
    prescriptions: Mapped[list["Prescription"]] = relationship(
        back_populates="appointment", cascade="all, delete-orphan", order_by="Prescription.id"
    )


class ClinicalNote(db.Model):
    """One note per appointment, written by the provider."""

    __tablename__ = "clinical_notes"

    id: Mapped[int] = primary_key()
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), unique=True)
    body: Mapped[str] = mapped_column(UnicodeText)
    ai_summary: Mapped[str | None] = mapped_column(UnicodeText)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)

    appointment: Mapped[Appointment] = relationship(back_populates="note")


class Prescription(db.Model):
    __tablename__ = "prescriptions"

    id: Mapped[int] = primary_key()
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), index=True)
    medicine: Mapped[str] = mapped_column(Unicode(120))
    dosage: Mapped[str] = mapped_column(Unicode(120))
    instructions: Mapped[str | None] = mapped_column(Unicode(500))

    appointment: Mapped[Appointment] = relationship(back_populates="prescriptions")


@event.listens_for(Appointment, "before_insert")
@event.listens_for(Appointment, "before_update")
def set_slot_key(mapper, connection, appointment):
    """A live appointment holds its provider's time. A cancelled one releases it."""
    if appointment.status == CANCELLED:
        if not (appointment.slot_key or "").startswith(CANCELLED):
            appointment.slot_key = f"{CANCELLED}:{uuid.uuid4()}"
    else:
        provider_id = appointment.provider_id or appointment.provider.id
        appointment.slot_key = f"{provider_id}:{appointment.starts_at:%Y-%m-%dT%H:%M}"


def create_profile(user, full_name, **details):
    """Add the profile that matches the user's role. The caller commits."""
    if user.role == PATIENT:
        user.patient = PatientProfile(full_name=full_name, **details)
    else:
        user.provider = ProviderProfile(full_name=full_name, **details)
    return user.profile
