# MediMind AI API

All authenticated endpoints require a session cookie obtained from `/api/auth/demo`, `/api/auth/login`, or `/api/auth/register`. Account registration accepts `{ "name", "username", "password", "confirm_password" }`. Passwords must be at least 12 characters and include lowercase, uppercase, numeric, and symbol characters. Usernames are unique regardless of case. Sign-in accepts `{ "username", "password" }`. Passwords are stored as Werkzeug scrypt hashes.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/status` | Service status |
| POST | `/api/auth/register` | Create account and sign in |
| POST | `/api/auth/login` | Sign in with username |
| POST | `/api/auth/demo` | Enter synthetic demo |
| POST | `/api/auth/logout` | Sign out |
| GET | `/api/auth/me` | Current account |
| GET | `/api/account/export` | Export the signed-in user's account and health data |
| DELETE | `/api/account` | Delete account and related data |
| GET | `/api/dashboard` | Dashboard aggregate |
| GET | `/api/dataset/summary` | Patient-safe record count/age overview; extended aggregates for analyst/admin |
| GET/POST | `/api/reminders` | List or request reminder creation |
| PUT/DELETE | `/api/reminders/<id>` | Request reminder update or delete |
| POST | `/api/reminders/<id>/intake` | Record taken/missed/pending dose state |
| GET | `/api/reminders/history` | Intake history |
| GET | `/api/doctors` | Fictional doctors |
| GET/POST | `/api/appointments` | List or request demo appointment |
| PUT/DELETE | `/api/appointments/<id>` | Request reschedule/cancellation |
| GET | `/api/appointments/slots?doctor_id=<id>&date=YYYY-MM-DD` | Check future demo slots; rescheduling may include the current `appointment_id` |
| GET/POST | `/api/reports` | List or upload PDF |
| DELETE | `/api/reports/<id>` | Delete report |
| POST | `/api/reports/<id>/review` | Queue an eligible synthetic report for local demo review |
| GET/POST | `/api/health` | List or add health records |
| DELETE | `/api/health/<id>` | Delete health record |
| POST | `/api/chat` | Run agent workflow |
| GET | `/api/chat/history` | Session chat history |
| GET | `/api/activity` | Agent activity |
| GET | `/api/audit?limit=25` | Current user's access audit |
| GET | `/api/confirmations` | Pending confirmations |
| POST | `/api/confirmations/<id>` | Approve or reject action |

Important actions return HTTP `202` and a `confirmation_id`. POST to `/api/confirmations/<id>` with `{"approved": true}` or `{"approved": false}` to execute or reject. Reminder writes validate the supported frequency, 24-hour time, ISO calendar dates, and start/end ordering before creating a confirmation.

The account export endpoint returns only the authenticated user's profile fields (excluding password hashes), reminders, intake history, reports and extracted text, appointments, health records, chat history, agent activity, and access audit entries. It excludes other users and the imported population dataset.

`/api/status` reports `ai.mode` as `demo` or `real_ai`, along with the provider and whether it is configured. It never returns API credentials. Real-AI status means server configuration is present; it does not guarantee provider uptime or clinical validation. Rate-limited chat replies may report `demo_fallback`. Transient request limits receive at most two short, bounded retries; quota/billing limits are not retried. Fallback replies disclose whether the provider identified a request limit or quota, without exposing raw provider errors.

Chat accepts `language` values `en`, `te`, or `tanglish` (also `tl`). Tanglish is intended for Romanized Telugu mixed with English. Browser voice input/output uses Web Speech APIs when supported. Audio is handled by the browser speech implementation and is not uploaded by a dedicated voice endpoint; recognized transcript text is sent to `/api/chat` and retained in normal chat history.

Reports are automatically flagged for a review recommendation only when report text explicitly indicates a critical/urgent result, contains clear uncertainty/interpretation limits, or is too short to summarize reliably. This heuristic is not medical triage. The review endpoint creates a synthetic local demo queue entry and explicitly does not contact a clinician.

Appointment availability is checked both when a pending request is created and again when it is approved. Only listed demo slots may be booked, and times that have passed today are unavailable. Reschedule slot lookup can pass the current appointment ID so its own slot remains selectable. A database uniqueness constraint protects scheduled doctor/date/time slots. Unconfirmed slot reservations expire from availability checks after 15 minutes.

The audit log records authenticated API method, route template, response status, and timestamp. It intentionally excludes request bodies, uploaded content, credentials, and network addresses. These local audit records are not a substitute for a regulated compliance audit system.

Accounts default to the `patient` role; registration cannot select a role. A local server operator can assign `analyst` or `admin` with `python -m backend.manage_role <username> analyst`. All signed-in users can access the patient-safe record count and age distribution; only analyst/admin accounts receive extended aggregates. The endpoint checks the import manifest against the reviewed Kaggle dataset SHA-256 and row count, returns aggregate statistics only, suppresses groups smaller than five (including complementary suppression), and never returns dataset rows or patient IDs. Responses include the Kaggle source and DbCL/ODbL license links for attribution.

The source file matches Kaggle's [Synthetic Healthcare Dataset](https://www.kaggle.com/datasets/divyabhavana/synthetic-healthcare-dataset), version 1, byte-for-byte (SHA-256 `d45c034b7a010959a43630780697b7e6a094a727a1a9bbe0f539e56c2411b293`). Kaggle describes the records as synthetic/fictitious; that publisher statement has not been independently audited. Charts are enabled by default and may be disabled with `MEDIMIND_DATASET_PROVENANCE_VERIFIED=0`.
