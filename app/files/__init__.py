"""Medical files: upload, open and delete.

A patient's files can be seen by that patient, and by providers who have a
booked or completed appointment with them.
"""
import io
import uuid
from pathlib import PurePath

from flask import Blueprint, abort, current_app, flash, redirect, request, send_file, url_for

from ..auth import current_user, roles_required
from ..extensions import db
from ..models import PATIENT, StoredFile
from ..provider import get_own_patient
from ..storage import delete_contents, get_storage

bp = Blueprint("files", __name__, url_prefix="/files")

MAX_SIZE = 10 * 1024 * 1024
MAX_FILES = 100  # for one patient

# The first bytes of each allowed type. A file's name proves nothing about its content.
SIGNATURES = {
    b"%PDF-": "application/pdf",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
}


@bp.before_request
@roles_required("patient", "provider")
def signed_in_only():
    """Runs before every page in this file."""


def get_patient(patient_id):
    if current_user.role != PATIENT:
        return get_own_patient(patient_id)
    if current_user.patient.id != patient_id:
        abort(404)
    return current_user.patient


def get_file(file_id):
    file = db.get_or_404(StoredFile, file_id)
    get_patient(file.patient_id)
    return file


def back_to(patient):
    if current_user.role == PATIENT:
        return redirect(url_for("patient.records"))
    return redirect(url_for("provider.patient", patient_id=patient.id))


@bp.post("/patients/<int:patient_id>")
def upload(patient_id):
    patient = get_patient(patient_id)
    sent = request.files.get("file")
    content = sent.read(MAX_SIZE + 1) if sent else b""
    content_type = next((t for start, t in SIGNATURES.items() if content.startswith(start)), None)

    problem = None
    if not content:
        problem = "Choose a file first."
    elif not content_type:
        problem = "Only PDF, JPEG and PNG files can be added."
    elif len(content) > MAX_SIZE:
        problem = "The file is larger than 10 MB."
    elif len(patient.files) >= MAX_FILES:
        problem = f"A record can hold {MAX_FILES} files. Delete one first."
    if problem:
        flash(problem, "error")
        return back_to(patient)

    filename = tidy(PurePath((sent.filename or "file").replace("\\", "/")).name, 150)
    file = StoredFile(
        patient=patient,
        uploaded_by=current_user._get_current_object(),
        title=tidy(request.form.get("title", ""), 120) or tidy(filename, 120),
        filename=filename,
        content_type=content_type,
        size=len(content),
        # A random name, so the bucket's listing says nothing about the patient.
        storage_key=f"patients/{uuid.uuid4()}",
    )
    try:
        get_storage().save(file.storage_key, content, content_type)
    except Exception as error:  # each SDK has its own error types
        db.session.rollback()
        current_app.logger.error("Could not save a file: %s", type(error).__name__)
        flash("The file could not be saved. Please try again in a few minutes.", "error")
        return back_to(patient)
    db.session.add(file)
    try:
        db.session.commit()
    except Exception:
        delete_contents([file.storage_key])
        raise
    flash("File added.", "success")
    return back_to(patient)


@bp.get("/<int:file_id>")
def download(file_id):
    file = get_file(file_id)
    try:
        content = get_storage().read(file.storage_key)
    except FileNotFoundError:
        abort(404)
    response = send_file(
        io.BytesIO(content),
        mimetype=file.content_type,
        as_attachment=not file.content_type.startswith("image/"),
        download_name=file.filename,
    )
    # If a file ever contained a script, the browser would not run it.
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@bp.post("/<int:file_id>/delete")
def delete(file_id):
    file = get_file(file_id)
    if file.uploaded_by_id != current_user.id:
        abort(403)
    patient, key = file.patient, file.storage_key
    db.session.delete(file)
    db.session.commit()
    delete_contents([key])
    flash("File deleted.", "success")
    return back_to(patient)


def tidy(text, length):
    return "".join(c for c in text if c.isprintable()).strip()[:length]
