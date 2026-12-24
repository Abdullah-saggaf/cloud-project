"""AI clinical note summarizer.

A provider presses a button on an appointment and gets a short draft summary of
the note they wrote. `AI_BACKEND` picks who writes it: `mock` (no AI, for
development), `oci` (Oracle Generative AI) or `azure_openai`.
"""
from .backends import check_settings
from .service import NoteInputError, SummaryError, SummaryResult, summarize_note

__all__ = ["NoteInputError", "SummaryError", "SummaryResult", "init_ai", "summarize_note"]


def init_ai(app):
    """Check the AI settings and add the summary route. Called by create_app()."""
    # Imported here because the routes need app.auth and app.models.
    from .routes import bp

    check_settings(app.config)
    app.register_blueprint(bp)
