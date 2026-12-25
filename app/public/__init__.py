"""Pages anyone can see: the doctor directory and each doctor's page."""
from itertools import groupby

from flask import Blueprint, abort, render_template, request
from sqlalchemy import or_, select

from ..extensions import db
from ..models import PROVIDER, Clinic, ProviderProfile
from ..scheduling import next_free_slots

bp = Blueprint("public", __name__)


def listed_providers():
    """Only verified providers with a complete profile, who are still providers, are shown."""
    return select(ProviderProfile).join(ProviderProfile.clinic).where(
        ProviderProfile.verified,
        ProviderProfile.specialty.is_not(None),
        ProviderProfile.user.has(role=PROVIDER),
    )


def listed_specialties():
    return db.session.scalars(
        listed_providers().with_only_columns(ProviderProfile.specialty).distinct()
        .order_by(ProviderProfile.specialty)
    ).all()


@bp.get("/")
def home():
    search = request.args.get("q", "").strip()
    specialty = request.args.get("specialty", "")

    query = listed_providers()
    if search:
        query = query.where(
            or_(
                ProviderProfile.full_name.icontains(search, autoescape=True),
                Clinic.name.icontains(search, autoescape=True),
                Clinic.address.icontains(search, autoescape=True),
                Clinic.about.icontains(search, autoescape=True),
                ProviderProfile.specialty.icontains(search, autoescape=True),
                ProviderProfile.bio.icontains(search, autoescape=True),
            )
        )
    if specialty:
        query = query.where(ProviderProfile.specialty == specialty)

    providers = db.session.scalars(
        query.order_by(Clinic.name, ProviderProfile.full_name)
    ).all()
    clinics = [
        (clinic, list(doctors)) for clinic, doctors in groupby(providers, key=lambda p: p.clinic)
    ]
    return render_template(
        "public/home.html",
        clinics=clinics,
        free=next_free_slots(providers),
        specialties=listed_specialties(),
        search=search,
        specialty=specialty,
    )


@bp.get("/doctors/<int:provider_id>")
def doctor(provider_id):
    provider = db.first_or_404(listed_providers().where(ProviderProfile.id == provider_id))
    return render_template(
        "public/doctor.html",
        provider=provider,
        slots=next_free_slots([provider], count=8)[provider.id],
    )


@bp.get("/clinics/<int:clinic_id>")
def clinic(clinic_id):
    clinic = db.get_or_404(Clinic, clinic_id)
    doctors = db.session.scalars(
        listed_providers()
        .where(ProviderProfile.clinic_id == clinic_id)
        .order_by(ProviderProfile.full_name)
    ).all()
    if not doctors:
        abort(404)  # nobody at this clinic has been verified
    return render_template(
        "public/clinic.html", clinic=clinic, doctors=doctors, free=next_free_slots(doctors)
    )


@bp.get("/healthz")
def health():
    """The cloud platform calls this to check that the app is running."""
    return {"status": "ok"}
