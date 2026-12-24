# MediConnect

A prototype teleconsultation and patient management portal for clinics, built for BCN3243. Patients find a doctor, book a video appointment and read their records. Healthcare providers run their schedule, write notes and prescriptions, and get an AI draft summary of a note.

Every person in the sample data is made up.

## Run it on your computer

You need Python 3.12.

```
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env               # Windows: copy .env.example .env
flask --app app init-db
flask --app app seed
flask --app app run
```

`seed` asks you to choose a password for the sample accounts. Then open http://127.0.0.1:5000 and sign in, for example as:

| Role | Email | What to look at |
|---|---|---|
| Patient | `aina.rahman@example.com` | Two booked appointments, and one past visit with a note and prescriptions |
| Healthcare provider | `farah.aziz@example.com` | A schedule, and one visit waiting to be completed |
| Provider, not verified | `omar.said@example.com` | Hidden from patients until verified |

Use two browsers, or one normal and one private window, to show both roles side by side.

## Where create, read, update and delete happen

| Record | Create | Read | Update | Delete |
|---|---|---|---|---|
| Appointment | Patient picks a free time on the home page. Provider: patient record, Book a follow-up | Appointments, or Schedule | Change appointment, Cancel, Mark completed | Cancel it, then Delete appointment |
| Patient | Register | Health records. Providers: Patients | My details | My details, Delete account |
| Provider | Register, Healthcare provider | Home page, Clinic profile | Clinic profile | Clinic profile, Delete account |
| Clinical note | Provider's appointment page, Save note | Same page. Patient: Health records, after completion | Save note again | Delete note |
| Prescription | Provider's appointment page | Same as notes | Edit | Delete |

Cancelling keeps the row and changes its status. Deleting removes the row, which is what to show in the database console.

## How the code is organised

```
app/__init__.py     create_app(): puts the parts together, error pages, security headers
app/config.py       reads the environment variables
app/models.py       the database tables
app/scheduling.py   free times, and saving a booking safely
app/public/         doctor directory
app/patient/        patient pages
app/provider/       provider pages
app/auth/           sign-in and roles (see its MODULE.md)
app/ai/             note summarizer (see its MODULE.md)
app/seed.py         database commands and sample data
app/ui.py           small formatting helpers for the templates
app/templates/      page layouts. _macros.html holds the shared pieces, such as fields and lists
app/static/         style.css (colours and sizes are named at the top), icons, fonts, js/app.js
```

One request, such as a patient opening an appointment:

1. `roles_required("patient")` runs before every page in `app/patient/`. Signed-out visitors go to sign-in, and providers get a 403 page.
2. `get_own_appointment()` looks for the appointment **and** the signed-in patient's id in one query. Someone else's appointment gives a 404, the same as one that does not exist.
3. The Jinja template builds the page and escapes all text.

Three rules worth knowing for the report:

- **No double booking.** `Appointment.slot_key` holds the doctor and the time, and the database makes it unique. If two patients book at the same moment, the second one is told to pick another time. Cancelling frees the time.
- **Notes are shared on completion.** A patient sees the note and prescriptions after the provider marks the appointment completed, and never sees the AI draft.
- **Cancelled means no access.** A provider can open a patient's record only while they have a booked or completed appointment together.

Times are Malaysian local time. Clinics open Monday to Friday, 9 am to 1 pm and 2 pm to 5 pm; public holidays are not blocked.

## Commands

| Command | What it does |
|---|---|
| `flask --app app init-db` | Creates missing tables. It does not change existing ones |
| `flask --app app seed` | Adds sample data to an empty database |
| `flask --app app verify-provider EMAIL` | Lists a provider publicly. There is no admin page |
| `flask --app app ai check` | Tests the AI connection with a made-up note |
| `python -m pytest` | Runs all tests |

## Run it as a container

```
docker build -t mediconnect .
docker run -p 8000:8000 --env-file .env mediconnect
```

The container keeps nothing on its own disk, so it needs a cloud database. In the `.env` file for the container, set `APP_ENV=production`, `SECRET_KEY` and `DATABASE_URL`, plus `DATABASE_DSN` for Oracle. Run `init-db` and `seed` once against that database, from your computer or inside the container. The host's health check can call `/healthz`.

With `APP_ENV=production`, sign-in works only over HTTPS.

## Known limits

- Clinic hours are the same for every doctor, and set in `app/scheduling.py`.
- Video calls open a Jitsi Meet room in a new tab. Jitsi may ask the person who starts the call to sign in.
- File attachments are not included.
- A verified provider stays verified after changing their clinic or specialty.
- The limits of sign-in and of the AI summaries are in their `MODULE.md` files.
