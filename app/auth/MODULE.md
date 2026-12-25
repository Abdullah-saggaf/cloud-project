# Login module

Owns `app/auth/` and `tests/auth/`. Other modules import only from `app.auth`.

## Using it

```python
from app.auth import current_user, login_required, roles_required

@bp.get("/schedule")
@roles_required("provider")      # below the route line; also covers signed-out users
def schedule(): ...
```

- `login_required`: any signed-in user. `roles_required("patient", "provider")`: any of the listed roles.
- `current_user`: the `User` row. In templates, check `current_user.is_authenticated` first.
- Signed out: sent to the sign-in page, then back. Wrong role: a 403 page.
- A role check does not check ownership. Pages that load a record by id must also check whose record it is, and call `abort(403)` or `abort(404)`.
- Endpoints: `auth.login`, `auth.register` (`?role=provider` preselects the role), `auth.logout` (POST with a CSRF token).

## Packages

`Flask-Login`, `Flask-WTF`, `Authlib`, `requests` (tests also need `pytest`). Tested with Flask-Login 0.6.3, Flask-WTF 1.3.0, Authlib 1.10.0, requests 2.34.2, Flask 3.1.3, Werkzeug 3.1.9.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `AUTH_MODE` | `local` | `local` (email and password) or `oidc` (cloud sign-in) |
| `AUTH_SESSION_MINUTES` | `60` | Sign out after this long without activity |
| `AUTH_MAX_HOURS` | `8` | Sign in again after this long, even when active, so that a role removed at the cloud provider stops working |
| `OIDC_DISCOVERY_URL` | none | The provider's `/.well-known/openid-configuration` address |
| `OIDC_ISSUER` | none | The `issuer` in that document, exactly as written, if it is not the document's own address. Oracle: `https://identity.oraclecloud.com/` |
| `OIDC_CLIENT_ID` | none | From the app registration |
| `OIDC_CLIENT_SECRET` | none | Secret. Keep it in the cloud's secret store, never in a file |
| `OIDC_SCOPES` | `openid profile email` | What to ask the provider for |
| `OIDC_ROLE_CLAIM` | `roles` | The claim that lists the person's roles or groups |
| `OIDC_PROVIDER_VALUE` | `provider` | The role or group that makes someone a healthcare provider |

The first three `OIDC_` settings are required in `oidc` mode. The app refuses to start without them. `SECRET_KEY` (Portal) signs the session cookie, so every copy of the app needs the same value.

## Sign-in flow, local mode

1. The sign-in form sends the email, password and a CSRF token.
2. The server compares the password with the stored scrypt hash. Unknown email and wrong password get the same message and take equally long.
3. The old session is cleared. A new signed cookie is set, holding the user's id. JavaScript cannot read it (`HttpOnly`), it is `SameSite=Lax`, and in production it is sent over HTTPS only.
4. The user goes to the page they asked for, or to their dashboard.

## Session check, on every request

1. Flask checks the cookie's signature and age. A changed or expired cookie counts as signed out, and so does a sign-in older than `AUTH_MAX_HOURS`.
2. `load_user` reads the user from the database. A deleted user is signed out at once.
3. `roles_required` compares the role in the database with the roles the page allows. The cookie never carries the role.

## Sign-in flow, oidc mode

`oidc.py` lists the steps at the top. It is the authorization code flow with PKCE, state and nonce.

- People are matched by `sub`, the provider's permanent id, never by email alone.
- The role comes from the provider at every sign-in: healthcare provider if `OIDC_PROVIDER_VALUE` is in `OIDC_ROLE_CLAIM`, otherwise patient. Between sign-ins, the database holds the last value, for at most `AUTH_MAX_HOURS`. To end a doctor's access at once, remove them from the group, then run `flask --app app remove-provider EMAIL`.
- An existing local account is linked only if the provider says the email is verified. Its password is then removed.
- Signing out also ends the session at the provider, through a short page that sends the browser there. The ID token is kept in the session cookie for this, because Oracle asks for it before it sends the person back. If the token is too long for the cookie, the person is signed out but stays on the provider's page.
- There is no registration form in this mode. The first sign-in creates the account.

## Connecting a real provider (not tried yet)

Only the stand-in in `tests/auth/fake_idp.py` has been tested. Check these against the live provider once the cloud is chosen.

Register these addresses at the provider:
- Redirect: `https://<app address>/auth/oidc/callback`
- After sign-out: `https://<app address>/auth/login`

| | Oracle Identity Domains | Microsoft Entra |
|---|---|---|
| App type | Confidential application, authorization code grant | Web app registration |
| `OIDC_DISCOVERY_URL` | `https://<domain URL>/.well-known/openid-configuration` | `https://login.microsoftonline.com/<tenant id>/v2.0/.well-known/openid-configuration` |
| Provider role | A group, for example `Provider`. Set `OIDC_ROLE_CLAIM=groups` and `OIDC_SCOPES=openid profile email get_groups` | An app role with the value `provider`, assigned to the user. The defaults fit |
| Check first | That the signing certificate can be read without signing in (a domain setting), and that `groups` arrives as a list of names or of objects with a `name` | That the `email` claim is sent. Use a single tenant, not `common` |

## Known limits

- No lockout after repeated wrong passwords. Failures are logged. Rate limiting belongs in the web application firewall.
- Anyone can register as a provider in local mode. They start with `verified=False`, and Portal must keep them out of booking.
- Local mode does not confirm email addresses and has no password reset. In `oidc` mode the identity provider handles both.
- Signing out removes the cookie from the browser. A copy stolen earlier would work until it expires, because the app keeps no session list on the server.

## Tests

`python -m pytest tests/auth` from the project root.
