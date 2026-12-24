"""Steps the login tests share."""
from werkzeug.security import generate_password_hash

from app.extensions import db
from app.models import User, create_profile

PASSWORD = "correct horse battery"


def add_user(app, email, role, **fields):
    """Save a user with a profile and return the user's id."""
    fields.setdefault("password_hash", generate_password_hash(PASSWORD))
    with app.app_context():
        user = User(email=email, role=role, **fields)
        db.session.add(user)
        create_profile(user, "Test Person")
        db.session.commit()
        return user.id


def post(client, url, **data):
    """Submit a form with a valid CSRF token, as a browser would."""
    data["csrf_token"] = client.get("/sample/csrf").text
    return client.post(url, data=data)


def sign_in(client, email, password=PASSWORD, query=""):
    return post(client, f"/auth/login{query}", email=email, password=password)
