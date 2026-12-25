"""Steps shared by both sign-in modes: create a user, start a session."""
import re
import time

from flask import current_app, redirect, session, url_for
from flask_login import login_user

from app.extensions import db
from app.models import User, create_profile


def normalise_email(value):
    return (value or "").strip().lower()


def find_by_email(email):
    return db.session.scalar(db.select(User).filter_by(email=email))


def create_user(email, role, full_name, **fields):
    """Add a user and the matching profile. The caller commits."""
    user = User(email=email, role=role, **fields)
    db.session.add(user)
    create_profile(user, full_name)
    return user


def start_session(user):
    """Sign the user in with a fresh session."""
    session.clear()
    session.permanent = True  # expires after AUTH_SESSION_MINUTES without activity
    session["signed_in_at"] = int(time.time())  # and after AUTH_MAX_HOURS in any case
    login_user(user)
    current_app.logger.info("Signed in user %s as %s", user.id, user.role)


def go_to_next_page(user, target):
    """Go to the page the person first asked for, or to their dashboard.

    The target must be a path on this site, so that a crafted sign-in link
    cannot send people to another website.
    """
    if target and re.fullmatch(r"/(?![/\\])[^\\\x00-\x20]{0,500}", target):
        return redirect(target)
    return redirect(url_for(f"{user.role}.dashboard"))
