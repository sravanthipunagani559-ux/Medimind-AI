# MediMind AI – AI Smart Healthcare Assistant

MediMind AI is a hackathon-ready agentic healthcare management demo built with Flask, SQLite, LangGraph, LangChain, PyMuPDF, HTML, CSS, and JavaScript.

**Tagline:** Smarter Healthcare, Better Tomorrow.

## Safety

This is an educational synthetic demo, not a medical diagnosis or prescription system. It does not create real hospital bookings and must not be used as a substitute for professional care.

## Features

- User-authenticated multi-agent chat
- Username-based account creation and sign-in with strong password validation
- Synthetic demo workspace
- Medicine reminders with confirmation, validated dates/frequency, and intake history
- Taken, missed, and pending medicine-dose tracking
- PDF report extraction, plain-language summaries, and narrowly triggered demo review requests
- Fictional doctors, live demo-slot availability, and double-booking protection
- Personal health entries and trend charts
- Patient-safe dataset count and age overview; analyst/admin-only extended aggregates with small-cell suppression and source/license attribution
- English, Telugu, and Tanglish chat voice input/output when supported by the browser
- Visible server AI mode, patient/analyst/admin roles, and patient-scoped access audit log
- Agent activity timeline
- Dark/light themes
- Responsive dashboard

## AI modes

The default `AI_PROVIDER=demo` mode uses deterministic intent routing and predefined educational responses. It does not call or pretend to call an LLM.

To enable a real OpenAI-compatible LangChain integration:

1. Copy `.env.example` to `.env`.
2. Generate a private Flask session key with `python -c "import secrets; print(secrets.token_hex(32))"` and paste it into `.env` as `FLASK_SECRET_KEY`.
3. Set `AI_PROVIDER=openai`.
4. Set `OPENAI_API_KEY` to a server-side key.
5. Optionally set `OPENAI_MODEL`.

Keys remain on the server and are never exposed by the frontend. The dashboard reports whether real-AI configuration is present or deterministic demo mode is active; a configured provider can still be unavailable or rate-limited.
Transient OpenAI request-rate limits receive at most two short, bounded retries; server `Retry-After` hints are honored only when they fit the two-second per-retry cap. The SDK's automatic retries are disabled to avoid hidden/unbounded duplicate attempts. If the limit persists, MediMind uses a deterministic educational fallback and labels it as demo fallback. Quota and billing errors are not retried: `credit_balance_exhausted` is reported as exhausted project API credits, while other recognized quota codes are identified separately from request-rate limits. If OpenAI omits the limit subtype, the UI says the cause could not be distinguished. The deterministic fallback only gives a topic-specific answer where it has one (currently fever); otherwise it states that it has no verified demo answer and will not guess. Other provider failures return a safe JSON error. Logs include only sanitized error category, code, and type; provider error bodies, credentials, and exception text are omitted.

Voice features use browser Web Speech APIs and depend on browser/OS support. Speech recognition may use the browser vendor's speech service. The app does not upload raw audio to its own server, but recognized transcript text is sent through chat and stored in chat history. Do not speak or enter real patient identifiers or private health details.

## Known demo limitations

- Medication reminders are saved and dose states can be tracked manually, but this prototype does not schedule recurring tasks or send browser notifications. The Settings page labels notifications as unavailable rather than showing a nonfunctional toggle. Reminder frequency and date values are validated and stored; they are not an automated medication schedule.
- Profile JSON export contains only the signed-in user's account fields, reminders/intake history, reports and extracted text, appointments, health records, chat, agent activity, and access audit history. It does not include stored PDF binaries or population dataset rows.

Report review flags rely only on explicit report text (critical/urgent language, stated uncertainty, or insufficient extracted text). They are not validated clinical triage. A review request is queued locally as synthetic demo data and is **not sent to a doctor**. Appointment slots are fictional and do not represent hospital availability or a real booking. SQLite audit entries cover authenticated API route access only and are not a compliance certification.

## Accounts

Create an account with a full name, unique username, and a password of at least 12 characters containing uppercase and lowercase letters, a number, and a symbol. Password confirmation is checked by both the browser and API. Passwords are stored as Werkzeug scrypt hashes. Use **Log out** in the sidebar to end the session; the synthetic demo entry remains available for demos. To deploy behind HTTPS, set `COOKIE_SECURE=1` so the session cookie is sent only over secure connections.

## Dataset privacy and role access

`Datasets/medical_data.csv` was matched to Kaggle's [Synthetic Healthcare Dataset by divyabhavana](https://www.kaggle.com/datasets/divyabhavana/synthetic-healthcare-dataset), version 1, including an exact 98,590-byte file and SHA-256 match (`d45c034b7a010959a43630780697b7e6a094a727a1a9bbe0f539e56c2411b293`). Kaggle's dataset description calls the records a complete synthesis of realistic but fictitious data and lists all 13 CSV columns. This is the publisher's claim, not an independent audit of how the data was produced. The Kaggle page identifies the contents license as [Database Contents License (DbCL) 1.0](https://opendatacommons.org/licenses/dbcl/1-0/) and links the database to the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The dashboard displays attribution and links to both licenses; review their conditions before redistributing the database or using it outside this demo.

Accounts default to the `patient` role. Patient dashboards show only the aggregate record count and age distribution. Only a local operator can assign the `analyst` or `admin` role; the registration API cannot elevate privileges:

```powershell
.\.venv\Scripts\python.exe -m backend.manage_role <username> analyst
```

The API verifies that the import manifest matches the reviewed Kaggle file SHA-256 and expected row count. The patient overview contains only aggregate count/age values; extended analyst/admin statistics also use complementary suppression for groups under five. No response contains individual records or patient IDs. Audit entries remain scoped to the signed-in user and omit request content. Dataset analytics can be disabled with `MEDIMIND_DATASET_PROVENANCE_VERIFIED=0`.

To import or safely repeat the CSV import from the project root:

```powershell
.\.venv\Scripts\python.exe -m backend.dataset_import
```

The importer validates the reviewed schema and value ranges and stores rows in `synthetic_medical_dataset`, separate from user accounts and personal health records. IDs are unique: identical existing rows are skipped, while conflicting IDs abort and roll back. Existing application tables are not modified.

## Windows and VS Code setup

```powershell
cd "d:\Projects\Medi mind AI"
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python -m backend.app
```

Before using account login, replace the empty `FLASK_SECRET_KEY` in `.env` with a private value from `python -c "import secrets; print(secrets.token_hex(32))"`. Do not reuse the example placeholder or commit `.env`.

Open `http://127.0.0.1:5000`.

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Initialize data automatically when Flask starts. SQLite is created at `instance/medimind.sqlite3`.

## Tests

```powershell
pip install pytest
pytest -q
```

## Live demo

1. Click **Enter Demo Workspace**.
2. Open **AI Health Chat** and ask for a reminder every day at 8 AM.
3. Approve the pending confirmation.
4. Open the dashboard to see the reminder.
5. Upload `sample_reports/fictional-lab-report.pdf`.
6. Browse demo doctors and confirm an appointment.
7. Record a health reading and view the trend.
8. Open **Agent Activity** to explain the LangGraph workflow.
