"""The storage adapters. The cloud ones are tested against a small fake service."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.storage import AzureBlobStorage, LocalStorage, OciStorage, check_settings


@pytest.fixture
def bucket():
    """An HTTP server that keeps objects in a dictionary, as both clouds do."""
    objects = {}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def reply(self, status, body=b""):
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("ETag", '"1"')
            if status == 206:  # Azure's SDK downloads in ranges
                self.send_header("Content-Range", f"bytes 0-{len(body) - 1}/{len(body)}")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_PUT(self):
            objects[self.path] = self.rfile.read(int(self.headers["Content-Length"]))
            self.reply(201)

        def do_GET(self):
            if self.path in objects:
                self.reply(206 if "x-ms-range" in self.headers else 200, objects[self.path])
            else:
                self.reply(404)

        def do_DELETE(self):
            self.reply(202 if objects.pop(self.path, None) is not None else 404)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", objects
    server.shutdown()


def round_trip(storage):
    storage.save("patients/a", b"content", "application/pdf")
    assert storage.read("patients/a") == b"content"
    storage.delete("patients/a")
    storage.delete("patients/a")  # already gone is fine
    with pytest.raises(FileNotFoundError):
        storage.read("patients/a")


def test_local(tmp_path):
    round_trip(LocalStorage({"STORAGE_LOCAL_PATH": str(tmp_path)}))


def test_oracle(bucket, monkeypatch):
    import oci
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    url, objects = bucket
    key = rsa.generate_private_key(65537, 2048).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    config = {
        "user": "ocid1.user.oc1..a", "tenancy": "ocid1.tenancy.oc1..a", "region": "ap-singapore-1",
        "fingerprint": ":".join(["aa"] * 16), "key_content": key.decode(),
    }
    monkeypatch.setattr(oci.config, "from_file", lambda: config)
    storage = OciStorage({
        "OCI_AUTH": "config_file", "OCI_STORAGE_REGION": "ap-singapore-1",
        "OCI_STORAGE_NAMESPACE": "ns", "OCI_STORAGE_BUCKET": "files",
    })
    storage.client.base_client.endpoint = url
    storage.save("patients/a", b"content", "application/pdf")
    assert list(objects.values()) == [b"content"]
    round_trip(storage)


def test_azure(bucket):
    url, _ = bucket
    round_trip(AzureBlobStorage({
        "AZURE_STORAGE_ACCOUNT_URL": url, "AZURE_STORAGE_CONTAINER": "files",
        # The SDK reads the account name from a real address, but not from a local one.
        "AZURE_STORAGE_KEY": {"account_name": "test", "account_key": "a2V5"},
    }))


@pytest.mark.parametrize("config", [
    {"STORAGE_BACKEND": "floppy"},
    {"STORAGE_BACKEND": "oci"},
    {"STORAGE_BACKEND": "azure_blob"},
])
def test_wrong_settings_stop_the_app(config):
    with pytest.raises(RuntimeError):
        check_settings(config, production=False)
