"""Pages anyone can see: the doctor directory and each doctor's page."""
from itertools import groupby

from flask import Blueprint, render_template, request
from sqlalchemy import or_, select

from ..extensions import db
from ..models import ProviderProfile
from ..scheduling import next_free_slots

bp = Blueprint("public", __name__)


def listed_providers():
    """Only verified providers with a complete profile are shown."""
    return select(ProviderProfile).where(
        ProviderProfile.verified,
        ProviderProfile.clinic_name.is_not(None),
        ProviderProfile.specialty.is_not(None),
    )


@bp.get("/")
def home():
    search = request.args.get("q", "").strip()
    specialty = request.args.get("specialty", "")

    query = listed_providers()
    specialties = sorted({p.specialty for p in db.session.scalars(query)})
    if search:
        query = query.where(
            or_(
                ProviderProfile.full_name.icontains(search, autoescape=True),
                ProviderProfile.clinic_name.icontains(search, autoescape=True),
                ProviderProfile.specialty.icontains(search, autoescape=True),
            )
        )
    if specialty:
        query = query.where(ProviderProfile.specialty == specialty)

    providers = db.session.scalars(
        query.order_by(ProviderProfile.clinic_name, ProviderProfile.full_name)
    ).all()
    clinics = [
        (name, list(doctors)) for name, doctors in groupby(providers, key=lambda p: p.clinic_name)
    ]
    return render_template(
        "public/home.html",
        clinics=clinics,
        free=next_free_slots(providers),
        specialties=specialties,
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


@bp.get("/healthz")
def health():
    """The cloud platform calls this to check that the app is running."""
    return {"status": "ok"}
