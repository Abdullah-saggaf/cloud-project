"""The cloud backends, run with the real SDKs against a local fake server.

This proves the requests are well formed. It does not prove a live account works;
`flask --app app ai check` does that.
"""

import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.ai import SummaryError, summarize_note
from app.ai.backends import get_backend

PROFILE = "ocid1.generativeairoutingprofile.oc1.ap-singapore-1.exampleuniqueid"


@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.requests.append((self.path, self.headers, body))
            data = json.dumps(self.server.reply).encode()
            self.send_response(self.server.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    httpd.requests, httpd.status, httpd.reply = [], 200, {}
    httpd.url = f"http://127.0.0.1:{httpd.server_port}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


# --- Oracle ---------------------------------------------------------------

def oci_reply(text="Viral illness.", finish_reason="stop"):
    return {
        "modelId": "openai.gpt-oss-120b",
        "modelVersion": "1",
        "chatResponse": {
            "apiFormat": "GENERIC",
            "choices": [{
                "index": 0,
                "finishReason": finish_reason,
                "message": {"role": "ASSISTANT", "content": [{"type": "TEXT", "text": text}]},
            }],
        },
    }


@pytest.fixture
def private_key():
    pytest.importorskip("oci")
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def oci_app(make_app, server, private_key, tmp_path, monkeypatch):
    (tmp_path / "key.pem").write_text(private_key)
    (tmp_path / "config").write_text(
        "[DEFAULT]\nuser=ocid1.user.oc1..example\ntenancy=ocid1.tenancy.oc1..example\n"
        f"fingerprint={':'.join(['aa'] * 16)}\nregion=us-ashburn-1\nkey_file={tmp_path}/key.pem\n"
    )
    monkeypatch.setenv("OCI_CONFIG_FILE", str(tmp_path / "config"))

    def build(model, auth="config_file"):
        app = make_app(
            AI_BACKEND="oci",
            OCI_AUTH=auth,
            OCI_GENAI_REGION="ap-singapore-1",
            OCI_COMPARTMENT_ID="ocid1.compartment.oc1..example",
            OCI_GENAI_MODEL=model,
        )
        base_client = get_backend(app).client.base_client
        assert "ap-singapore-1" in base_client.endpoint
        base_client.endpoint = server.url
        return app

    return build


def test_oci_on_a_container_instance_needs_no_stored_key(oci_app, server, private_key, monkeypatch):
    # Oracle sets these variables inside a container instance.
    claims = base64.urlsafe_b64encode(json.dumps({"exp": int(time.time()) + 3600}).encode())
    token = f"e30.{claims.decode().rstrip('=')}.c2ln"
    monkeypatch.setenv("OCI_RESOURCE_PRINCIPAL_VERSION", "2.2")
    monkeypatch.setenv("OCI_RESOURCE_PRINCIPAL_RPST", token)
    monkeypatch.setenv("OCI_RESOURCE_PRINCIPAL_PRIVATE_PEM", private_key)
    monkeypatch.setenv("OCI_RESOURCE_PRINCIPAL_REGION", "ap-singapore-1")
    server.reply = oci_reply()
    with oci_app("m", auth="").app_context():
        assert summarize_note("Fever.").summary == "Viral illness."
    assert token in server.requests[0][1]["authorization"]


@pytest.mark.parametrize("model", ["openai.gpt-oss-120b", PROFILE, f"{PROFILE}/openai.gpt-oss-120b"])
def test_oci_request_accepts_a_model_name_or_a_routing_profile(oci_app, server, model):
    server.reply = oci_reply()
    with oci_app(model).app_context():
        result = summarize_note("Fever.")
    path, headers, body = server.requests[0]
    assert path.endswith("/actions/chat")
    assert headers["authorization"].startswith("Signature")
    assert body["compartmentId"] == "ocid1.compartment.oc1..example"
    assert body["servingMode"] == {"servingType": "ON_DEMAND", "modelId": model}
    assert body["chatRequest"]["apiFormat"] == "GENERIC"
    assert [m["role"] for m in body["chatRequest"]["messages"]] == ["SYSTEM", "USER"]
    assert "Fever." in body["chatRequest"]["messages"][1]["content"][0]["text"]
    assert result.summary == "Viral illness."
    assert result.model == model


def test_oci_answer_cut_off_by_the_token_limit_is_an_error(oci_app, server):
    server.reply = oci_reply("Take paracetamol 5", finish_reason="length")
    with oci_app("m").app_context(), pytest.raises(SummaryError):
        summarize_note("Fever.")


def test_oci_failure_is_not_retried_for_minutes(oci_app, server):
    server.status, server.reply = 500, {"code": "InternalError", "message": "x"}
    with oci_app("m").app_context(), pytest.raises(SummaryError):
        summarize_note("Fever.")
    assert len(server.requests) == 1


# --- Azure ----------------------------------------------------------------

def azure_reply(text="Viral illness.", status="completed"):
    return {
        "id": "resp_1", "object": "response", "created_at": 0, "model": "gpt",
        "status": status, "parallel_tool_calls": False, "tool_choice": "auto", "tools": [],
        "output": [{
            "id": "msg_1", "type": "message", "role": "assistant", "status": status,
            "content": [{"type": "output_text", "text": text, "annotations": []}],
        }],
    }


@pytest.fixture
def azure_app(make_app, server):
    pytest.importorskip("openai")
    return make_app(
        AI_BACKEND="azure_openai",
        AZURE_OPENAI_ENDPOINT=server.url + "/",
        AZURE_OPENAI_API_KEY="test-key",
        AZURE_OPENAI_DEPLOYMENT="notes-model",
    )


def test_azure_request_uses_the_v1_api_and_stores_nothing(azure_app, server):
    server.reply = azure_reply()
    with azure_app.app_context():
        result = summarize_note("Fever.")
    path, headers, body = server.requests[0]
    assert path == "/openai/v1/responses"
    assert headers["Authorization"] == "Bearer test-key"
    assert body["model"] == "notes-model"
    assert body["store"] is False
    assert "Fever." in body["input"]
    assert (result.summary, result.model) == ("Viral illness.", "notes-model")


def test_azure_incomplete_answer_is_an_error(azure_app, server):
    server.reply = azure_reply("Take paracetamol 5", status="incomplete")
    with azure_app.app_context(), pytest.raises(SummaryError):
        summarize_note("Fever.")


def test_azure_failure_is_not_retried(azure_app, server):
    server.status, server.reply = 500, {"error": {"message": "x"}}
    with azure_app.app_context(), pytest.raises(SummaryError):
        summarize_note("Fever.")
    assert len(server.requests) == 1
