"""The video room.

Video and sound go straight between the two browsers (WebRTC) and are encrypted.
This app only passes along the short messages the browsers need to find each
other. They are kept in the database, so it works with any number of servers,
and each browser asks for new ones every second.
"""
import base64
import hashlib
import hmac
import json
import time

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from sqlalchemy import delete, func, select

from ..auth import current_user, roles_required
from ..extensions import db
from ..models import BOOKED, PATIENT, CallSignal
from ..patient import get_own_appointment as get_patient_appointment
from ..provider import NoteForm
from ..provider import get_own_appointment as get_provider_appointment

bp = Blueprint("consultation", __name__, url_prefix="/consultation")

MAX_MESSAGE = 64_000  # characters; a connection offer is usually under 10,000
MESSAGE_TYPES = ("hello", "ready", "offer", "answer", "candidate", "bye")
LARGEST_ID = 2**31 - 1
RELAY_LOGIN_SECONDS = 4 * 60 * 60


@bp.before_request
@roles_required("patient", "provider")
def signed_in_only():
    """Runs before every page in this file."""


def get_appointment(appointment_id):
    """Only the patient and the provider of this appointment get it. Others get a 404."""
    if current_user.role == PATIENT:
        return get_patient_appointment(appointment_id)
    return get_provider_appointment(appointment_id)


def get_open_appointment(appointment_id):
    appointment = get_appointment(appointment_id)
    if appointment.status != BOOKED:
        abort(409, "This consultation has ended.")
    return appointment


@bp.get("/<int:appointment_id>")
def room(appointment_id):
    appointment = get_appointment(appointment_id)
    back = url_for(f"{current_user.role}.appointment", appointment_id=appointment_id)
    if appointment.status != BOOKED:
        flash("The video room is open only while the appointment is booked.", "error")
        return redirect(back)
    is_patient = current_user.role == PATIENT
    return render_template(
        "consultation/room.html",
        appointment=appointment,
        other=appointment.provider if is_patient else appointment.patient,
        back=back,
        note_form=None if is_patient else NoteForm(formdata=None, obj=appointment.note),
        ice_servers=ice_servers(),
    )


@bp.post("/<int:appointment_id>/signals")
def send_signal(appointment_id):
    appointment = get_open_appointment(appointment_id)
    message = request.get_json()
    sender = message.get("sender") if isinstance(message, dict) else None
    data = message.get("data") if isinstance(message, dict) else None
    if not isinstance(sender, str) or not 1 <= len(sender) <= 40 or not isinstance(data, dict):
        abort(400)
    body = json.dumps(data)
    if data.get("type") not in MESSAGE_TYPES or len(body) > MAX_MESSAGE:
        abort(400)

    if data["type"] == "hello":
        # A fresh start: this side's messages from an earlier visit to the room are useless now.
        db.session.execute(
            delete(CallSignal).where(
                CallSignal.appointment_id == appointment.id, CallSignal.role == current_user.role
            )
        )
    newest = db.session.scalar(
        select(func.max(CallSignal.id)).where(CallSignal.appointment_id == appointment.id)
    )
    db.session.add(
        CallSignal(
            appointment_id=appointment.id, role=current_user.role, sender=sender, body=body
        )
    )
    db.session.commit()
    # Someone who just joined only needs messages sent after this point.
    return {"after": newest or 0}


@bp.get("/<int:appointment_id>/signals")
def read_signals(appointment_id):
    """Messages from the other person that this browser has not seen yet."""
    appointment = get_open_appointment(appointment_id)
    after = min(request.args.get("after", 0, type=int), LARGEST_ID)
    signals = db.session.scalars(
        select(CallSignal)
        .where(
            CallSignal.appointment_id == appointment.id,
            CallSignal.role != current_user.role,
            CallSignal.id > after,
        )
        .order_by(CallSignal.id)
    )
    return [{"id": s.id, "sender": s.sender, "data": json.loads(s.body)} for s in signals]


def ice_servers():
    """Servers that help two browsers connect.

    STUN is enough on most home networks. Strict office or mobile networks need a
    TURN relay (such as coturn), which gets a password that expires after a few hours.
    """
    config = current_app.config
    servers = [{"urls": config["STUN_URL"]}]
    if config.get("TURN_URL") and config.get("TURN_SECRET"):
        username = f"{int(time.time()) + RELAY_LOGIN_SECONDS}:{current_user.id}"
        digest = hmac.new(config["TURN_SECRET"].encode(), username.encode(), hashlib.sha1).digest()
        servers.append({
            "urls": config["TURN_URL"],
            "username": username,
            "credential": base64.b64encode(digest).decode(),
        })
    return servers
