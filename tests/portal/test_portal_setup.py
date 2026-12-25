"""Settings, database commands and the made-up data."""
import pytest

from app import create_app
from app.extensions import db
from app.models import Appointment, ClinicalNote, Prescription, ProviderProfile, StoredFile, User


@pytest.mark.parametrize("missing", ["SECRET_KEY", "DATABASE_URL", "STORAGE_BACKEND", "AZURE_STORAGE_CONTAINER"])
def test_production_needs_its_settings(monkeypatch, missing):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "x")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("STORAGE_BACKEND", "azure_blob")
    monkeypatch.setenv("AZURE_STORAGE_ACCOUNT_URL", "https://x.example")
    monkeypatch.setenv("AZURE_STORAGE_CONTAINER", "files")
    monkeypatch.setenv(missing, "")
    with pytest.raises(RuntimeError, match=missing):
        create_app()


def test_seed_adds_made_up_data_once(app):
    run = app.test_cli_runner().invoke
    first = run(args=["seed", "--password", "a-demo-password"])
    assert first.exit_code == 0, first.output
    counts = [db.session.query(m).count() for m in (User, Appointment, ClinicalNote, Prescription, StoredFile)]
    assert all(counts)
    again = run(args=["seed", "--password", "a-demo-password"])
    assert again.exit_code != 0
    assert db.session.query(User).count() == counts[0]


def test_verify_provider_command(app, people):
    people["siva"].provider.verified = False
    db.session.commit()
    run = app.test_cli_runner().invoke
    assert run(args=["verify-provider", " Siva@Example.com"]).exit_code == 0
    assert db.session.get(ProviderProfile, people["siva"].provider.id).verified
    missing = run(args=["verify-provider", "aina@example.com"])
    assert missing.exit_code != 0 and "first signs in" in missing.output


def test_oracle_connection_string_reaches_the_driver(monkeypatch):
    import oracledb

    seen = {}

    def fake_connect(*args, **kwargs):
        seen.update(kwargs)
        raise oracledb.OperationalError("stop here")

    monkeypatch.setenv("DATABASE_URL", "oracle+oracledb://app:secret@adb")
    monkeypatch.setenv("DATABASE_DSN", "(description=(address=(protocol=tcps)))")
    monkeypatch.setattr(oracledb, "connect", fake_connect)
    with create_app().app_context(), pytest.raises(Exception, match="stop here"):
        db.session.execute(db.select(User.id))
    assert seen["dsn"] == "(description=(address=(protocol=tcps)))"
    assert seen["user"] == "app"
