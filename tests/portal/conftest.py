"""Shared test setup: a fresh database with two patients and two doctors.

Tests use an in-memory SQLite database. To run them on another one, set
TEST_DATABASE_URL to an EMPTY database. Every table is dropped after each test.
"""
import os
import time

import pytest
from flask import g

from app import create_app
from app.extensions import db
from app.models import Appointment, Clinic, User, create_profile
from app.scheduling import next_free_slots


@pytest.fixture
def app(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "SQLALCHEMY_DATABASE_URI": os.environ.get("TEST_DATABASE_URL", "sqlite://"),
            "SQLALCHEMY_ENGINE_OPTIONS": {},
            "WTF_CSRF_ENABLED": False,
            "STORAGE_BACKEND": "local",
            "STORAGE_LOCAL_PATH": str(tmp_path),
        }
    )

    @app.before_request
    def forget_last_user():
        # The tests share one app context, so Flask-Login would remember the last visitor.
        g.pop("_login_user", None)

    with app.app_context():
        if db.inspect(db.engine).has_table("users"):
            pytest.exit("The test database already has tables. Use an empty one.")
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def add_user(email, role, name, **details):
    user = User(email=email, role=role)
    create_profile(user, name, **details)
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture
def people(app):
    clinic = Clinic(name="Klinik Melur")
    doctor = {"specialty": "Cardiology", "clinic": clinic, "verified": True}
    return {
        "aina": add_user("aina@example.com", "patient", "Aina Rahman", medical_history="Asthma"),
        "ben": add_user("ben@example.com", "patient", "Ben Tan"),
        "lim": add_user("lim@example.com", "provider", "Dr Lim", **doctor),
        "siva": add_user("siva@example.com", "provider", "Dr Siva", **doctor),
    }


@pytest.fixture
def client_for(app, people):
    """A browser signed in as one of the people."""

    def make(name):
        client = app.test_client()
        with client.session_transaction() as session:
            session["_user_id"] = people[name].get_id()
            session["_fresh"] = True
            session["signed_in_at"] = int(time.time())
        return client

    return make


@pytest.fixture
def free_time(people):
    """A doctor's nth free time."""

    def find(name, n=0):
        provider = people[name].provider
        return next_free_slots([provider], count=n + 1)[provider.id][n]

    return find


@pytest.fixture
def appointment(people, free_time):
    """Aina's booked appointment with Dr Lim."""
    appointment = Appointment(
        patient=people["aina"].patient,
        provider=people["lim"].provider,
        starts_at=free_time("lim"),
        reason="Chest pain",
    )
    db.session.add(appointment)
    db.session.commit()
    return appointment
