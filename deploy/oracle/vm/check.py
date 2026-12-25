"""Tests each Oracle service from inside the app's container. Started by "vm.sh IP_ADDRESS check"."""
import os
import re
import signal
import sys

import requests
from flask import current_app
from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.storage import get_storage

SECONDS_PER_CHECK = 40


def database():
    # ORA-01017 wrong password, ORA-12506 or ORA-12529 not on the access list.
    version = db.session.scalar(text("select max(version_full) from product_component_version"))
    return f"version {version}"


def sign_in():
    config = current_app.config
    provider = requests.get(config["OIDC_DISCOVERY_URL"], timeout=10)
    provider.raise_for_status()
    provider = provider.json()
    if provider["issuer"] != config.get("OIDC_ISSUER"):
        raise ValueError(f"OIDC_ISSUER must be {provider['issuer']}")
    keys = requests.get(provider["jwks_uri"], timeout=10)
    if not keys.ok or not keys.json().get("keys"):
        raise ValueError("The signing certificate is not public")
    # A made-up code: a right client is told that the code is wrong, a wrong client is refused.
    answer = requests.post(
        provider["token_endpoint"],
        data={"grant_type": "authorization_code", "code": "check", "redirect_uri": "https://localhost/"},
        auth=(config["OIDC_CLIENT_ID"], config["OIDC_CLIENT_SECRET"]),
        timeout=10,
    )
    if "invalid_client" in answer.text or "unauthorized_client" in answer.text:
        raise ValueError(f"The client was refused: {answer.text[:200]}")
    return "signing certificate and client accepted"


def storage():
    files = get_storage()
    files.save("check.txt", b"check", "text/plain")
    if files.read("check.txt") != b"check":
        raise ValueError("The file came back different")
    files.delete("check.txt")
    return "a file was saved, read and deleted"


CHECKS = [
    (database, "Compare the password and the connection string, and check that this machine's public "
               "address is on the database's access list."),
    (sign_in, "In mediconnect-users: Settings, Domain settings, turn on Configure client access. In the "
              "application: Activate it, set Client IP address to Anywhere, and compare the ID and secret."),
    (storage, "Compare the dynamic group's rule and the policy with policies.txt, and the bucket's name. "
              "A new policy or group can take some minutes to work."),
]


def too_slow(signum, frame):
    raise TimeoutError(f"No answer after {SECONDS_PER_CHECK} seconds")


def main():
    # Oracle's connection string asks for 20 retries, which would hide the real error.
    os.environ["DATABASE_DSN"] = re.sub(r"retry_count=\d+", "retry_count=0", os.environ["DATABASE_DSN"])
    signal.signal(signal.SIGALRM, too_slow)
    failed = 0
    with create_app().app_context():
        for check, advice in CHECKS:
            name = check.__name__.replace("_", "-")
            signal.alarm(SECONDS_PER_CHECK)
            try:
                print(f"OK      {name}: {check()}")
            except Exception as error:  # every kind of failure gets the same advice
                failed += 1
                reason = " ".join(str(getattr(error, "orig", None) or getattr(error, "message", None) or error).split())[:300]
                print(f"FAILED  {name}: {type(error).__name__}: {reason}\n        {advice}")
            finally:
                signal.alarm(0)
    sys.exit(1 if failed else 0)


main()
