"""AI inside the Oracle database. These run against a stand-in; see MODULE.md for the real check."""
import types

import pytest

from app.ai import in_database
from app.ai.assistant import suggest

SPECIALTIES = ["Cardiology", "Dermatology", "Family medicine"]
NOTE = (
    "Sore throat for 3 days. Eats well. Sleeps well. Likely viral.\n"
    "Allergic to penicillin. Paracetamol 500 mg as needed. Return in 3 days."
)


@pytest.fixture
def database(monkeypatch):
    """Oracle's answer to the summary call can be set as `gist`."""
    fake = types.SimpleNamespace(gist="")

    class Cursor:
        __enter__ = lambda self: self
        __exit__ = lambda self, *error: None
        var = lambda self, kind: types.SimpleNamespace(
            getvalue=lambda: types.SimpleNamespace(read=lambda: fake.gist) if fake.gist else None)
        execute = lambda self, sql, **values: None

    class Connection:
        __enter__ = lambda self: self
        __exit__ = lambda self, *error: None
        connection = types.SimpleNamespace(cursor=Cursor)

    engine = types.SimpleNamespace(connect=Connection)
    monkeypatch.setattr(in_database, "db", types.SimpleNamespace(engine=engine))
    return fake


@pytest.fixture
def backend():
    return in_database.InDatabaseBackend({"SQLALCHEMY_DATABASE_URI": "oracle+oracledb://u:p@adb"})


def test_summary_keeps_reason_allergy_dose_and_follow_up(backend, database):
    database.gist = "Likely\nviral.\n\n"
    assert backend.complete("", NOTE).splitlines() == [
        "Sore throat for 3 days.", "Likely viral.", "Allergic to penicillin.",
        "Paracetamol 500 mg as needed.", "Return in 3 days.",
    ]


def test_summary_works_when_oracle_picks_nothing(backend, database):
    assert backend.complete("", "Well today. No plan.") == "Well today."


def test_needs_an_oracle_database(make_app):
    app = make_app(AI_BACKEND="oracle_database")
    with app.app_context(), pytest.raises(ValueError, match="Oracle"):
        in_database.InDatabaseBackend(app.config)


@pytest.mark.parametrize("answer, source, specialty", [
    (("Cardiology", 0.6), "ai", "Cardiology"),
    (("Cardiology", 0.2), "keywords", "Dermatology"),
    (("Neurology", 0.9), "keywords", "Dermatology"),
])
def test_symptom_check_trusts_only_a_sure_and_known_answer(clinic, answer, source, specialty):
    fake = types.SimpleNamespace(model="fake", suggest_specialty=lambda text: answer)
    with clinic.app.test_request_context():
        clinic.app.extensions["ai_backend"] = fake
        result = suggest("an itchy rash", SPECIALTIES)
    assert (result.source, result.specialty) == (source, specialty)


def test_every_specialty_has_the_same_number_of_examples():
    names = [specialty for specialty, _ in in_database.read_examples()]
    assert {names.count(name) for name in names} == {16}
    assert len(set(names)) == 5
