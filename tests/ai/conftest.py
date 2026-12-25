"""Fixtures for the AI tests. They use the real app, models, sign-in rules and pages."""
import time
import types
from datetime import datetime

import pytest

from app import create_app
from app.extensions import db
from app.models import Appointment, ClinicalNote, User, create_profile

NOTE = "Fever and sore throat for 3 days. Temp 38.4C. Likely viral. Paracetamol 500 mg."


@pytest.fixture
def make_app():
    """Return a function that builds the app with the given settings."""

    def build(**settings):
        return create_app({
            "SECRET_KEY": "test-only",
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "AI_BACKEND": "mock",
            "AUTH_MODE": "local",
            **settings,
        })

    return build


@pytest.fixture
def clinic(make_app):
    """An app holding one note, written by dr.a for one patient."""
    app = make_app()
    with app.app_context():
        db.create_all()
        # The patient comes first, so user ids and profile ids differ.
        people = {
            "patient": User(email="patient@example.test", role="patient"),
            "dr.a": User(email="dr.a@example.test", role="provider"),
            "dr.b": User(email="dr.b@example.test", role="provider"),
        }
        for name, user in people.items():
            create_profile(user, name)
        db.session.add_all(people.values())
        appointment = Appointment(
            patient=people["patient"].patient,
            provider=people["dr.a"].provider,
            starts_at=datetime(2026, 12, 1, 9),
            status="completed",  # patients can read a note from then on
        )
        note = ClinicalNote(appointment=appointment, body=NOTE)
        db.session.add_all([appointment, note])
        db.session.commit()
        ids = {name: user.get_id() for name, user in people.items()}
        note_id, appointment_id = note.id, appointment.id

    def saved_summary():
        with app.app_context():
            return db.session.get(ClinicalNote, note_id).ai_summary

    def set_body(text):
        with app.app_context():
            db.session.get(ClinicalNote, note_id).body = text
            db.session.commit()

    def client_for(name=None):
        client = app.test_client()
        if name:
            with client.session_transaction() as session:
                session["_user_id"], session["_fresh"] = ids[name], True
                session["signed_in_at"] = int(time.time())
        return client

    return types.SimpleNamespace(
        app=app,
        url=f"/ai/notes/{note_id}/summary",
        page=f"/provider/appointments/{appointment_id}",
        client_for=client_for,
        saved_summary=saved_summary,
        set_body=set_body,
    )
