"""The symptom assistant: warning signs, the AI's answer, and what happens when it fails."""
import json

import pytest

from app.ai.assistant import DAILY_LIMIT, suggest
from app.extensions import db
from app.models import ProviderProfile

SPECIALTIES = ["Cardiology", "Dermatology", "Family medicine"]


class FakeAI:
    model = "fake"

    def __init__(self, answer):
        self.answer, self.seen = answer, []

    def complete(self, instructions, text):
        self.seen.append((instructions, text))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer if isinstance(self.answer, str) else json.dumps(self.answer)


@pytest.fixture
def ask(clinic):
    def run(text, answer=None, **kwargs):
        fake = FakeAI(answer)
        with clinic.app.test_request_context():
            clinic.app.extensions["ai_backend"] = fake
            return suggest(text, SPECIALTIES, **kwargs), fake

    return run


@pytest.mark.parametrize("text", [
    "crushing chest pain for an hour",
    "sudden chest tightness and sweating",
    "I can't breathe properly",
    "her face is drooping on one side",
    "slurred speech since this morning",
    "he had a seizure",
    "vomiting blood",
    "sakit dada sejak tadi",
    "saya sesak nafas",
    "my chest hurts when I walk",
    "pain in chest and left arm",
    "pain in my upper left chest",
    "my chest feels really tight",
    "difficulty in breathing",
    "very breathless at rest",
    "chest\n  pain since noon",
    "dada saya sakit",
    "sakit di dada",
    "tak boleh bernafas",
])
def test_emergency_signs_never_wait_for_the_ai(ask, text):
    result, fake = ask(text, RuntimeError("must not be called"))
    assert result.level == "emergency"
    assert fake.seen == []


@pytest.mark.parametrize("text", [
    "I want to kill myself", "thinking about suicide", "rasa nak bunuh diri",
    "I want to end it all", "thinking of ending my life", "I might take my own life",
    "everyone would be better off without me", "no reason to live", "saya tak nak hidup lagi",
])
def test_crisis_signs_get_support_first(ask, text):
    result, fake = ask(text, RuntimeError("must not be called"))
    assert result.level == "crisis"
    assert fake.seen == []


def test_ai_answer_is_used(ask):
    result, fake = ask(
        "itchy patches on both elbows",
        {"urgency": "routine", "specialty": "Dermatology", "reason": "Skin problems."},
        years=34,
    )
    assert (result.level, result.specialty, result.source) == ("routine", "Dermatology", "ai")
    assert "34" in fake.seen[0][1]


def test_ai_can_raise_an_emergency(ask):
    result, _ = ask("strange feeling", {"urgency": "emergency", "specialty": "Cardiology", "reason": "x"})
    assert result.level == "emergency"


def test_answer_wrapped_in_a_code_block_is_read(ask):
    result, _ = ask("itchy", '```json\n{"urgency":"soon","specialty":"Dermatology","reason":"Skin."}\n```')
    assert (result.level, result.source) == ("soon", "ai")


@pytest.mark.parametrize("answer", [
    RuntimeError("down"),
    "not json",
    {"urgency": "routine", "specialty": "Wizardry", "reason": "x"},
    {"urgency": "whatever", "specialty": "Dermatology", "reason": "x"},
    ["list"],
])
def test_bad_or_missing_answer_falls_back_to_keywords(ask, answer):
    result, _ = ask("itchy rash on my arm", answer)
    assert (result.specialty, result.source) == ("Dermatology", "keywords")


def test_identifiers_are_removed_before_sending(ask):
    _, fake = ask("rash, my IC is 900101-10-1234", RuntimeError())
    assert "900101" not in fake.seen[0][1]


def test_page_suggests_doctors(clinic):
    with clinic.app.app_context():
        provider = db.session.query(ProviderProfile).first()
        from app.models import Clinic

        provider.clinic, provider.specialty, provider.verified = Clinic(name="K"), "Dermatology", True
        name = provider.full_name
        db.session.commit()
    client = clinic.client_for("patient")
    page = client.post("/patient/assistant", data={"symptoms": "itchy rash on my arm"}).text
    assert "Dermatology" in page and name in page and "not a diagnosis" in page
    page = client.post("/patient/assistant", data={"symptoms": "severe chest pain now"}).text
    assert "999" in page and "/patient/book/" not in page


def test_daily_limit_stops_ai_but_not_emergency_advice(clinic):
    client = clinic.client_for("patient")
    for _ in range(DAILY_LIMIT):
        client.post("/patient/assistant", data={"symptoms": "a mild sore throat"})
    page = client.post("/patient/assistant", data={"symptoms": "a mild sore throat"}).text
    assert "limit" in page
    assert "999" in client.post("/patient/assistant", data={"symptoms": "severe chest pain"}).text


def test_providers_cannot_use_it(clinic):
    assert clinic.client_for("dr.a").get("/patient/assistant").status_code == 403


@pytest.mark.parametrize("text", [
    "itchy rash on my chest", "I want to take care of my skin", "sore throat and mild cough", "gatal di dada",
])
def test_ordinary_symptoms_raise_no_alarm(ask, text):
    assert ask(text, RuntimeError("AI is down"))[0].level == "routine"
