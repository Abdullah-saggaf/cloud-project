"""Database tables.

Column types are portable across SQLite, Oracle Autonomous Database and Azure SQL.
Oracle stores an empty string as NULL, so optional text is nullable and
callers should save `value or None`.
"""
import uuid
from datetime import date, datetime

from flask_login import UserMixin
from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Unicode,
    UnicodeText,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .clock import now
from .extensions import db

PATIENT = "patient"
PROVIDER = "provider"

BOOKED = "booked"
COMPLETED = "completed"
CANCELLED = "cancelled"

# A new doctor starts with these hours: Monday to Friday, 9 am to 1 pm and 2 pm to 5 pm.
DEFAULT_HOURS = [(day, start * 60, end * 60) for day in range(5) for start, end in ((9, 13), (14, 17))]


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
    assistant_uses: Mapped[list["AssistantUse"]] = relationship(cascade="all, delete-orphan")
    # When an account is deleted, files it uploaded for someone else stay without an uploader.
    uploads: Mapped[list["StoredFile"]] = relationship(back_populates="uploaded_by")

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
    files: Mapped[list["StoredFile"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan", order_by="StoredFile.id.desc()"
    )


class Clinic(db.Model):
    __tablename__ = "clinics"

    id: Mapped[int] = primary_key()
    name: Mapped[str] = mapped_column(Unicode(120), unique=True)
    address: Mapped[str | None] = mapped_column(Unicode(250))
    phone: Mapped[str | None] = mapped_column(Unicode(30))
    about: Mapped[str | None] = mapped_column(Unicode(1000))

    providers: Mapped[list["ProviderProfile"]] = relationship(back_populates="clinic")


class ProviderProfile(db.Model):
    __tablename__ = "provider_profiles"

    id: Mapped[int] = primary_key()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    full_name: Mapped[str] = mapped_column(Unicode(120))
    specialty: Mapped[str | None] = mapped_column(Unicode(80))
    clinic_id: Mapped[int | None] = mapped_column(ForeignKey("clinics.id"), index=True)
    languages: Mapped[str | None] = mapped_column(Unicode(120))
    bio: Mapped[str | None] = mapped_column(Unicode(1000))
    # Only verified providers appear in the public list and can be booked.
    verified: Mapped[bool] = mapped_column(default=False)

    user: Mapped[User] = relationship(back_populates="provider")
    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="provider", cascade="all, delete-orphan"
    )
    clinic: Mapped[Clinic | None] = relationship(back_populates="providers", lazy="joined")
    hours: Mapped[list["OpeningHours"]] = relationship(
        cascade="all, delete-orphan", order_by="OpeningHours.weekday, OpeningHours.starts"
    )
    days_off: Mapped[list["DayOff"]] = relationship(
        cascade="all, delete-orphan", order_by="DayOff.day"
    )

    @property
    def clinic_name(self):
        return self.clinic.name if self.clinic else None


class OpeningHours(db.Model):
    """One stretch of a doctor's week, such as Monday 9 am to 1 pm."""

    __tablename__ = "opening_hours"

    id: Mapped[int] = primary_key()
    provider_id: Mapped[int] = mapped_column(ForeignKey("provider_profiles.id"), index=True)
    weekday: Mapped[int]  # 0 is Monday
    # Minutes after midnight, because Oracle has no column type for a time of day.
    starts: Mapped[int]
    ends: Mapped[int]


class DayOff(db.Model):
    __tablename__ = "days_off"
    __table_args__ = (UniqueConstraint("provider_id", "day", name="uq_days_off"),)

    id: Mapped[int] = primary_key()
    provider_id: Mapped[int] = mapped_column(ForeignKey("provider_profiles.id"))
    day: Mapped[date]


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
    signals: Mapped[list["CallSignal"]] = relationship(cascade="all, delete-orphan")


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


class StoredFile(db.Model):
    """A medical file. The content is in file storage, and this row says whose it is."""

    __tablename__ = "stored_files"

    id: Mapped[int] = primary_key()
    patient_id: Mapped[int] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(Unicode(120))
    filename: Mapped[str] = mapped_column(Unicode(150))
    content_type: Mapped[str] = mapped_column(Unicode(50))
    size: Mapped[int]
    storage_key: Mapped[str] = mapped_column(Unicode(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(default=now)

    patient: Mapped[PatientProfile] = relationship(back_populates="files")
    uploaded_by: Mapped[User | None] = relationship(back_populates="uploads")


class CallSignal(db.Model):
    """A short message that helps two browsers connect. Removed when the visit ends."""

    __tablename__ = "call_signals"
    # Browsers ask for "everything after number N", so SQLite must not reuse a deleted number.
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = primary_key()
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id"), index=True)
    role: Mapped[str] = mapped_column(Unicode(20))
    sender: Mapped[str] = mapped_column(Unicode(40))
    body: Mapped[str] = mapped_column(UnicodeText)
    created_at: Mapped[datetime] = mapped_column(default=now)


class AssistantUse(db.Model):
    """Counts questions to the symptom assistant. The question itself is never stored."""

    __tablename__ = "assistant_uses"

    id: Mapped[int] = primary_key()
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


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
        hours = [OpeningHours(weekday=d, starts=s, ends=e) for d, s, e in DEFAULT_HOURS]
        user.provider = ProviderProfile(full_name=full_name, hours=hours, **details)
    return user.profile
