"""Uploading, reading and deleting medical files."""
import io
import os

import pytest

from app.extensions import db
from app.models import CANCELLED, StoredFile

PDF = b"%PDF-1.7 test file"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def upload(client, patient, content=PDF, name="scan.pdf", title="Chest scan"):
    return client.post(
        f"/files/patients/{patient.id}",
        data={"file": (io.BytesIO(content), name), "title": title},
    )


@pytest.fixture
def aina(people):
    return people["aina"].patient


def on_disk(app):
    return [f for _, _, files in os.walk(app.config["STORAGE_LOCAL_PATH"]) for f in files]


def test_patient_uploads_and_reads(app, client_for, aina):
    client = client_for("aina")
    upload(client, aina)
    saved = db.session.query(StoredFile).one()
    assert (saved.title, saved.content_type, saved.size) == ("Chest scan", "application/pdf", len(PDF))
    response = client.get(f"/files/{saved.id}")
    assert response.data == PDF
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert "sandbox" in response.headers["Content-Security-Policy"]
    assert "Chest scan" in client.get("/patient/records").text


def test_images_open_in_the_browser(client_for, aina):
    client = client_for("aina")
    upload(client, aina, PNG, "rash.png")
    response = client.get(f"/files/{db.session.query(StoredFile).one().id}")
    assert response.content_type == "image/png"
    assert response.headers["Content-Disposition"].startswith("inline")


@pytest.mark.parametrize("content", [b"<html><script>alert(1)</script>", b"", b"MZ program"])
def test_other_file_types_are_refused_whatever_their_name(app, client_for, aina, content):
    upload(client_for("aina"), aina, content, "scan.pdf")
    assert db.session.query(StoredFile).count() == 0
    assert on_disk(app) == []


def test_too_large_file_is_refused(client_for, aina):
    response = upload(client_for("aina"), aina, PDF + b"0" * (10 * 1024 * 1024 + 1))
    assert response.status_code in (302, 413)
    assert db.session.query(StoredFile).count() == 0
    assert upload(client_for("aina"), aina, PDF + b"0" * (12 * 1024 * 1024)).status_code == 413


def test_only_the_patient_and_their_doctor_can_open_a_file(app, client_for, aina, appointment):
    upload(client_for("aina"), aina)
    url = f"/files/{db.session.query(StoredFile).one().id}"
    assert client_for("lim").get(url).status_code == 200
    assert "Chest scan" in client_for("lim").get(f"/provider/patients/{aina.id}").text
    for name in ("ben", "siva"):
        assert client_for(name).get(url).status_code == 404
        assert client_for(name).post(f"{url}/delete").status_code == 404
        assert upload(client_for(name), aina).status_code == 404
    assert "/login" in app.test_client().get(url).location
    appointment.status = CANCELLED
    db.session.commit()
    assert client_for("lim").get(url).status_code == 404


def test_only_the_uploader_can_delete(app, client_for, aina, appointment):
    upload(client_for("lim"), aina, title="Blood test")
    url = f"/files/{db.session.query(StoredFile).one().id}/delete"
    assert client_for("aina").post(url).status_code == 403
    assert len(on_disk(app)) == 1
    client_for("lim").post(url)
    assert db.session.query(StoredFile).count() == 0
    assert on_disk(app) == []


def test_deleting_the_account_deletes_the_files(app, client_for, aina):
    client = client_for("aina")
    upload(client, aina)
    client.post("/patient/profile/delete")
    assert db.session.query(StoredFile).count() == 0
    assert on_disk(app) == []


def test_doctor_who_uploaded_can_still_delete_their_account(client_for, aina, appointment):
    upload(client_for("lim"), aina)
    appointment.status = CANCELLED
    db.session.commit()
    client_for("lim").post("/provider/profile/delete")
    assert db.session.query(StoredFile).one().uploaded_by is None
