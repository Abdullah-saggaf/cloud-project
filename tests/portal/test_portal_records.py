"""Notes, prescriptions and profile records."""
import datetime

from app.extensions import db
from app.models import COMPLETED, Appointment, ClinicalNote, Prescription, User


def test_note_create_update_delete(client_for, appointment):
    client = client_for("lim")
    url = f"/provider/appointments/{appointment.id}/note"
    client.post(url, data={"body": "First"})
    assert db.session.query(ClinicalNote).one().body == "First"
    page = client.post(url, data={"body": "Second"}, follow_redirects=True).text
    assert "Second" in page
    assert db.session.query(ClinicalNote).one().body == "Second"
    client.post(f"{url}/delete")
    assert db.session.query(ClinicalNote).count() == 0


def test_changing_a_note_clears_its_ai_summary(client_for, appointment):
    appointment.note = ClinicalNote(body="Old", ai_summary="Summary of old")
    db.session.commit()
    client = client_for("lim")
    url = f"/provider/appointments/{appointment.id}/note"
    client.post(url, data={"body": "Old"})
    assert db.session.query(ClinicalNote).one().ai_summary == "Summary of old"
    client.post(url, data={"body": "New"})
    assert db.session.query(ClinicalNote).one().ai_summary is None


def test_empty_note_is_refused(client_for, appointment):
    response = client_for("lim").post(
        f"/provider/appointments/{appointment.id}/note", data={"body": " "}
    )
    assert response.status_code == 400
    assert "Write the note first." in response.text


def test_prescription_create_update_delete(client_for, appointment):
    client = client_for("lim")
    client.post(
        f"/provider/appointments/{appointment.id}/prescriptions",
        data={"medicine": "Aspirin", "dosage": "100 mg"},
    )
    prescription = db.session.query(Prescription).one()
    url = f"/provider/prescriptions/{prescription.id}"
    assert "Aspirin" in client.get(url).text
    client.post(url, data={"medicine": "Aspirin", "dosage": "75 mg", "instructions": "With food"})
    db.session.refresh(prescription)
    assert (prescription.dosage, prescription.instructions) == ("75 mg", "With food")
    client.post(f"{url}/delete")
    assert db.session.query(Prescription).count() == 0


def test_patient_reads_records_only_after_completion(client_for, appointment):
    appointment.note = ClinicalNote(body="Stable angina", ai_summary="AI DRAFT")
    appointment.prescriptions = [Prescription(medicine="Aspirin", dosage="100 mg")]
    db.session.commit()
    client = client_for("aina")
    pages = ["/patient/records", f"/patient/appointments/{appointment.id}"]
    assert not any("Stable angina" in client.get(p).text for p in pages)

    appointment.status = COMPLETED
    db.session.commit()
    for path in pages:
        page = client.get(path).text
        assert "Stable angina" in page and "Aspirin" in page
        assert "AI DRAFT" not in page


def test_note_text_is_escaped(client_for, appointment):
    appointment.note = ClinicalNote(body="<script>alert(1)</script>")
    appointment.status = COMPLETED
    db.session.commit()
    assert "<script>alert" not in client_for("aina").get("/patient/records").text


def test_patient_updates_profile(client_for, people):
    client_for("aina").post(
        "/patient/profile",
        data={"full_name": "Aina R", "date_of_birth": "1990-02-03", "medical_history": "None"},
    )
    profile = people["aina"].patient
    db.session.refresh(profile)
    assert (profile.full_name, profile.phone) == ("Aina R", None)
    assert profile.date_of_birth == datetime.date(1990, 2, 3)


def test_future_birth_date_is_refused(client_for, people):
    response = client_for("aina").post(
        "/patient/profile", data={"full_name": "Aina", "date_of_birth": "2999-01-01"}
    )
    assert "Enter a date in the past." in response.text


def test_patient_deletes_account_and_records(client_for, appointment):
    client = client_for("aina")
    assert client.get("/patient/profile/delete").status_code == 200
    assert db.session.query(User).count() == 4
    client.post("/patient/profile/delete")
    assert db.session.query(User).filter_by(email="aina@example.com").count() == 0
    assert db.session.query(Appointment).count() == 0
    assert client.get("/patient/").status_code == 302


def test_changing_clinic_needs_a_new_check(client_for, people):
    """A new clinic or specialty has to be checked again before patients can book."""
    client = client_for("lim")
    data = {"full_name": "Dr Lim", "specialty": "Cardiology", "clinic_name": "klinik melur", "bio": "Hello"}
    client.post("/provider/profile", data=data)
    profile = people["lim"].provider
    db.session.refresh(profile)
    assert profile.verified and profile.bio == "Hello"
    client.post("/provider/profile", data={**data, "clinic_name": "Klinik Lain"})
    db.session.refresh(profile)
    assert not profile.verified


def test_provider_updates_profile(client_for, people):
    client_for("lim").post(
        "/provider/profile",
        data={"full_name": "Dr Lim", "specialty": "Paediatrics", "clinic_name": "Klinik Baru"},
    )
    profile = people["lim"].provider
    db.session.refresh(profile)
    assert (profile.specialty, profile.clinic_name) == ("Paediatrics", "Klinik Baru")


def test_provider_with_patients_cannot_delete_account(client_for, people, appointment):
    client_for("lim").post("/provider/profile/delete")
    assert db.session.query(User).filter_by(email="lim@example.com").count() == 1
    client_for("siva").post("/provider/profile/delete")
    assert db.session.query(User).filter_by(email="siva@example.com").count() == 0


def test_provider_reads_patient_history(client_for, people, appointment):
    client = client_for("lim")
    assert "Aina Rahman" in client.get("/provider/patients").text
    assert "Asthma" in client.get(f"/provider/patients/{people['aina'].patient.id}").text
