"""The summary button's route, and a command that tests the AI connection."""
import click
from flask import Blueprint, flash, redirect, url_for

from app.auth import current_user, roles_required
from app.extensions import db
from app.models import Appointment, ClinicalNote, ProviderProfile

from .backends import get_backend
from .in_database import train
from .service import SummaryError, summarize_note

bp = Blueprint("ai", __name__, url_prefix="/ai", template_folder="templates", cli_group="ai")

SAMPLE_NOTE = (
    "34-year-old with sore throat and fever for 3 days. Denies cough or breathlessness. "
    "Temp 38.4 C, HR 92, BP 118/76. Tonsils red, no pus. Allergic to penicillin (rash). "
    "Likely viral pharyngitis. Paracetamol 500 mg every 6 hours as needed, fluids, rest. "
    "Return in 3 days if not better, sooner if unable to swallow."
)

SAMPLE_SYMPTOMS = "Red itchy patches on both arms for two weeks"


@bp.post("/notes/<int:note_id>/summary")
@roles_required("provider")
def create_summary(note_id):
    # Another provider's note looks the same as one that does not exist.
    note = db.first_or_404(
        db.select(ClinicalNote)
        .join(ClinicalNote.appointment)
        .join(Appointment.provider)
        .where(ClinicalNote.id == note_id, ProviderProfile.user_id == current_user.id)
    )
    try:
        result = summarize_note(note.body)
    except SummaryError as error:
        flash(str(error), "error")
    else:
        note.ai_summary = result.summary
        db.session.commit()
        flash(f"AI draft ready in {result.latency_ms / 1000:.1f} seconds. Model: {result.model}")
    return redirect(url_for("provider.appointment", appointment_id=note.appointment_id))


@bp.cli.command("check")
def check():
    """Summarize a made-up note to test the AI connection."""
    try:
        result = summarize_note(SAMPLE_NOTE)
    except SummaryError as error:
        # The sample holds no patient data, so the full cause is safe to print.
        raise click.ClickException(f"{error}\nCause: {error.__cause__!r}") from error
    click.echo(f"Model:   {result.model}")
    click.echo(f"Latency: {result.latency_ms} ms\n")
    click.echo(result.summary)
    if hasattr(get_backend(), "suggest_specialty"):
        specialty, confidence = get_backend().suggest_specialty(SAMPLE_SYMPTOMS)
        click.echo(f"\nSymptom check: {SAMPLE_SYMPTOMS}\nSuggestion:    {specialty} ({confidence:.0%} sure)")


@bp.cli.command("train")
def train_command():
    """Build the symptom classifier inside the Oracle database."""
    click.echo(f"Trained on {train()} made-up examples.")
