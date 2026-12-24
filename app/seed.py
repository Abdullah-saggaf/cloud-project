"""Commands for setting up the database: init-db, seed and verify-provider."""
from datetime import date, timedelta

import click
from flask import Blueprint
from werkzeug.security import generate_password_hash

from .clock import now
from .extensions import db
from .models import (
    BOOKED,
    CANCELLED,
    COMPLETED,
    PATIENT,
    PROVIDER,
    Appointment,
    ClinicalNote,
    Prescription,
    User,
    create_profile,
)
from .scheduling import day_slots, new_meeting_url

bp = Blueprint("commands", __name__, cli_group=None)

# Every person here is made up. example.com is reserved for examples.
DOCTORS = [
    # email name, full name, specialty, clinic, verified
    ("farah.aziz", "Dr Farah Aziz", "Family medicine", "Klinik Seri Melur, Kuantan", True),
    ("daniel.wong", "Dr Daniel Wong", "Dermatology", "Klinik Seri Melur, Kuantan", True),
    ("priya.nair", "Dr Priya Nair", "Cardiology", "Teluk Heart Centre, Penang", True),
    ("hakim.yusof", "Dr Hakim Yusof", "Paediatrics", "Klinik Kanak-Kanak Ceria, Shah Alam", True),
    ("mei.chong", "Dr Mei Chong", "Family medicine", "Klinik Kanak-Kanak Ceria, Shah Alam", True),
    ("omar.said", "Dr Omar Said", "Psychiatry", "Klinik Tenang, Ipoh", False),
]
PATIENTS = [
    # email name, full name, date of birth, phone, medical history
    ("aina.rahman", "Aina Rahman", date(1994, 5, 17), "010-000 0001",
     "Asthma since childhood. Allergic to penicillin.\nUses a salbutamol inhaler when needed."),
    ("jason.lee", "Jason Lee", date(1978, 11, 2), "010-000 0002",
     "High blood pressure, diagnosed 2019. Takes amlodipine 5 mg daily."),
    ("kavitha.raj", "Kavitha Raj", date(1989, 8, 23), "010-000 0003", None),
]
# patient, doctor, working days from today, slot number, status, reason
VISITS = [
    ("aina.rahman", "farah.aziz", -8, 2, COMPLETED, "Cough and tight chest for five days"),
    ("jason.lee", "priya.nair", -5, 4, COMPLETED, "Blood pressure review"),
    ("kavitha.raj", "farah.aziz", -2, 1, BOOKED, "Headaches in the afternoon"),
    ("aina.rahman", "farah.aziz", 2, 3, BOOKED, "Asthma follow-up"),
    ("jason.lee", "farah.aziz", 2, 6, BOOKED, "Knee pain after running"),
    ("aina.rahman", "daniel.wong", 4, 0, BOOKED, "Itchy rash on both arms"),
    ("kavitha.raj", "daniel.wong", 3, 5, CANCELLED, "Mole check"),
]
RECORDS = {
    # (patient, doctor): note, prescriptions
    ("aina.rahman", "farah.aziz"): (
        "Five days of dry cough and chest tightness, worse at night and after climbing stairs. "
        "No fever, no blood in sputum. Using salbutamol inhaler three times a day, up from once "
        "a week. Speaks in full sentences on video, no visible distress. Known asthma, allergic "
        "to penicillin.\n\n"
        "Impression: mild asthma flare, likely after a viral cold.\n\n"
        "Plan: start a daily preventer inhaler, keep salbutamol for relief, rinse mouth after "
        "the preventer. Review in two weeks. Go to the emergency department if short of breath "
        "at rest or if the reliever is needed more than every four hours.",
        [
            ("Budesonide inhaler", "200 mcg, one puff twice a day", "Rinse your mouth after each use."),
            ("Salbutamol inhaler", "100 mcg, two puffs when needed", "No more than every four hours."),
        ],
    ),
    ("jason.lee", "priya.nair"): (
        "Routine review. Home readings over two weeks average 148/92. Takes amlodipine 5 mg "
        "every morning and has not missed a dose. Mild ankle swelling in the evenings. No chest "
        "pain, no breathlessness.\n\n"
        "Impression: blood pressure above target.\n\n"
        "Plan: add losartan 50 mg daily, blood test for kidney function and potassium in two "
        "weeks, cut down salt, keep the home readings diary. Review in one month.",
        [("Losartan", "50 mg, once a day", "Take at the same time each day.")],
    ),
}


@bp.cli.command("init-db")
def init_db():
    """Create any missing tables. Existing data stays."""
    db.create_all()
    click.echo("Tables are ready.")


@bp.cli.command("seed")
@click.password_option(envvar="SEED_PASSWORD", help="Password for every sample account.")
def seed(password):
    """Add made-up doctors, patients and visits to an empty database."""
    if db.session.scalar(db.select(User.id).limit(1)):
        raise click.ClickException("The database already has users, so nothing was added.")

    people = {}
    for name, full_name, specialty, clinic, verified in DOCTORS:
        people[name] = add_person(
            name, PROVIDER, password, full_name,
            specialty=specialty, clinic_name=clinic, verified=verified,
        )
    for name, full_name, born, phone, history in PATIENTS:
        people[name] = add_person(
            name, PATIENT, password, full_name,
            date_of_birth=born, phone=phone, medical_history=history,
        )

    for patient, doctor, days, slot, status, reason in VISITS:
        visit = Appointment(
            patient=people[patient],
            provider=people[doctor],
            starts_at=day_slots(working_day(days))[slot],
            status=status,
            reason=reason,
            meeting_url=new_meeting_url(),
        )
        if status == COMPLETED:
            note, prescriptions = RECORDS[patient, doctor]
            visit.note = ClinicalNote(body=note)
            visit.prescriptions = [
                Prescription(medicine=m, dosage=d, instructions=i) for m, d, i in prescriptions
            ]
        db.session.add(visit)

    db.session.commit()
    click.echo("Added sample accounts:")
    for name in people:
        click.echo(f"  {name}@example.com")


@bp.cli.command("verify-provider")
@click.argument("email")
def verify_provider(email):
    """Mark a clinic as checked, so patients can find and book it."""
    user = db.session.scalar(db.select(User).filter_by(email=email, role=PROVIDER))
    if not user:
        raise click.ClickException(f"There is no provider with the email {email}.")
    user.provider.verified = True
    db.session.commit()
    click.echo(f"{user.provider.full_name} is verified.")


def add_person(name, role, password, full_name, **details):
    user = User(
        email=f"{name}@example.com", role=role, password_hash=generate_password_hash(password)
    )
    profile = create_profile(user, full_name, **details)
    db.session.add(user)
    # Save now, because each appointment needs its doctor's id.
    db.session.flush()
    return profile


def working_day(offset):
    """The date a number of working days before or after today."""
    day = now().date()
    step = timedelta(days=1 if offset > 0 else -1)
    while offset:
        day += step
        if day.weekday() < 5:
            offset -= step.days
    return day
