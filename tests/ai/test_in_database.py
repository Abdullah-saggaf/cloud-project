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
    database.gist = "Eats\nwell.\n\n"
    assert backend.complete("", NOTE).splitlines() == [
        "Sore throat for 3 days.", "Eats well.", "Likely viral.", "Allergic to penicillin.",
        "Paracetamol 500 mg as needed.", "Return in 3 days.",
        "", "Left out: 1 sentence of the note.",
    ]


def test_summary_of_a_skin_note_keeps_diagnosis_and_treatment(backend, database):
    """The note from the live site on 25 December 2026, with the sentence Oracle picked."""
    database.gist = "Skin is dry with mild redness and scratch marks, no sign of infection."
    note = (
        "28-year-old with red itchy patches on both forearms for two weeks. Started after "
        "changing laundry soap. No fever, no pain and no discharge. Allergic to penicillin "
        "(rash). Skin is dry with mild redness and scratch marks, no sign of infection. Likely "
        "contact dermatitis. Hydrocortisone 1% cream twice a day for 7 days. Stop the new soap "
        "and use a plain moisturiser daily. Return in 2 weeks if not better, sooner if the skin "
        "becomes painful or swollen."
    )
    assert backend.complete("", note).splitlines() == [
        "28-year-old with red itchy patches on both forearms for two weeks.",
        "Allergic to penicillin (rash).",
        "Skin is dry with mild redness and scratch marks, no sign of infection.",
        "Likely contact dermatitis.",
        "Hydrocortisone 1% cream twice a day for 7 days.",
        "Stop the new soap and use a plain moisturiser daily.",
        "Return in 2 weeks if not better, sooner if the skin becomes painful or swollen.",
        "", "Left out: 2 sentences of the note.",
    ]


@pytest.mark.parametrize("sentence", [
    # Amounts
    "Amoxicillin 500mg.", "Levothyroxine 50 µg.", "Betamethasone 0.1%.", "Lactulose 15 ml.",
    "Insulin glargine 10 units.", "Vitamin D 1,000 IU.", "Salbutamol 2 puffs.",
    "Chloramphenicol 1 drop.", "Loratadine one tablet.", "Cetirizine 1/2 tab.",
    "Omeprazole 2 capsules.", "Fluticasone two sprays.", "Paracetamol syrup 2 teaspoons.",
    "Oral rehydration salts 1 sachet.", "Paracetamol 2 biji.",
    # How often
    "Emollient twice a day.", "Emollient three times daily.", "Emollient 3x/day.",
    "Emollient every 6 hours.", "Emollient every night.", "Emollient 6-hourly.",
    "Emollient at bedtime.", "Emollient when needed.", "Emollient PRN.", "Emollient bd.",
    "Emollient b.d.", "Emollient TDS.", "Emollient q6h.", "Emollient 3 kali sehari.",
    # Forms, and instructions without an amount
    "Hydrocortisone cream to both arms.", "Eye drops to the left eye.", "Inhaler before sport.",
    "Continue metformin.", "Stop aspirin.", "Avoid the new soap.", "Advised rest and fluids.",
    "Sertraline for 4 weeks.", "Amoxicillin for a week.", "Lisinopril as before.",
    "Physiotherapy x 5/7.",
    # Risks
    "Occasional thoughts of self-harm.", "She is pregnant.",
    # Diagnosis
    "Likely viral.", "Suspected fracture.", "Impression: eczema.", "Dx eczema.",
    "Acute bronchitis.", "Consistent with migraine.", "Mungkin selesema.",
    # Allergies
    "Allergic to nuts.", "NKDA.", "Previous anaphylaxis.", "Alahan penisilin.",
    # What happens next
    "Return in 2 weeks.", "Follow-up on Monday.", "Come back if worse.", "Refer to a cardiologist.",
    "Go to hospital if breathless.", "Blood test next week.",
    "TCA 1/12.", "X-ray ordered.", "Datang semula minggu depan.",
])
def test_summary_never_drops(backend, database, sentence):
    assert sentence in backend.complete("", f"Seen today. {sentence} Sleeps well.")


@pytest.mark.parametrize("sentence", [
    "Sleeps well.", "Started after changing laundry soap.", "Works in an office.",
    "Vomited twice yesterday.", "Lives with 2 children.", "Pain began in April.",
])
def test_summary_can_leave_out_other_sentences(backend, database, sentence):
    assert sentence not in backend.complete("", f"Seen today. {sentence}")


@pytest.mark.parametrize("line", [
    "Amoxicillin 500 mg b.d. for 7 days.",
    "Refer to Dr. Lim for patch testing.",
])
def test_a_full_stop_in_an_abbreviation_does_not_cut_the_sentence(backend, database, line):
    assert line in backend.complete("", f"Seen today. {line}").splitlines()


def test_a_heading_stays_with_the_line_below_it(backend, database):
    summary = backend.complete("", "Seen today.\nImpression:\nEczema\nPlan:\nEmollients")
    assert summary.splitlines() == ["Seen today.", "Impression: Eczema", "Plan: Emollients"]


def test_part_of_a_sentence_picked_by_oracle_keeps_all_of_it(backend, database):
    database.gist = "Lives with Mr."  # Oracle may end a sentence at an abbreviation
    assert "Lives with Mr. Tan." in backend.complete("", "Seen today. Lives with Mr. Tan.")


def test_summary_works_when_oracle_picks_nothing(backend, database):
    assert backend.complete("", "Well today. Sleeps well.").splitlines() == [
        "Well today.", "", "Left out: 1 sentence of the note.",
    ]


def test_nothing_is_reported_when_nothing_is_left_out(backend, database):
    assert backend.complete("", "Well today.") == "Well today."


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
