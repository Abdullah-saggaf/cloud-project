import logging

import pytest

from app.ai import NoteInputError, SummaryError, summarize_note


class FakeBackend:
    model = "fake-model"

    def __init__(self, reply="A summary.", error=None):
        self.reply, self.error, self.calls = reply, error, []

    def complete(self, instructions, note):
        self.calls.append((instructions, note))
        if self.error:
            raise self.error
        return self.reply


@pytest.fixture
def use_backend(make_app):
    def install(backend):
        app = make_app()
        app.extensions["ai_backend"] = backend
        return app

    return install


def test_default_backend_is_mock_and_says_no_ai_was_used(make_app):
    with make_app(AI_BACKEND="").app_context():
        result = summarize_note("Cough for 2 days. Chest clear.")
    assert result.model == "mock"
    assert result.latency_ms >= 0
    assert "no AI" in result.summary
    assert "Cough for 2 days." in result.summary


def test_result_carries_the_backend_reply_and_model(use_backend):
    with use_backend(FakeBackend("  Viral illness.\n")).app_context():
        result = summarize_note("Fever.")
    assert (result.summary, result.model) == ("Viral illness.", "fake-model")


@pytest.mark.parametrize("text", ["", "  \n ", None])
def test_empty_note_is_refused_without_calling_the_model(use_backend, text):
    backend = FakeBackend()
    with use_backend(backend).app_context(), pytest.raises(NoteInputError):
        summarize_note(text)
    assert backend.calls == []


def test_overlong_note_is_refused_not_cut_short(use_backend):
    backend = FakeBackend()
    with use_backend(backend).app_context(), pytest.raises(NoteInputError, match="12,000"):
        summarize_note("x" * 12_001)
    assert backend.calls == []


def test_identifiers_are_removed_but_clinical_numbers_stay(use_backend):
    backend = FakeBackend()
    with use_backend(backend).app_context():
        summarize_note(
            "IC 900101-14-5678 (850505105432, 850505 10 5432), home 03-1234 5678, tel 012-345 6789 or +60123456789, mail a.b@example.com. "
            "BP 120/80, HR 72, amoxicillin 500 mg, seen 2026-12-24."
        )
    sent = backend.calls[0][1]
    for private in ("900101", "850505", "1234", "5678", "6789", "example.com"):
        assert private not in sent
    for clinical in ("120/80", "HR 72", "500 mg", "2026-12-24"):
        assert clinical in sent


def test_provider_failure_becomes_a_safe_error_and_the_note_is_not_logged(use_backend, caplog):
    failure = RuntimeError("boom: patient has a secret illness")
    with use_backend(FakeBackend(error=failure)).app_context(), caplog.at_level(logging.DEBUG):
        with pytest.raises(SummaryError) as caught:
            summarize_note("secret illness")
    assert "secret" not in str(caught.value)
    assert "RuntimeError" in caplog.text
    assert "secret" not in caplog.text


def test_blank_reply_is_an_error(use_backend):
    with use_backend(FakeBackend(" ")).app_context(), pytest.raises(SummaryError):
        summarize_note("Fever.")


def test_unknown_backend_stops_startup(make_app):
    with pytest.raises(ValueError, match="AI_BACKEND"):
        make_app(AI_BACKEND="oracle")


def test_missing_cloud_settings_are_named_at_startup(make_app):
    with pytest.raises(ValueError, match="OCI_COMPARTMENT_ID"):
        make_app(AI_BACKEND="oci", OCI_COMPARTMENT_ID="", OCI_GENAI_REGION="ap-singapore-1", OCI_GENAI_MODEL="m")


def test_check_command_prints_a_sample_result(make_app):
    result = make_app().test_cli_runner().invoke(args=["ai", "check"])
    assert result.exit_code == 0
    assert "Model:   mock" in result.output
    assert "Latency:" in result.output


def test_check_command_shows_the_real_cause_of_a_failure(use_backend):
    app = use_backend(FakeBackend(error=RuntimeError("401 bad key")))
    result = app.test_cli_runner().invoke(args=["ai", "check"])
    assert result.exit_code != 0
    assert "401 bad key" in result.output
