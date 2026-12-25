"""Commands for setting up the database: init-db, seed, verify-provider and remove-provider."""
import uuid
from datetime import date, timedelta

import click
from flask import Blueprint
from werkzeug.security import generate_password_hash

from .auth.accounts import normalise_email
from .clock import now
from .extensions import db
from .models import (
    BOOKED,
    CANCELLED,
    COMPLETED,
    PATIENT,
    PROVIDER,
    Appointment,
    Clinic,
    ClinicalNote,
    Prescription,
    StoredFile,
    User,
    create_profile,
)
from .scheduling import day_slots
from .storage import get_storage

bp = Blueprint("commands", __name__, cli_group=None)

# Every person here is made up. example.com is reserved for examples.
CLINICS = [
    # name, address, phone, about
    ("Klinik Seri Melur", "Jalan Contoh 1, Kuantan, Pahang", "09-000 0001",
     "A neighbourhood clinic for general and skin care, seeing patients by video since 2024."),
    ("Teluk Heart Centre", "Jalan Contoh 2, George Town, Penang", "04-000 0002",
     "Heart checks, blood pressure reviews and follow-up after hospital."),
    ("Klinik Kanak-Kanak Ceria", "Jalan Contoh 3, Shah Alam, Selangor", "03-0000 0003",
     "Care for children and their parents under one roof."),
    ("Klinik Tenang", "Jalan Contoh 4, Ipoh, Perak", "05-000 0004", None),
]
DOCTORS = [
    # email name, full name, specialty, clinic, languages, about, verified
    ("farah.aziz", "Dr Farah Aziz", "Family medicine", "Klinik Seri Melur", "Malay, English",
     "Looks after whole families, with a special interest in asthma and diabetes.", True),
    ("daniel.wong", "Dr Daniel Wong", "Dermatology", "Klinik Seri Melur", "English, Mandarin, Malay",
     "Treats eczema, acne and other skin conditions in adults and children.", True),
    ("priya.nair", "Dr Priya Nair", "Cardiology", "Teluk Heart Centre", "English, Tamil, Malay",
     "Helps people manage blood pressure and heart rhythm problems.", True),
    ("hakim.yusof", "Dr Hakim Yusof", "Paediatrics", "Klinik Kanak-Kanak Ceria", "Malay, English",
     "Sees newborns to teenagers, and is happy to answer the small questions too.", True),
    ("mei.chong", "Dr Mei Chong", "Family medicine", "Klinik Kanak-Kanak Ceria",
     "English, Cantonese, Malay", "Family doctor for parents and children.", True),
    ("omar.said", "Dr Omar Said", "Psychiatry", "Klinik Tenang", "Malay, English", None, False),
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

    clinics = {
        name: Clinic(name=name, address=address, phone=phone, about=about)
        for name, address, phone, about in CLINICS
    }
    people = {}
    for name, full_name, specialty, clinic, languages, bio, verified in DOCTORS:
        people[name] = add_person(
            name, PROVIDER, password, full_name,
            specialty=specialty, clinic=clinics[clinic], languages=languages, bio=bio,
            verified=verified,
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
            starts_at=day_slots(people[doctor], working_day(days))[slot],
            status=status,
            reason=reason,
        )
        if status == COMPLETED:
            note, prescriptions = RECORDS[patient, doctor]
            visit.note = ClinicalNote(body=note)
            visit.prescriptions = [
                Prescription(medicine=m, dosage=d, instructions=i) for m, d, i in prescriptions
            ]
        db.session.add(visit)

    report = sample_pdf("Peak flow diary, made-up sample", ["Mon 420", "Tue 410", "Wed 390"])
    file = StoredFile(
        patient=people["aina.rahman"],
        uploaded_by=people["aina.rahman"].user,
        title="Peak flow diary",
        filename="peak-flow-diary.pdf",
        content_type="application/pdf",
        size=len(report),
        storage_key=f"patients/{uuid.uuid4()}",
    )
    get_storage().save(file.storage_key, report, file.content_type)
    db.session.add(file)

    db.session.commit()
    click.echo("Added sample accounts:")
    for name in people:
        click.echo(f"  {name}@example.com")


@bp.cli.command("verify-provider")
@click.argument("email")
def verify_provider(email):
    """Mark a clinic as checked, so patients can find and book it."""
    user = find_provider(email)
    user.provider.verified = True
    db.session.commit()
    click.echo(f"{user.provider.full_name} is verified.")


@bp.cli.command("remove-provider")
@click.argument("email")
def remove_provider(email):
    """End a doctor's access at once. The account stays, as a patient's.

    With cloud sign-in, first remove them from the provider group. Otherwise
    their next sign-in makes them a provider again.
    """
    user = find_provider(email)
    name = user.provider.full_name
    user.role = PATIENT
    user.provider.verified = False
    if not user.patient:
        create_profile(user, name)
    db.session.commit()
    click.echo(f"{name} is no longer a provider. Booked visits stay, so tell those patients.")


def find_provider(email):
    user = db.session.scalar(
        db.select(User).filter_by(email=normalise_email(email), role=PROVIDER)
    )
    if not user:
        raise click.ClickException(
            f"There is no provider with the email {email}. "
            "With cloud sign-in, the account is made when the doctor first signs in on the site."
        )
    return user


def add_person(name, role, password, full_name, **details):
    user = User(
        email=f"{name}@example.com", role=role, password_hash=generate_password_hash(password)
    )
    profile = create_profile(user, full_name, **details)
    db.session.add(user)
    # Save now, because each appointment needs its doctor's id.
    db.session.flush()
    return profile


def sample_pdf(title, lines):
    """A one-page PDF, written by hand to avoid another package."""
    text = " ".join(f"({line}) Tj 0 -24 Td" for line in [title, *lines])
    stream = f"BT /F1 14 Tf 60 760 Td {text} ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf, offsets = "%PDF-1.4\n", []
    for number, content in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    size = len(objects) + 1
    pdf += (
        f"xref\n0 {size}\n0000000000 65535 f \n{table}"
        f"trailer << /Size {size} /Root 1 0 R >>\nstartxref\n{len(pdf)}\n%%EOF\n"
    )
    return pdf.encode("ascii")


def working_day(offset):
    """The date a number of working days before or after today."""
    day = now().date()
    step = timedelta(days=1 if offset > 0 else -1)
    while offset:
        day += step
        if day.weekday() < 5:
            offset -= step.days
    return day
