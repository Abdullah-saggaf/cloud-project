"""The video room: who can enter, and passing messages between the two browsers."""
import pytest

from app.extensions import db
from app.models import CallSignal


def send(client, appointment, kind, sender="browser-1", **data):
    return client.post(
        f"/consultation/{appointment.id}/signals",
        json={"sender": sender, "data": {"type": kind, **data}},
    )


def test_both_people_can_open_the_room(client_for, appointment):
    url = f"/consultation/{appointment.id}"
    page = client_for("aina").get(url).text
    assert "Dr Lim" in page and "Asthma" not in page
    page = client_for("lim").get(url).text
    assert "Aina Rahman" in page and "Asthma" in page


@pytest.mark.parametrize("name", ["ben", "siva"])
def test_nobody_else_can_enter(client_for, appointment, name):
    client = client_for(name)
    url = f"/consultation/{appointment.id}"
    assert client.get(url).status_code == 404
    assert client.get(f"{url}/signals").status_code == 404
    assert send(client, appointment, "hello").status_code == 404


def test_signed_out_visitors_sign_in_first(app, appointment):
    assert "/login" in app.test_client().get(f"/consultation/{appointment.id}").location


def test_room_is_closed_unless_booked(client_for, appointment):
    appointment.status = "completed"
    db.session.commit()
    assert client_for("aina").get(f"/consultation/{appointment.id}").status_code == 302
    assert send(client_for("aina"), appointment, "hello").status_code == 409


def test_each_side_reads_only_the_other_sides_messages(client_for, appointment):
    patient, doctor = client_for("aina"), client_for("lim")
    start = send(doctor, appointment, "hello", "doc").json["after"]
    send(patient, appointment, "hello", "pat")
    url = f"/consultation/{appointment.id}/signals"
    [message] = doctor.get(f"{url}?after={start}").json
    assert (message["sender"], message["data"]) == ("pat", {"type": "hello"})
    assert doctor.get(f"{url}?after={message['id']}").json == []
    assert [m["sender"] for m in patient.get(url).json] == ["doc"]


def test_joining_again_clears_that_sides_old_messages(client_for, appointment):
    patient = client_for("aina")
    for kind in ("hello", "candidate", "hello"):
        send(patient, appointment, kind)
    assert db.session.query(CallSignal).count() == 1


def test_joining_again_is_noticed_by_the_other_side(client_for, appointment):
    """New messages must always get a higher number, even after old ones are removed."""
    patient, doctor = client_for("aina"), client_for("lim")
    url = f"/consultation/{appointment.id}/signals"
    send(patient, appointment, "hello", "first visit")
    send(patient, appointment, "bye", "first visit")
    seen = doctor.get(url).json[-1]["id"]
    send(patient, appointment, "hello", "second visit")
    assert [m["sender"] for m in doctor.get(f"{url}?after={seen}").json] == ["second visit"]


def test_messages_are_removed_when_the_visit_ends(client_for, appointment):
    send(client_for("aina"), appointment, "hello")
    client_for("lim").post(f"/provider/appointments/{appointment.id}/complete")
    assert db.session.query(CallSignal).count() == 0


@pytest.mark.parametrize("body", [{}, {"sender": "x"}, {"sender": "x" * 99, "data": {"type": "hello"}}, [], {"sender": "x", "data": {"type": "hello", "sdp": "x" * 70_000}}])
def test_malformed_messages_are_refused(client_for, appointment, body):
    response = client_for("aina").post(f"/consultation/{appointment.id}/signals", json=body)
    assert response.status_code == 400


def test_relay_password_is_short_lived(app, client_for, appointment):
    app.config.update(TURN_URL="turn:relay.example:3478", TURN_SECRET="relay-secret")
    page = client_for("aina").get(f"/consultation/{appointment.id}").text
    assert "turn:relay.example:3478" in page and "relay-secret" not in page


def test_camera_is_allowed_only_for_this_site(client_for, appointment):
    headers = client_for("aina").get(f"/consultation/{appointment.id}").headers
    assert "camera=(self)" in headers["Permissions-Policy"]
