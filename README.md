# MediConnect

A prototype teleconsultation and patient management portal for clinics, built for BCN3243. Patients find a doctor, book a video appointment and read their records. Healthcare providers run their schedule, write notes and prescriptions, and get an AI draft summary of a note. Both meet in a private video room inside the app.

Every person in the sample data is made up.

[![The launch video: a patient books a free time, sees the doctor by video and reads the notes afterwards](docs/launch-video.gif)](docs/launch-video.mp4)

[Watch the launch video with sound](docs/launch-video.mp4) (34 seconds). The people in it are drawn, and the voice is computer-generated with [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M). Music: Happy Beats & Business Moves Vol. 1 by [Sascha Ende](https://ende.app/en/song/12866-happy-beats-business-moves-vol-1), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), shortened. Sound effects: Pixabay. Made with [HyperFrames](https://github.com/heygen-com/hyperframes).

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
| Patient | `aina.rahman@example.com` | Two booked appointments, a past visit with a note and prescriptions, a file, and the symptom check |
| Healthcare provider | `farah.aziz@example.com` | A schedule, and one visit waiting to be completed |
| Provider, not verified | `omar.said@example.com` | Hidden from patients until verified |

Use two browsers, or one normal and one private window, to show both roles side by side. That is also how to try a video call on one computer: open the same appointment as Aina and as Dr Farah, choose **Go to video room**, and join on both sides.

If you ran an earlier version, delete the `instance` folder first. `init-db` does not change old tables.

## Where create, read, update and delete happen

| Record | Create | Read | Update | Delete |
|---|---|---|---|---|
| Appointment | Patient picks a free time on the home page. Provider: patient record, Book a follow-up | Appointments, or Schedule | Change appointment, Cancel, Mark completed | Cancel it, then Delete appointment |
| Patient | Register | Health records. Providers: Patients | My details | My details, Delete account |
| Provider | Register, Healthcare provider | Home page, My profile | My profile | My profile, Delete account |
| Clinic | A provider types a new clinic name in My profile | Clinic page | Clinic | Not offered, because doctors share it |
| Medical file | Health records, Add file. Provider: patient record | Click the file | Not offered. Add a new one | Delete, only by the person who added it |
| Working hours | Hours | Free times on the doctor's page | Hours | Set a day to Closed |
| Clinical note | Provider's appointment page, Save note | Same page. Patient: Health records, after completion | Save note again | Delete note |
| Prescription | Provider's appointment page | Same as notes | Edit | Delete |

Cancelling keeps the row and changes its status. Deleting removes the row, which is what to show in the database console.

## How the code is organised

```
app/__init__.py     create_app(): puts the parts together, error pages, security headers
app/config.py       reads the environment variables
app/models.py       the database tables
app/scheduling.py   free times, and saving a booking safely
app/storage.py      where files are kept: a folder, Oracle Object Storage or Azure Blob Storage
app/public/         doctor directory and clinic pages
app/patient/        patient pages
app/provider/       provider pages
app/practice/       a provider's hours, days off and clinic details
app/files/          uploading and opening medical files
app/consultation/   the video room
app/auth/           sign-in and roles (see its MODULE.md)
app/ai/             note summarizer and symptom check (see its MODULE.md)
app/seed.py         database commands and sample data
app/ui.py           small formatting helpers for the templates
app/templates/      page layouts. _macros.html holds the shared pieces, such as fields and lists
app/static/         style.css (colours and sizes are named at the top), icons, fonts, and js/ (call.js runs the video room)
```

One request, such as a patient opening an appointment:

1. `roles_required("patient")` runs before every page in `app/patient/`. Signed-out visitors go to sign-in, and providers get a 403 page.
2. `get_own_appointment()` looks for the appointment **and** the signed-in patient's id in one query. Someone else's appointment gives a 404, the same as one that does not exist.
3. The Jinja template builds the page and escapes all text.

Rules worth knowing for the report:

- **No double booking.** `Appointment.slot_key` holds the doctor and the time, and the database makes it unique. If two patients book at the same moment, the second one is told to pick another time. Cancelling frees the time. A patient is not offered times when they already have another appointment.
- **Notes are shared on completion.** A patient sees the note and prescriptions after the provider marks the appointment completed, and never sees the AI draft.
- **Cancelled means no access.** A provider can open a patient's record only while they have a booked or completed appointment together.

- **Files are private.** The storage bucket is never public. The app checks who is asking, then sends the file. It accepts PDF, JPEG and PNG up to 10 MB, and checks the content instead of trusting the file's name.
- **A new clinic or specialty is checked again.** Changing either hides the provider until `verify-provider` is run.
- **Emergencies come first.** The symptom check looks for emergency and self-harm signs with fixed word lists before any AI is asked. What the patient writes is not stored.

Times are Malaysian local time. New providers start with Monday to Friday, 9 am to 1 pm and 2 pm to 5 pm, and can change it.

## How a video call works

1. Each browser opens the room page. The server lets in only the patient and the provider of that appointment, and only while it is booked.
2. The browsers send short messages through the server ("I joined", "here is how to reach me"). They are kept in the `call_signals` table, so it works with any number of servers, and are removed when the visit ends.
3. The browsers then connect to each other (WebRTC). Picture and sound are encrypted and do not pass through the app or the database.

Some office and mobile networks block direct connections. For those, set up a TURN relay and fill in `TURN_URL` and `TURN_SECRET`. The relay passes the encrypted stream on and cannot see it.

## Commands

| Command | What it does |
|---|---|
| `flask --app app init-db` | Creates missing tables. It does not change existing ones |
| `flask --app app seed` | Adds sample data to an empty database |
| `flask --app app verify-provider EMAIL` | Lists a provider publicly. There is no admin page |
| `flask --app app remove-provider EMAIL` | Ends a doctor's access at once. With cloud sign-in, remove them from the provider group first |
| `flask --app app ai check` | Tests the AI connection with a made-up note |
| `python -m pytest` | Runs all tests |

## Run it as a container

```
docker build -t mediconnect .
docker run -p 8000:8000 --env-file .env mediconnect
```

The container keeps nothing on its own disk, so it needs a cloud database. In the `.env` file for the container, set `APP_ENV=production`, `SECRET_KEY` and `DATABASE_URL`, plus `DATABASE_DSN` for Oracle. Files need `STORAGE_BACKEND` and the settings under it. Run `init-db` and `seed` once against that database, from your computer or inside the container. The host's health check can call `/healthz`.

For Oracle Cloud, `deploy/oracle/` has the settings, permissions and scripts.

With `APP_ENV=production`, sign-in works only over HTTPS. Browsers also allow the camera only over HTTPS, or on your own computer.

## Known limits

- Every appointment is 30 minutes. Public holidays are not blocked, so add them as days off.
- Without a TURN relay, some networks cannot connect a video call. Calls are not recorded.
- Uploaded files are not scanned for viruses.
- There is no admin page. Providers are verified with a command.
- The symptom check works in English and Malay, and its word lists cannot cover every way to describe an emergency.
- The limits of sign-in and of the AI features are in their `MODULE.md` files.
