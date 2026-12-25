"""A small OpenID Connect provider that runs on this computer during the tests.

It stands in for Oracle Identity Domains or Microsoft Entra: real HTTP requests,
real signed ID tokens, and the same checks a real provider makes on the client.
"""
import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

from flask import Flask, abort, jsonify, redirect, request
from joserfc import jwt
from joserfc.jwk import RSAKey
from werkzeug.serving import make_server

CLIENT_ID = "mediconnect"
CLIENT_SECRET = "fake-secret"


class FakeIdP:
    def __init__(self):
        self.key = RSAKey.generate_key(2048, {"kid": "test-key"}, private=True)
        self.signing_key = self.key
        self.issuer = None  # set it to use a name that differs from the address
        self.claims = {}  # extra ID token claims for the next sign-in
        self.userinfo = {}  # extra claims only the userinfo endpoint returns
        self.codes = {}
        self.logout_requests = []
        self.server = make_server("127.0.0.1", 0, self._app(), threaded=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def settings(self):
        return {
            "AUTH_MODE": "oidc",
            "OIDC_DISCOVERY_URL": f"{self.url}/.well-known/openid-configuration",
            "OIDC_CLIENT_ID": CLIENT_ID,
            "OIDC_CLIENT_SECRET": CLIENT_SECRET,
        }

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def _app(self):
        app = Flask("fake_idp")

        @app.get("/.well-known/openid-configuration")
        def discovery():
            return jsonify(
                issuer=self.issuer or self.url,
                authorization_endpoint=f"{self.url}/authorize",
                token_endpoint=f"{self.url}/token",
                userinfo_endpoint=f"{self.url}/userinfo",
                jwks_uri=f"{self.url}/jwks",
                end_session_endpoint=f"{self.url}/logout",
                id_token_signing_alg_values_supported=["RS256"],
            )

        @app.get("/jwks")
        def jwks():
            return jsonify(keys=[self.key.as_dict(private=False)])

        @app.get("/authorize")
        def authorize():
            asked = request.args
            if asked["client_id"] != CLIENT_ID or asked["code_challenge_method"] != "S256":
                abort(400)
            code = secrets.token_urlsafe()
            self.codes[code] = asked.to_dict()
            answer = urlencode({"code": code, "state": asked["state"]})
            return redirect(f"{asked['redirect_uri']}?{answer}")

        @app.post("/token")
        def token():
            client = request.authorization
            asked = self.codes.pop(request.form["code"], None)
            digest = hashlib.sha256(request.form["code_verifier"].encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            if (
                not client
                or (client.username, client.password) != (CLIENT_ID, CLIENT_SECRET)
                or not asked
                or asked["code_challenge"] != challenge
                or asked["redirect_uri"] != request.form["redirect_uri"]
            ):
                return jsonify(error="invalid_grant"), 400
            now = int(time.time())
            claims = {
                "iss": self.issuer or self.url,
                "aud": CLIENT_ID,
                "sub": "user-1",
                "iat": now,
                "exp": now + 300,
                "nonce": asked["nonce"],
                **self.claims,
            }
            header = {"alg": "RS256", "kid": "test-key"}
            self.id_token = jwt.encode(header, claims, self.signing_key)
            return jsonify(
                access_token="fake-access-token",
                token_type="Bearer",
                expires_in=300,
                id_token=self.id_token,
            )

        @app.get("/userinfo")
        def userinfo():
            if request.headers.get("Authorization") != "Bearer fake-access-token":
                abort(401)
            return jsonify({"sub": self.claims.get("sub", "user-1"), **self.userinfo})

        @app.get("/logout")
        def logout():
            # As Oracle does: either no details at all, or the ID token with the return address.
            if request.args and not request.args.get("id_token_hint"):
                return "Invalid logout request.", 400
            self.logout_requests.append(request.args.to_dict())
            return "signed out"

        return app
