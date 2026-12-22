import io
import os
import sqlite3
import tempfile
from datetime import date, timedelta

import httpx2
import langchain_openai
import pytest
import fitz
from openai import RateLimitError

os.environ["DATABASE_PATH"] = tempfile.mktemp(suffix=".sqlite3")
os.environ["UPLOAD_FOLDER"] = tempfile.mkdtemp()
os.environ["FLASK_SECRET_KEY"] = "test-secret"
os.environ["AI_PROVIDER"] = "demo"

import backend.app as backend_module
from backend.app import app, connect_db
from backend.agents import workflow as workflow_module


STRONG_PASSWORD = "StrongPass123!"


@pytest.fixture()
def client():
    app.config.update(TESTING=True)
    with app.test_client() as client:
        client.post("/api/auth/demo")
        yield client


def test_health(client):
    response = client.get("/api/status")
    assert response.status_code == 200
    assert response.json["status"] == "ok"


def test_dashboard(client):
    response = client.get("/api/dashboard")
    assert response.status_code == 200
    assert "reminders" in response.json
    assert "appointments" in response.json


def test_chat_demo_routing_and_confirmation(client):
    response = client.post("/api/chat", json={"message": "Remind me to take my prescribed medicine every day at 8 AM"})
    assert response.status_code == 200
    assert response.json["intent"] == "medicine"
    assert response.json["confirmation_required"] is True
    result = client.post(f"/api/confirmations/{response.json['confirmation_id']}", json={"approved": True})
    assert result.status_code == 200
    assert result.json["status"] == "approved"


def test_chat_answers_fever_in_demo_mode(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    response = client.post("/api/chat", json={"message": "What is fever?"})
    assert response.status_code == 200
    assert response.is_json
    assert response.json["intent"] == "health_information"
    assert response.json["mode"] == "demo"
    assert "temporary rise in body temperature" in response.json["response"]
    assert "not a diagnosis" in response.json["response"]


def test_chat_reply_follows_telugu_language_preference(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    response = client.post("/api/chat", json={"message": "What is fever?", "language": "te"})
    assert response.status_code == 200
    assert response.json["intent"] == "health_information"
    assert response.json["mode"] == "demo"
    assert "జ్వరం అంటే" in response.json["response"]
    assert "వైద్య నిర్ధారణ కాదు" in response.json["response"]


def test_telugu_intent_reply_is_localized(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    response = client.post("/api/chat", json={"message": "Remind me to take a prescribed medicine daily at 8 AM", "language": "te"})
    assert response.status_code == 200
    assert response.json["confirmation_required"] is True
    assert "అర్థమైంది" in response.json["response"]


def test_chat_rate_limit_falls_back_to_labeled_demo_answer(client, monkeypatch):
    calls = []

    class RateLimitedChat:
        def __init__(self, **kwargs):
            assert kwargs["max_retries"] == 0

        def invoke(self, _messages):
            calls.append(1)
            request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
            response = httpx2.Response(429, request=request)
            raise RateLimitError(
                "rate limited",
                response=response,
                body={"error": {"type": "rate_limit_error", "code": "rate_limit_exceeded"}},
            )

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-credential")
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", RateLimitedChat)
    monkeypatch.setattr(workflow_module.time, "sleep", lambda _seconds: None)
    response = client.post("/api/chat", json={"message": "What is fever?"})
    assert response.status_code == 200
    assert response.is_json
    assert response.json["mode"] == "demo_fallback"
    assert "request rate limit (code: rate_limit_exceeded) persisted after 2" in response.json["provider_notice"]
    assert "temporary rise in body temperature" in response.json["response"]
    assert len(calls) == 3


def test_chat_retries_transient_rate_limit_then_uses_openai(client, monkeypatch):
    calls = []

    class RecoversAfterLimitChat:
        def __init__(self, **kwargs):
            assert kwargs["max_retries"] == 0

        def invoke(self, _messages):
            calls.append(1)
            if len(calls) == 1:
                request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
                response = httpx2.Response(429, request=request, headers={"Retry-After": "0"})
                raise RateLimitError(
                    "rate limited",
                    response=response,
                    body={"error": {"type": "rate_limit_error", "code": "rate_limit_exceeded"}},
                )
            return type("Response", (), {"content": "General educational information."})()

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-credential")
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", RecoversAfterLimitChat)
    monkeypatch.setattr(workflow_module.time, "sleep", lambda _seconds: None)
    response = client.post("/api/chat", json={"message": "What is fever?"})

    assert response.status_code == 200
    assert response.json["mode"] == "openai"
    assert response.json["response"] == "General educational information."
    assert response.json["provider_notice"] == ""
    assert len(calls) == 2


@pytest.mark.parametrize(
    "error_code",
    ["credit_balance_exhausted", "insufficient_quota", "billing_hard_limit_reached"],
)
def test_chat_quota_limit_skips_retries_and_uses_safe_fallback(client, monkeypatch, caplog, error_code):
    calls = []
    secret_marker = "credential-must-not-leak"

    class QuotaLimitedChat:
        def __init__(self, **_kwargs):
            pass

        def invoke(self, _messages):
            calls.append(1)
            request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
            response = httpx2.Response(429, request=request, headers={"Retry-After": "0"})
            raise RateLimitError(
                f"quota error containing {secret_marker}",
                response=response,
                body={
                    "error": {
                        "type": "insufficient_quota",
                        "code": error_code,
                        "message": secret_marker,
                    }
                },
            )

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-credential")
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", QuotaLimitedChat)
    response = client.post("/api/chat", json={"message": "What is fever?"})

    assert response.status_code == 200
    assert response.json["mode"] == "demo_fallback"
    assert error_code in response.json["provider_notice"]
    assert "not a temporary request rate limit" in response.json["provider_notice"]
    assert len(calls) == 1
    assert secret_marker not in response.get_data(as_text=True)
    assert secret_marker not in caplog.text


def test_chat_long_retry_after_skips_wait_and_uses_demo_fallback(client, monkeypatch):
    calls = []

    class LongRetryAfterChat:
        def __init__(self, **_kwargs):
            pass

        def invoke(self, _messages):
            calls.append(1)
            request = httpx2.Request("POST", "https://api.openai.com/v1/chat/completions")
            response = httpx2.Response(429, request=request, headers={"Retry-After": "60"})
            raise RateLimitError(
                "rate limited",
                response=response,
                body={"error": {"type": "rate_limit_error", "code": "rate_limit_exceeded"}},
            )

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-credential")
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", LongRetryAfterChat)
    response = client.post("/api/chat", json={"message": "What is fever?"})

    assert response.status_code == 200
    assert response.json["mode"] == "demo_fallback"
    assert "longer than MediMind’s safe retry limit" in response.json["provider_notice"]
    assert len(calls) == 1


def test_demo_fallback_is_explicit_when_no_topic_answer_is_available(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    response = client.post("/api/chat", json={"message": "What is a rare condition?"})

    assert response.status_code == 200
    assert response.json["mode"] == "demo"
    assert "don’t have a verified demo answer" in response.json["response"]
    assert "I won’t guess" in response.json["response"]


def test_chat_provider_failure_returns_safe_json_error(client, monkeypatch):
    secret_marker = "must-not-be-returned-as-a-secret"

    class BrokenChat:
        def __init__(self, **_kwargs):
            pass

        def invoke(self, _messages):
            raise RuntimeError(f"request failed with credential {secret_marker}")

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-a-real-credential")
    monkeypatch.setattr(langchain_openai, "ChatOpenAI", BrokenChat)
    response = client.post("/api/chat", json={"message": "What is fever?"})
    assert response.status_code == 503
    assert response.is_json
    assert response.json["code"] == "ai_provider_unavailable"
    assert secret_marker not in response.get_data(as_text=True)


def test_reminder_crud_confirmation(client):
    response = client.post("/api/reminders", json={"name": "Fictional medicine", "dosage": "as directed", "time": "09:30", "frequency": "Daily", "start_date": "2026-12-21"})
    assert response.status_code == 202
    confirmation = response.json["confirmation_id"]
    approved = client.post(f"/api/confirmations/{confirmation}", json={"approved": True})
    assert approved.status_code == 200
    reminders = client.get("/api/reminders").json["reminders"]
    reminder = next(r for r in reminders if r["name"] == "Fictional medicine")
    deleted = client.delete(f"/api/reminders/{reminder['id']}")
    assert deleted.status_code == 202
    cancelled = client.post(f"/api/confirmations/{deleted.json['confirmation_id']}", json={"approved": True})
    assert cancelled.status_code == 200


@pytest.mark.parametrize(
    "dates",
    [
        {"start_date": "2026-02-30"},
        {"start_date": "2026-12-20", "end_date": "2026-12-19"},
        {"start_date": "12/20/2026"},
    ],
)
def test_reminder_rejects_invalid_dates(client, dates):
    response = client.post(
        "/api/reminders",
        json={"name": "Fictional medicine", "time": "09:30", **dates},
    )
    assert response.status_code == 400
    assert "date" in response.json["error"].lower()


def test_reminder_rejects_unsupported_frequency(client):
    response = client.post(
        "/api/reminders",
        json={
            "name": "Fictional medicine",
            "time": "09:30",
            "frequency": "Whenever",
            "start_date": "2026-12-20",
        },
    )
    assert response.status_code == 400
    assert "frequency" in response.json["error"].lower()


def test_reminder_update_validates_and_saves_schedule(client):
    created = client.post(
        "/api/reminders",
        json={
            "name": "Fictional medicine update",
            "time": "09:30",
            "frequency": "Daily",
            "start_date": "2026-12-20",
        },
    )
    assert created.status_code == 202
    assert client.post(
        f"/api/confirmations/{created.json['confirmation_id']}",
        json={"approved": True},
    ).status_code == 200
    reminder = next(
        item
        for item in client.get("/api/reminders").json["reminders"]
        if item["name"] == "Fictional medicine update"
    )

    invalid = client.put(
        f"/api/reminders/{reminder['id']}",
        json={"start_date": "2026-12-22", "end_date": "2026-12-21"},
    )
    assert invalid.status_code == 400

    update = client.put(
        f"/api/reminders/{reminder['id']}",
        json={"time": "10:15", "frequency": "Weekly"},
    )
    assert update.status_code == 202
    assert client.post(
        f"/api/confirmations/{update.json['confirmation_id']}",
        json={"approved": True},
    ).status_code == 200
    saved = next(
        item
        for item in client.get("/api/reminders").json["reminders"]
        if item["id"] == reminder["id"]
    )
    assert saved["time"] == "10:15"
    assert saved["frequency"] == "Weekly"


def test_account_export_includes_only_signed_in_users_data(client):
    client.post("/api/health", json={"heart_rate": 71, "sleep": 7.1})
    with connect_db() as db:
        other_user_id = db.execute(
            "INSERT INTO users(name,email,username,password_hash,created_at) "
            "VALUES(?,?,?,?,?)",
            (
                "Another Synthetic User",
                "another-export-user@example.test",
                "another_export_user",
                "not-a-real-password-hash",
                backend_module.now(),
            ),
        ).lastrowid
        db.execute(
            "INSERT INTO health_records(user_id,recorded_at,heart_rate) VALUES(?,?,?)",
            (other_user_id, backend_module.now(), 242),
        )

    response = client.get("/api/account/export")
    assert response.status_code == 200
    assert any(record["heart_rate"] == 71 for record in response.json["health_records"])
    assert all(record["heart_rate"] != 242 for record in response.json["health_records"])
    assert "password_hash" not in response.json["account"]
    assert response.json["account"]["username"] != "another_export_user"
    assert "reports" in response.json and "chat_history" in response.json


def test_report_upload_and_delete(client):
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Fictional Laboratory Report\nHemoglobin 12.8 g/dL\nReference range: 12.0-15.5 g/dL")
    data = pdf.tobytes()
    pdf.close()
    response = client.post("/api/reports", data={"file": (io.BytesIO(data), "fictional-report.pdf")}, content_type="multipart/form-data")
    assert response.status_code == 201
    report_id = response.json["report"]["id"]
    assert "Reference ranges" in response.json["report"]["summary"]
    deleted = client.delete(f"/api/reports/{report_id}")
    assert deleted.status_code == 200


def test_health_tracking(client):
    response = client.post("/api/health", json={"heart_rate": 72, "systolic": 118, "diastolic": 76, "sleep": 7.5, "water": 1.8})
    assert response.status_code == 201
    records = client.get("/api/health")
    assert records.status_code == 200
    assert records.json["records"][0]["heart_rate"] == 72


def test_appointment_confirmation(client):
    appointment_date = date.today() + timedelta(days=30)
    while appointment_date.strftime("%a") not in {"Mon", "Wed", "Fri"}:
        appointment_date += timedelta(days=1)
    response = client.post("/api/appointments", json={"doctor_id": 1, "appointment_date": appointment_date.isoformat(), "appointment_time": "10:30", "reason": "Routine demo visit"})
    assert response.status_code == 202
    approved = client.post(f"/api/confirmations/{response.json['confirmation_id']}", json={"approved": True})
    assert approved.status_code == 200
    appointments = client.get("/api/appointments").json["appointments"]
    assert any(a["appointment_date"] == appointment_date.isoformat() for a in appointments)


def test_doctor_directory_has_four_unique_doctors_and_seeds_once(client):
    first = client.get("/api/doctors")
    assert first.status_code == 200
    doctors = first.json["doctors"]
    assert len(doctors) == 4
    assert len({doctor["name"].casefold() for doctor in doctors}) == 4
    assert len({doctor["specialty"].casefold() for doctor in doctors}) == 4

    backend_module.init_db()
    second = client.get("/api/doctors")
    assert [doctor["name"] for doctor in second.json["doctors"]] == [
        doctor["name"] for doctor in doctors
    ]


def test_duplicate_doctor_migration_preserves_appointment_reference(tmp_path, monkeypatch):
    duplicate_db = tmp_path / "duplicate-doctors.sqlite3"
    monkeypatch.setattr(backend_module, "DB_PATH", duplicate_db)
    backend_module.init_db()
    with backend_module.connect_db() as db:
        db.execute("DROP INDEX idx_doctors_name_nocase")
        db.execute(
            "INSERT INTO users(name,email,username,password_hash,created_at) "
            "VALUES('Demo User','migration@example.test','migrationuser','hash','2025-01-01')"
        )
        original = db.execute(
            "SELECT id FROM doctors WHERE name='Dr. Maya Chen'"
        ).fetchone()["id"]
        duplicate = db.execute(
            "INSERT INTO doctors(name,specialty,initials,color,available_days) "
            "VALUES('dr. maya chen','Other Specialty','MC','#ffffff','Mon')"
        ).lastrowid
        db.execute(
            "INSERT INTO appointments(user_id,doctor_id,appointment_date,appointment_time,created_at) "
            "VALUES(1,?,'2027-01-10','10:00','2025-01-01')",
            (duplicate,),
        )

    backend_module.init_db()
    with backend_module.connect_db() as db:
        doctors = db.execute("SELECT id,name FROM doctors ORDER BY id").fetchall()
        appointment_doctor_id = db.execute(
            "SELECT doctor_id FROM appointments WHERE user_id=1"
        ).fetchone()["doctor_id"]
    assert len(doctors) == 4
    assert sum(row["name"].casefold() == "dr. maya chen" for row in doctors) == 1
    assert appointment_doctor_id == original


def test_account_registration_hashes_password_and_authenticates(client):
    response = client.post("/api/auth/register", json={
        "name": "Taylor Morgan",
        "username": "Taylor.M",
        "password": STRONG_PASSWORD,
        "confirm_password": STRONG_PASSWORD,
        "role": "admin",
    })
    assert response.status_code == 201
    assert response.json["user"]["username"] == "taylor.m"
    assert response.json["user"]["role"] == "patient"
    cookie = response.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    with connect_db() as db:
        user = db.execute(
            "SELECT password_hash,role FROM users WHERE username='taylor.m'"
        ).fetchone()
    assert user["password_hash"] != STRONG_PASSWORD
    assert user["password_hash"].startswith("scrypt:")
    assert user["role"] == "patient"
    assert client.get("/api/auth/me").json["user"]["name"] == "Taylor Morgan"


def test_registration_rejects_duplicate_username_case_insensitively(client):
    payload = {
        "name": "First Person",
        "username": "health.user",
        "password": STRONG_PASSWORD,
        "confirm_password": STRONG_PASSWORD,
    }
    assert client.post("/api/auth/register", json=payload).status_code == 201
    payload.update(name="Second Person", username="HEALTH.USER")
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 409
    assert "taken" in response.json["error"].lower()


@pytest.mark.parametrize("password", [
    "short",
    "alllowercase123!",
    "ALLUPPERCASE123!",
    "NoNumberPassword!",
    "NoSymbolPassword123",
])
def test_registration_rejects_weak_passwords(client, password):
    response = client.post("/api/auth/register", json={
        "name": "Taylor Morgan",
        "username": "taylorx",
        "password": password,
        "confirm_password": password,
    })
    assert response.status_code == 400
    assert "password" in response.json["error"].lower()


def test_registration_rejects_confirmation_mismatch(client):
    response = client.post("/api/auth/register", json={
        "name": "Taylor Morgan",
        "username": "taylorx",
        "password": STRONG_PASSWORD,
        "confirm_password": "DifferentPassword123!",
    })
    assert response.status_code == 400
    assert "match" in response.json["error"].lower()


def test_login_logout_and_login_again_by_username(client):
    client.post("/api/auth/logout")
    client.post("/api/auth/register", json={
        "name": "Taylor Morgan",
        "username": "taylor_login",
        "password": STRONG_PASSWORD,
        "confirm_password": STRONG_PASSWORD,
    })
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/login", json={
        "username": "TAYLOR_LOGIN",
        "password": STRONG_PASSWORD,
    }).status_code == 200
    assert client.get("/api/dashboard").status_code == 200


def test_legacy_email_accounts_are_migrated_to_usernames(tmp_path, monkeypatch):
    legacy_db = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(legacy_db) as db:
        db.execute(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO users(name,email,password_hash,created_at) VALUES(?,?,?,?)",
            ("Legacy User", "legacy.person@example.test", "existing-hash", "2025-01-01"),
        )
    monkeypatch.setattr(backend_module, "DB_PATH", legacy_db)
    backend_module.init_db()
    with sqlite3.connect(legacy_db) as db:
        user = db.execute("SELECT name,username,password_hash FROM users WHERE id=1").fetchone()
    assert user == ("Legacy User", "legacy.person", "existing-hash")


def test_ai_status_reports_demo_or_configured_without_exposing_credentials(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    unavailable = client.get("/api/status")
    assert unavailable.json["ai"] == {
        "mode": "demo", "provider": "demo", "configured": False, "reason": "missing_api_key"
    }

    secret_marker = "never-return-this-test-key"
    monkeypatch.setenv("OPENAI_API_KEY", secret_marker)
    configured = client.get("/api/status")
    assert configured.json["ai"]["mode"] == "real_ai"
    assert configured.json["ai"]["configured"] is True
    assert secret_marker not in configured.get_data(as_text=True)


def test_appointment_slot_reservation_and_unique_booking(client):
    doctor_id = 1
    available_days = {"Mon", "Wed", "Fri"}
    appointment_date = date.today() + timedelta(days=180)
    while appointment_date.strftime("%a") not in available_days:
        appointment_date += timedelta(days=1)
    day = appointment_date.isoformat()

    slots = client.get(f"/api/appointments/slots?doctor_id={doctor_id}&date={day}")
    assert slots.status_code == 200
    available_slot = next(slot["time"] for slot in slots.json["slots"] if slot["available"])
    payload = {
        "doctor_id": doctor_id,
        "appointment_date": day,
        "appointment_time": available_slot,
        "reason": "Synthetic test booking",
    }
    first = client.post("/api/appointments", json=payload)
    assert first.status_code == 202
    assert client.post("/api/appointments", json=payload).status_code == 409

    reserved = client.get(f"/api/appointments/slots?doctor_id={doctor_id}&date={day}")
    assert not next(slot for slot in reserved.json["slots"] if slot["time"] == available_slot)["available"]
    approved = client.post(
        f"/api/confirmations/{first.json['confirmation_id']}", json={"approved": True}
    )
    assert approved.status_code == 200
    assert client.post("/api/appointments", json=payload).status_code == 409


def test_appointment_reschedule_reuses_own_slot_and_api_rejects_unlisted_times(client):
    doctor_id = 1
    appointment_date = date.today() + timedelta(days=180)
    for _ in range(365):
        if appointment_date.strftime("%a") in {"Mon", "Wed", "Fri"}:
            slots = client.get(
                f"/api/appointments/slots?doctor_id={doctor_id}&date={appointment_date.isoformat()}"
            ).json["slots"]
            if next(slot for slot in slots if slot["time"] == "10:30")["available"]:
                break
        appointment_date += timedelta(days=1)
    else:
        pytest.fail("No unreserved demo appointment slot was found for the test.")
    day = appointment_date.isoformat()
    payload = {
        "doctor_id": doctor_id,
        "appointment_date": day,
        "appointment_time": "10:30",
        "reason": "Synthetic reschedule test",
    }

    invalid = client.post(
        "/api/appointments", json={**payload, "appointment_time": "12:15"}
    )
    assert invalid.status_code == 400

    created = client.post("/api/appointments", json=payload)
    assert created.status_code == 202
    assert client.post(
        f"/api/confirmations/{created.json['confirmation_id']}", json={"approved": True}
    ).status_code == 200
    appointment = next(
        item
        for item in client.get("/api/appointments").json["appointments"]
        if item["appointment_date"] == day and item["appointment_time"] == "10:30"
    )

    regular_slots = client.get(
        f"/api/appointments/slots?doctor_id={doctor_id}&date={day}"
    ).json["slots"]
    own_slots = client.get(
        f"/api/appointments/slots?doctor_id={doctor_id}&date={day}"
        f"&appointment_id={appointment['id']}"
    ).json["slots"]
    assert not next(slot for slot in regular_slots if slot["time"] == "10:30")["available"]
    assert next(slot for slot in own_slots if slot["time"] == "10:30")["available"], own_slots

    invalid_update = client.put(
        f"/api/appointments/{appointment['id']}",
        json={"appointment_date": day, "appointment_time": "12:15"},
    )
    assert invalid_update.status_code == 400
    unchanged = client.put(
        f"/api/appointments/{appointment['id']}",
        json={"appointment_date": day, "appointment_time": "10:30"},
    )
    assert unchanged.status_code == 202
    assert client.post(
        f"/api/confirmations/{unchanged.json['confirmation_id']}", json={"approved": True}
    ).status_code == 200


def test_appointment_slots_report_doctor_unavailable_days(client):
    doctor_id = 1
    available_days = {"Mon", "Wed", "Fri"}
    appointment_date = date.today() + timedelta(days=180)
    while appointment_date.strftime("%a") in available_days:
        appointment_date += timedelta(days=1)
    response = client.get(
        f"/api/appointments/slots?doctor_id={doctor_id}&date={appointment_date.isoformat()}"
    )
    assert response.status_code == 200
    assert all(not slot["available"] for slot in response.json["slots"])
    assert all(slot["reason"] == "doctor_unavailable" for slot in response.json["slots"])


def test_dose_status_can_be_taken_missed_or_reset_to_pending(client):
    reminder_id = client.get("/api/reminders").json["reminders"][0]["id"]
    for status in ("taken", "missed", "pending"):
        response = client.post(f"/api/reminders/{reminder_id}/intake", json={"status": status})
        assert response.status_code == 201
        reminders = client.get("/api/reminders").json["reminders"]
        reminder = next(item for item in reminders if item["id"] == reminder_id)
        assert reminder["today_status"] == status

    invalid = client.post(f"/api/reminders/{reminder_id}/intake", json={"status": "unknown"})
    assert invalid.status_code == 400


def test_report_review_is_limited_to_critical_or_uncertain_reports(client):
    routine = backend_module.report_review_assessment(
        "Fictional lab results: hemoglobin 13.1 g/dL. Reference range 12.0-15.5 g/dL. "
        "Fictional values are provided for software testing only."
    )
    critical = backend_module.report_review_assessment(
        "Fictional lab report: CRITICAL result. Synthetic value for test only."
    )
    uncertain = backend_module.report_review_assessment(
        "Fictional report: result is inconclusive; synthetic test data only."
    )
    assert routine[0] is False
    assert critical[0] is True
    assert uncertain[0] is True


def test_flagged_report_review_queue_is_demo_only_and_unflagged_report_rejected(client):
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "Fictional laboratory report: CRITICAL result. Synthetic test data.")
    critical_bytes = pdf.tobytes()
    pdf.close()
    uploaded = client.post(
        "/api/reports",
        data={"file": (io.BytesIO(critical_bytes), "critical-synthetic.pdf")},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201
    report = uploaded.json["report"]
    assert report["review_required"] is True
    request_result = client.post(f"/api/reports/{report['id']}/review")
    assert request_result.status_code == 202
    assert request_result.json["delivery"] == "not_sent"
    assert "not been sent to a clinician" in request_result.json["message"]

    pdf = fitz.open()
    pdf.new_page().insert_text(
        (72, 72),
        "Fictional laboratory report, routine result. Hemoglobin 13.1 g/dL. "
        "Reference range 12.0-15.5 g/dL. Software test only.",
    )
    routine_bytes = pdf.tobytes()
    pdf.close()
    routine_upload = client.post(
        "/api/reports",
        data={"file": (io.BytesIO(routine_bytes), "routine-synthetic.pdf")},
        content_type="multipart/form-data",
    )
    assert routine_upload.status_code == 201
    assert routine_upload.json["report"]["review_required"] is False
    denied = client.post(f"/api/reports/{routine_upload.json['report']['id']}/review")
    assert denied.status_code == 409


def test_audit_log_is_user_scoped_and_excludes_request_content(client):
    client.post("/api/health", json={"heart_rate": 71})
    audit = client.get("/api/audit?limit=20")
    assert audit.status_code == 200
    assert any(entry["resource"] == "/api/health" for entry in audit.json["entries"])
    assert "Request bodies and credentials are not stored." in audit.json["privacy_note"]
    assert all("heart_rate" not in entry["resource"] for entry in audit.json["entries"])
    client.post("/api/auth/logout")
    assert client.get("/api/audit").status_code == 401
    registered = client.post("/api/auth/register", json={
        "name": "Audit Scope Test",
        "username": "audit_scope",
        "password": STRONG_PASSWORD,
        "confirm_password": STRONG_PASSWORD,
    })
    assert registered.status_code == 201
    new_user_audit = client.get("/api/audit")
    assert new_user_audit.status_code == 200
    assert all(entry["resource"] != "/api/health" for entry in new_user_audit.json["entries"])


def test_chat_accepts_tanglish_responses(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    response = client.post(
        "/api/chat", json={"message": "Jvaram ante enti?", "language": "tanglish"}
    )
    assert response.status_code == 200
    assert response.json["mode"] == "demo"
    assert response.json["intent"] == "health_information"
    assert "Jvaram ante" in response.json["response"]
    assert not any("\u0c00" <= char <= "\u0c7f" for char in response.json["response"])


def test_tanglish_medicine_request_uses_existing_confirmation_flow(client, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "demo")
    response = client.post(
        "/api/chat",
        json={
            "message": "Mandu gurthu cheyyi: remind me to take prescribed medicine daily at 8 AM",
            "language": "tanglish",
        },
    )
    assert response.status_code == 200
    assert response.json["intent"] == "medicine"
    assert response.json["confirmation_required"] is True
    assert "Save cheyyadaniki mundu confirm cheyyandi." in response.json["response"]


def test_intake_history_schema_migrates_to_pending_status(tmp_path, monkeypatch):
    migration_db = tmp_path / "intake-migration.sqlite3"
    monkeypatch.setattr(backend_module, "DB_PATH", migration_db)
    backend_module.init_db()
    with backend_module.connect_db() as db:
        db.execute("DROP TABLE intake_history")
        db.execute("""
            CREATE TABLE intake_history (
              id INTEGER PRIMARY KEY,
              reminder_id INTEGER NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
              user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              taken_at TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('taken','missed'))
            )
        """)
        user_id = db.execute(
            "INSERT INTO users(name,email,username,password_hash,created_at) "
            "VALUES('Migration User','migration-dose@example.test','migration_dose','hash','2025-01-01')"
        ).lastrowid
        reminder_id = db.execute(
            "INSERT INTO reminders(user_id,name,time,start_date,created_at) VALUES(?,?,?,?,?)",
            (user_id, "Synthetic medication", "08:00", "2025-01-01", "2025-01-01"),
        ).lastrowid
        db.execute(
            "INSERT INTO intake_history(reminder_id,user_id,taken_at,status) VALUES(?,?,?,'taken')",
            (reminder_id, user_id, backend_module.now()),
        )
    backend_module.init_db()
    with backend_module.connect_db() as db:
        schema = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='intake_history'"
        ).fetchone()["sql"]
        rows = db.execute("SELECT status FROM intake_history").fetchall()
        db.execute(
            "INSERT INTO intake_history(reminder_id,user_id,taken_at,status) VALUES(?,?,?,'pending')",
            (reminder_id, user_id, backend_module.now()),
        )
    assert "'pending'" in schema
    assert [row["status"] for row in rows] == ["taken"]


def test_appointment_slot_migration_preserves_duplicate_history_as_cancelled(tmp_path, monkeypatch):
    migration_db = tmp_path / "appointment-migration.sqlite3"
    monkeypatch.setattr(backend_module, "DB_PATH", migration_db)
    backend_module.init_db()
    with backend_module.connect_db() as db:
        db.execute("DROP INDEX idx_appointments_scheduled_slot")
        db.execute(
            "INSERT INTO users(name,email,username,password_hash,created_at) "
            "VALUES('Migration User','migration-appt@example.test','migration_appt','hash','2025-01-01')"
        )
        for reason in ("First synthetic booking", "Duplicate synthetic booking"):
            db.execute(
                "INSERT INTO appointments(user_id,doctor_id,appointment_date,appointment_time,reason,status,created_at) "
                "VALUES(1,1,'2027-06-02','09:00',?,'Scheduled','2025-01-01')",
                (reason,),
            )
    backend_module.init_db()
    with backend_module.connect_db() as db:
        statuses = [
            row["status"]
            for row in db.execute("SELECT status FROM appointments ORDER BY id").fetchall()
        ]
    assert statuses == ["Scheduled", "Cancelled"]


def test_dataset_summary_shows_patient_overview_and_restricts_analyst_details(client, monkeypatch):
    monkeypatch.delenv("MEDIMIND_DATASET_PROVENANCE_VERIFIED", raising=False)
    with client.session_transaction() as browser_session:
        user_id = browser_session["user_id"]
    with connect_db() as db:
        db.execute(
            "CREATE TABLE synthetic_medical_dataset ("
            "patient_id INTEGER PRIMARY KEY, age INTEGER NOT NULL, gender TEXT NOT NULL, "
            "medical_condition TEXT NOT NULL, treatment TEXT NOT NULL, outcome TEXT NOT NULL, "
            "insurance_type TEXT NOT NULL, income INTEGER NOT NULL, region TEXT NOT NULL, "
            "smoking_status TEXT NOT NULL, admission_type TEXT NOT NULL, hospital_id INTEGER NOT NULL, "
            "length_of_stay INTEGER NOT NULL)"
        )
        for patient_id in range(1, 11):
            db.execute(
                "INSERT INTO synthetic_medical_dataset VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    patient_id,
                    20 + patient_id,
                    "Female",
                    "Asthma" if patient_id <= 6 else "Obesity",
                    "Treatment A",
                    "Stable",
                    "Public",
                    40000,
                    "North",
                    "Non-smoker",
                    "Elective",
                    100,
                    2,
                ),
            )
        db.execute(
            "CREATE TABLE synthetic_dataset_imports ("
            "id INTEGER PRIMARY KEY, source_name TEXT NOT NULL, source_sha256 TEXT NOT NULL, "
            "source_rows INTEGER NOT NULL, inserted_rows INTEGER NOT NULL, "
            "skipped_existing_rows INTEGER NOT NULL, imported_at TEXT NOT NULL, "
            "UNIQUE(source_name, source_sha256))"
        )
        db.execute(
            "INSERT INTO synthetic_dataset_imports VALUES(1,?,?,?,?,?,?)",
            (
                "medical_data.csv",
                "test-kaggle-source-hash",
                10,
                10,
                0,
                "2026-01-01T00:00:00+00:00",
            ),
        )

    monkeypatch.setattr(backend_module, "DATASET_SOURCE_SHA256", "test-kaggle-source-hash")
    monkeypatch.setattr(backend_module, "DATASET_SOURCE_ROWS", 10)

    patient_response = client.get("/api/dataset/summary")
    assert patient_response.status_code == 200
    assert patient_response.json["scope"] == "overview"
    assert patient_response.json["source_provenance"] == "demo"
    assert patient_response.json["record_count"] == 10
    assert patient_response.json["age_distribution"] == [
        {"label": "18-34", "count": 10, "suppressed": False}
    ]
    assert "condition_distribution" not in patient_response.json
    assert "average_age" not in patient_response.json
    assert patient_response.json["privacy"]["individual_records_included"] is False
    assert "patient_id" not in str(patient_response.json)

    with connect_db() as db:
        db.execute("UPDATE users SET role='analyst' WHERE id=?", (user_id,))

    response = client.get("/api/dataset/summary")
    assert response.status_code == 200
    assert response.json["available"] is True
    assert response.json["source_provenance"] == "kaggle_verified"
    assert response.json["source"]["title"] == "Synthetic Healthcare Dataset"
    assert response.json["source"]["url"].startswith("https://www.kaggle.com/")
    assert response.json["record_count"] == 10
    assert response.json["age_distribution"] == [
        {"label": "18-34", "count": 10, "suppressed": False}
    ]
    assert response.json["condition_distribution"] == [
        {"label": "Other conditions (suppressed)", "count": 10, "suppressed": True}
    ]
    assert response.json["privacy"]["individual_records_included"] is False
    assert "patient_id" not in str(response.json)

    with connect_db() as db:
        db.execute(
            "UPDATE synthetic_dataset_imports SET source_sha256='not-the-source'"
        )
    mismatched = client.get("/api/dataset/summary")
    assert mismatched.status_code == 200
    assert mismatched.json["available"] is False
    assert mismatched.json["reason_code"] == "dataset_source_mismatch"
    assert "record_count" not in mismatched.json

    monkeypatch.setenv("MEDIMIND_DATASET_PROVENANCE_VERIFIED", "0")
    disabled = client.get("/api/dataset/summary")
    assert disabled.status_code == 200
    assert disabled.json["available"] is False
    assert disabled.json["reason_code"] == "analytics_disabled"
    assert disabled.json["source_provenance"] == "kaggle_verified"
    assert "record_count" not in disabled.json

    with connect_db() as db:
        audit_statuses = [
            row["response_status"]
            for row in db.execute(
                "SELECT response_status FROM access_audit_logs "
                "WHERE user_id=? AND resource='/api/dataset/summary' ORDER BY id",
                (user_id,),
            ).fetchall()
        ]
    assert audit_statuses == [200, 200, 200, 200]


def test_user_role_migration_preserves_old_account_as_patient(tmp_path, monkeypatch):
    migration_db = tmp_path / "role-migration.sqlite3"
    monkeypatch.setattr(backend_module, "DB_PATH", migration_db)
    with sqlite3.connect(migration_db) as db:
        db.execute(
            "CREATE TABLE users (id INTEGER PRIMARY KEY,name TEXT NOT NULL,"
            "email TEXT NOT NULL UNIQUE,password_hash TEXT NOT NULL,created_at TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO users VALUES(1,'Existing User','existing@example.test','hash','2025-01-01')"
        )

    backend_module.init_db()

    with backend_module.connect_db() as db:
        user = db.execute("SELECT username,role FROM users WHERE id=1").fetchone()
    assert user["username"] == "existing"
    assert user["role"] == "patient"


def test_local_role_manager_changes_only_existing_user_role(tmp_path):
    from backend.manage_role import set_user_role

    role_db = tmp_path / "role-management.sqlite3"
    with sqlite3.connect(role_db) as db:
        db.execute(
            "CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE,role TEXT NOT NULL)"
        )
        db.execute("INSERT INTO users VALUES(1,'analyst.user','patient')")

    assert set_user_role("ANALYST.USER", "analyst", role_db) == "analyst"
    with sqlite3.connect(role_db) as db:
        assert db.execute("SELECT role FROM users WHERE id=1").fetchone()[0] == "analyst"
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1
    with pytest.raises(ValueError, match="No account matches"):
        set_user_role("unknown.user", "admin", role_db)
