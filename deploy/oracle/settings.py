"""Asks for the app's settings and writes them to ~/mediconnect.env, in Cloud Shell.

    python3 deploy/oracle/settings.py

Run it again to change a value: press Enter to keep the others as they are.
"""
import getpass
import os
import re
import secrets
import subprocess
from pathlib import Path
from urllib.parse import quote, urlsplit

TEMPLATE = Path(__file__).with_name("settings.env")
TARGET = Path.home() / "mediconnect.env"
DATABASE_USER = "mediconnect"


def ask(question, saved, clean, hidden=False):
    """Ask until the answer is usable. Enter keeps the saved value."""
    keep = " (Enter keeps the saved one)" if saved else ""
    while True:
        answer = (getpass.getpass if hidden else input)(f"\n{question}{keep}\n> ").strip()
        if not answer and saved:
            return saved
        try:
            value = clean(answer)
        except ValueError as problem:
            print(f"  {problem}")
            continue
        if hidden:
            print(f"  Got {len(answer)} characters.")
        return value


def database_url(password):
    if not password:
        raise ValueError("The password is empty.")
    # Characters such as @ or # would otherwise end the password too early.
    return f"oracle+oracledb://{DATABASE_USER}:{quote(password, safe='')}@adb"


def connection_string(text):
    text = text.strip("\"'")
    if not text.startswith("(") or text.count("(") != text.count(")") or "service_name" not in text:
        raise ValueError("Copy the whole TLS connection string, from (description= to the last bracket.")
    if "1522" in text:
        raise ValueError("This is the Mutual TLS string. Set TLS authentication to TLS and copy again.")
    return text


def discovery_url(text):
    address = urlsplit(text if "://" in text else f"https://{text}")
    if not (address.hostname or "").endswith(".identity.oraclecloud.com"):
        raise ValueError("The domain URL looks like https://idcs-....identity.oraclecloud.com")
    return f"https://{address.hostname}/.well-known/openid-configuration"


def one_word(text):
    if not re.fullmatch(r"[\w.-]{8,}", text):
        raise ValueError("That does not look complete. It has no spaces or quotes.")
    return text


def namespace():
    command = ["oci", "os", "ns", "get", "--query", "data", "--raw-output"]
    try:
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def read(path):
    lines = path.read_text().splitlines() if path.exists() else []
    pairs = [line.split("=", 1) for line in lines if "=" in line and not line.startswith("#")]
    return {name: value for name, value in pairs if "CHANGE_ME" not in value}


def main():
    saved = read(TARGET)
    answers = {
        "SECRET_KEY": saved.get("SECRET_KEY") or secrets.token_hex(32),
        "DATABASE_URL": ask(
            "The password you gave mediconnect in part 1 of database.sql. It stays hidden while you paste.",
            saved.get("DATABASE_URL"), database_url, hidden=True),
        "DATABASE_DSN": ask(
            "The database's TLS connection string: Database connection, TLS authentication: TLS, the name ending in _tp",
            saved.get("DATABASE_DSN"), connection_string),
        "OCI_STORAGE_NAMESPACE": namespace() or ask(
            "The Object Storage namespace, from the bucket's page",
            saved.get("OCI_STORAGE_NAMESPACE"), one_word),
        "OIDC_DISCOVERY_URL": ask(
            "The domain URL of mediconnect-users", saved.get("OIDC_DISCOVERY_URL"), discovery_url),
        "OIDC_CLIENT_ID": ask(
            "The client ID of the MediConnect application", saved.get("OIDC_CLIENT_ID"), one_word),
        "OIDC_CLIENT_SECRET": ask(
            "The client secret. It stays hidden while you paste.",
            saved.get("OIDC_CLIENT_SECRET"), one_word, hidden=True),
    }
    lines = []
    for line in TEMPLATE.read_text().splitlines():
        name = line.partition("=")[0]
        lines.append(f"{name}={answers[name]}" if name in answers else line)

    # The file holds passwords, so only its owner may read it.
    TARGET.unlink(missing_ok=True)
    with os.fdopen(os.open(TARGET, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write("\n".join(lines) + "\n")
    print(f"\nSaved to {TARGET}. Next: bash deploy/oracle/vm.sh IP_ADDRESS setup")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped. Nothing was saved.")
