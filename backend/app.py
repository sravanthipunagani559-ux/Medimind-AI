"""Flask API and local demo application for MediMind AI."""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path

import fitz
from dotenv import load_dotenv
from flask import Flask, jsonify, make_response, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from backend.agents.workflow import AIProviderError, run_workflow

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DB_PATH = Path(os.getenv("DATABASE_PATH", str(ROOT / "instance" / "medimind.sqlite3")))
UPLOAD_DIR = Path(os.getenv("UPLOAD_FOLDER", str(ROOT / "instance" / "uploads")))
ALLOWED_EXTENSIONS = {".pdf"}
DATASET_MIN_CELL_SIZE = 5
DATASET_SOURCE_SHA256 = "d45c034b7a010959a43630780697b7e6a094a727a1a9bbe0f539e56c2411b293"
DATASET_SOURCE_ROWS = 1000
DATASET_SOURCE = {
    "title": "Synthetic Healthcare Dataset",
    "owner": "divyabhavana",
    "version": 1,
    "file": "medical_data.csv",
    "url": "https://www.kaggle.com/datasets/divyabhavana/synthetic-healthcare-dataset",
    "odbl_url": "https://opendatacommons.org/licenses/odbl/1-0/",
    "dbcl_url": "https://opendatacommons.org/licenses/dbcl/1-0/",
}


def report_review_assessment(text):
    normalized = " ".join(text.split())
    if re.search(r"\b(?:critical|panic value|urgent result)\b", normalized, re.I):
        return True, "The report explicitly marks a critical or urgent result."
    if re.search(
        r"\b(?:inconclusive|indeterminate|uncertain|unable to interpret|"
        r"insufficient specimen|specimen inadequate)\b",
        normalized,
        re.I,
    ):
        return True, "The report contains explicit uncertainty or interpretation limits."
    if len(normalized) < 80:
        return True, "The extracted report text is too limited for a reliable summary."
    return False, ""


def connect_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with connect_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
          username TEXT,
          password_hash TEXT NOT NULL, created_at TEXT NOT NULL,
          role TEXT NOT NULL DEFAULT 'patient' CHECK(role IN ('patient','analyst','admin'))
        );
        CREATE TABLE IF NOT EXISTS reminders (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          name TEXT NOT NULL, dosage TEXT NOT NULL DEFAULT '', time TEXT NOT NULL,
          frequency TEXT NOT NULL DEFAULT 'Daily', start_date TEXT NOT NULL, end_date TEXT NOT NULL DEFAULT '',
          active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS intake_history (
          id INTEGER PRIMARY KEY, reminder_id INTEGER NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
          user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          taken_at TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('taken','missed','pending'))
        );
        CREATE TABLE IF NOT EXISTS reports (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          filename TEXT NOT NULL, stored_name TEXT NOT NULL, summary TEXT NOT NULL, extracted_text TEXT NOT NULL,
          created_at TEXT NOT NULL, review_required INTEGER NOT NULL DEFAULT 0,
          review_reason TEXT NOT NULL DEFAULT '', review_status TEXT NOT NULL DEFAULT 'not_required'
        );
        CREATE TABLE IF NOT EXISTS doctors (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, specialty TEXT NOT NULL, initials TEXT NOT NULL,
          color TEXT NOT NULL, available_days TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS appointments (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          doctor_id INTEGER NOT NULL REFERENCES doctors(id), appointment_date TEXT NOT NULL,
          appointment_time TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
          status TEXT NOT NULL DEFAULT 'Scheduled', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS health_records (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          recorded_at TEXT NOT NULL, temperature REAL, systolic INTEGER, diastolic INTEGER,
          heart_rate INTEGER, sleep REAL, water REAL, weight REAL
        );
        CREATE TABLE IF NOT EXISTS chat_messages (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_activity (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          agent TEXT NOT NULL, detail TEXT NOT NULL, intent TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pending_actions (
          id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          action_type TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS report_review_requests (
          id INTEGER PRIMARY KEY, report_id INTEGER NOT NULL UNIQUE REFERENCES reports(id) ON DELETE CASCADE,
          user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          status TEXT NOT NULL DEFAULT 'demo_queued', requested_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS access_audit_logs (
          id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          method TEXT NOT NULL, resource TEXT NOT NULL, response_status INTEGER NOT NULL,
          created_at TEXT NOT NULL
        );
        """)
        intake_schema = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='intake_history'"
        ).fetchone()["sql"]
        if "'pending'" not in intake_schema:
            db.execute("""
                CREATE TABLE intake_history_migration (
                  id INTEGER PRIMARY KEY,
                  reminder_id INTEGER NOT NULL REFERENCES reminders(id) ON DELETE CASCADE,
                  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                  taken_at TEXT NOT NULL,
                  status TEXT NOT NULL CHECK(status IN ('taken','missed','pending'))
                )
            """)
            db.execute(
                "INSERT INTO intake_history_migration(id,reminder_id,user_id,taken_at,status) "
                "SELECT id,reminder_id,user_id,taken_at,status FROM intake_history"
            )
            db.execute("DROP TABLE intake_history")
            db.execute("ALTER TABLE intake_history_migration RENAME TO intake_history")
        report_columns = {row["name"] for row in db.execute("PRAGMA table_info(reports)")}
        report_review_migration = "review_required" not in report_columns
        for column, declaration in (
            ("review_required", "INTEGER NOT NULL DEFAULT 0"),
            ("review_reason", "TEXT NOT NULL DEFAULT ''"),
            ("review_status", "TEXT NOT NULL DEFAULT 'not_required'"),
        ):
            if column not in report_columns:
                db.execute(f"ALTER TABLE reports ADD COLUMN {column} {declaration}")
        if report_review_migration:
            for report in db.execute("SELECT id,extracted_text FROM reports").fetchall():
                review_required, review_reason = report_review_assessment(report["extracted_text"])
                if review_required:
                    db.execute(
                        "UPDATE reports SET review_required=1,review_reason=?,review_status='recommended' "
                        "WHERE id=?",
                        (review_reason, report["id"]),
                    )
        user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
        if "username" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN username TEXT")
        if "role" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'patient' "
                "CHECK(role IN ('patient','analyst','admin'))"
            )
        existing_usernames = {
            str(row["username"]).casefold()
            for row in db.execute("SELECT username FROM users WHERE username IS NOT NULL")
        }
        for user in db.execute("SELECT id,name,email FROM users WHERE username IS NULL OR username=''").fetchall():
            candidate = re.sub(r"[^a-z0-9._-]", "", (user["email"] or "").split("@", 1)[0].lower())
            if len(candidate) < 3:
                candidate = re.sub(r"[^a-z0-9._-]", "", user["name"].lower())[:20]
            if len(candidate) < 3:
                candidate = f"user{user['id']}"
            candidate = candidate[:30]
            base = candidate
            suffix = 2
            while candidate.casefold() in existing_usernames:
                tail = str(suffix)
                candidate = f"{base[:30 - len(tail)]}{tail}"
                suffix += 1
            db.execute("UPDATE users SET username=? WHERE id=?", (candidate, user["id"]))
            existing_usernames.add(candidate.casefold())
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_nocase "
            "ON users(username COLLATE NOCASE)"
        )
        duplicate_doctors = db.execute(
            "SELECT MIN(id) AS keep_id, GROUP_CONCAT(id) AS doctor_ids "
            "FROM doctors GROUP BY name COLLATE NOCASE HAVING COUNT(*) > 1"
        ).fetchall()
        for duplicate in duplicate_doctors:
            doctor_ids = [int(value) for value in duplicate["doctor_ids"].split(",")]
            placeholders = ",".join("?" for _ in doctor_ids)
            db.execute(
                f"UPDATE appointments SET doctor_id=? WHERE doctor_id IN ({placeholders})",
                (duplicate["keep_id"], *doctor_ids),
            )
            db.execute(
                f"DELETE FROM doctors WHERE id IN ({placeholders}) AND id != ?",
                (*doctor_ids, duplicate["keep_id"]),
            )
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_doctors_name_nocase "
            "ON doctors(name COLLATE NOCASE)"
        )
        db.execute("""
            UPDATE appointments SET status='Cancelled'
            WHERE status='Scheduled' AND id NOT IN (
              SELECT MIN(id) FROM appointments WHERE status='Scheduled'
              GROUP BY doctor_id,appointment_date,appointment_time
            )
        """)
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_appointments_scheduled_slot "
            "ON appointments(doctor_id,appointment_date,appointment_time) "
            "WHERE status='Scheduled'"
        )
        db.executemany(
            "INSERT OR IGNORE INTO doctors(name,specialty,initials,color,available_days) "
            "VALUES(?,?,?,?,?)",
            [
                ("Dr. Maya Chen", "Primary Care", "MC", "#d9f3ee", "Mon · Wed · Fri"),
                ("Dr. Arjun Patel", "Cardiology", "AP", "#e8e8ff", "Tue · Thu"),
                ("Dr. Elena Rivera", "Dermatology", "ER", "#fce9df", "Mon · Thu · Fri"),
                ("Dr. Noah Williams", "Pediatrics", "NW", "#e1efff", "Tue · Wed · Sat"),
            ],
        )
        db.commit()


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def current_user():
    return session.get("user_id")


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        user_id = current_user()
        if not user_id:
            return jsonify(error="Please sign in to continue."), 401
        try:
            response = make_response(fn(*args, **kwargs))
        except sqlite3.IntegrityError:
            log_access(user_id, 409)
            raise
        except Exception:
            log_access(user_id, 500)
            raise
        log_access(user_id, response.status_code)
        return response
    return wrapped


def role_required(*allowed_roles):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            with connect_db() as db:
                user = db.execute(
                    "SELECT role FROM users WHERE id=?", (current_user(),)
                ).fetchone()
            if not user or user["role"] not in allowed_roles:
                return jsonify(error="This feature requires analyst or administrator access."), 403
            return fn(*args, **kwargs)
        return wrapped
    return decorator


def row_dict(row):
    return dict(row) if row else None


def privacy_safe_distribution(rows, suppressed_label):
    visible = [
        {"label": row["label"], "count": int(row["count"])}
        for row in rows
        if int(row["count"]) >= DATASET_MIN_CELL_SIZE
    ]
    suppressed_count = sum(
        int(row["count"])
        for row in rows
        if int(row["count"]) < DATASET_MIN_CELL_SIZE
    )
    if suppressed_count and visible:
        secondary = min(visible, key=lambda group: group["count"])
        visible.remove(secondary)
        suppressed_count += secondary["count"]

    distribution = [
        {**group, "suppressed": False}
        for group in visible
    ]
    if suppressed_count:
        distribution.append({
            "label": suppressed_label,
            "count": suppressed_count if suppressed_count >= DATASET_MIN_CELL_SIZE else None,
            "suppressed": True,
        })
    return distribution


def add_activity(db, user_id, agent, detail, intent):
    db.execute(
        "INSERT INTO agent_activity(user_id,agent,detail,intent,created_at) VALUES(?,?,?,?,?)",
        (user_id, agent, detail, intent, now()),
    )


def log_access(user_id, response_status):
    resource = request.url_rule.rule if request.url_rule else request.path
    with connect_db() as db:
        if not db.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone():
            return
        db.execute(
            "INSERT INTO access_audit_logs(user_id,method,resource,response_status,created_at) "
            "VALUES(?,?,?,?,?)",
            (user_id, request.method, resource, response_status, now()),
        )


def create_pending(db, user_id, action_type, payload):
    action_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO pending_actions(id,user_id,action_type,payload,created_at) VALUES(?,?,?,?,?)",
        (action_id, user_id, action_type, json.dumps(payload), now()),
    )
    return action_id


app = Flask(__name__, static_folder=None)
configured_secret = os.getenv("FLASK_SECRET_KEY", "").strip()
if configured_secret == "replace-with-a-long-random-secret":
    app.logger.warning(
        "FLASK_SECRET_KEY still uses the example placeholder; using an ephemeral key. "
        "Set a private persistent key before relying on login sessions."
    )
app.secret_key = (
    configured_secret
    if configured_secret and configured_secret != "replace-with-a-long-random-secret"
    else secrets.token_hex(32)
)
app.config["MAX_CONTENT_LENGTH"] = int(os.getenv("MAX_CONTENT_LENGTH", 10 * 1024 * 1024))
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "0") == "1",
)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
init_db()


@app.errorhandler(413)
def file_too_large(_error):
    return jsonify(error="File is too large. Maximum upload size is 10 MB."), 413


@app.errorhandler(sqlite3.IntegrityError)
def database_conflict(_error):
    return jsonify(error="This request conflicts with existing data."), 409


@app.get("/")
def home():
    return send_from_directory(ROOT / "frontend", "index.html")


@app.get("/assets/<path:filename>")
def assets(filename):
    return send_from_directory(ROOT / "frontend" / "assets", filename)


@app.get("/api/status")
def health():
    return jsonify(status="ok", service="MediMind AI", ai=ai_runtime_status())


def ai_runtime_status():
    requested = os.getenv("AI_PROVIDER", "demo").strip().lower()
    if requested == "openai" and os.getenv("OPENAI_API_KEY"):
        return {"mode": "real_ai", "provider": "openai", "configured": True}
    if requested == "openai":
        return {"mode": "demo", "provider": "demo", "configured": False, "reason": "missing_api_key"}
    if requested != "demo":
        return {"mode": "demo", "provider": "demo", "configured": False, "reason": "unsupported_provider"}
    return {"mode": "demo", "provider": "demo", "configured": True}


@app.post("/api/auth/register")
def register():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    username = str(data.get("username", "")).strip().lower()
    password = str(data.get("password", ""))
    confirm_password = str(data.get("confirm_password", ""))
    if not name or len(name) > 100:
        return jsonify(error="Enter your full name (up to 100 characters)."), 400
    if not re.fullmatch(r"[a-zA-Z0-9._-]{3,30}", username):
        return jsonify(error="Username must be 3–30 characters using letters, numbers, dots, underscores, or hyphens."), 400
    if password != confirm_password:
        return jsonify(error="Password and confirmation do not match."), 400
    password_error = password_strength_error(password)
    if password_error:
        return jsonify(error=password_error), 400
    with connect_db() as db:
        if db.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone():
            return jsonify(error="That username is already taken. Choose another."), 409
        # Retain the legacy email column during migration; it is not used for sign-in.
        legacy_email = f"{username}@accounts.medimind.local"
        try:
            cursor = db.execute(
                "INSERT INTO users(name,email,username,password_hash,created_at) VALUES(?,?,?,?,?)",
                (name, legacy_email, username, generate_password_hash(password, method="scrypt"), now()),
            )
        except sqlite3.IntegrityError:
            return jsonify(error="That username is already taken. Choose another."), 409
        session.clear()
        session["user_id"] = cursor.lastrowid
        session["user_name"] = name
    return jsonify(
        user={"id": session["user_id"], "name": name, "username": username, "role": "patient"}
    ), 201


def password_strength_error(password):
    if len(password) < 12:
        return "Use at least 12 characters for your password."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    if not re.search(r"[a-z]", password):
        return "Add at least one lowercase letter to your password."
    if not re.search(r"[A-Z]", password):
        return "Add at least one uppercase letter to your password."
    if not re.search(r"\d", password):
        return "Add at least one number to your password."
    if not re.search(r"[^A-Za-z0-9]", password):
        return "Add at least one symbol to your password."
    return None


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    with connect_db() as db:
        user = db.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], str(data.get("password", ""))):
        return jsonify(error="Username or password is incorrect."), 401
    session.clear()
    session["user_id"], session["user_name"] = user["id"], user["name"]
    return jsonify(
        user={
            "id": user["id"],
            "name": user["name"],
            "username": user["username"],
            "role": user["role"],
        }
    )


@app.post("/api/auth/demo")
def demo_login():
    email = "alex.morgan@demo.medimind"
    with connect_db() as db:
        user = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if not user:
            demo_username = "alexmorgan"
            suffix = 2
            while db.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (demo_username,)).fetchone():
                demo_username = f"demoalex{suffix}"
                suffix += 1
            cursor = db.execute(
                "INSERT INTO users(name,email,username,password_hash,created_at) VALUES(?,?,?,?,?)",
                ("Alex Morgan", email, demo_username, generate_password_hash(secrets.token_urlsafe(24), method="scrypt"), now()),
            )
            user_id = cursor.lastrowid
            tomorrow = (date.today() + timedelta(days=1)).isoformat()
            db.execute("INSERT INTO reminders(user_id,name,dosage,time,frequency,start_date,created_at) VALUES(?,?,?,?,?,?,?)",
                       (user_id, "Vitamin D3", "1000 IU", "08:00", "Daily", date.today().isoformat(), now()))
            db.execute("INSERT INTO appointments(user_id,doctor_id,appointment_date,appointment_time,reason,status,created_at) VALUES(?,?,?,?,?,?,?)",
                       (user_id, 1, tomorrow, "10:30", "Annual wellness visit", "Scheduled", now()))
            db.execute("INSERT INTO health_records(user_id,recorded_at,temperature,systolic,diastolic,heart_rate,sleep,water,weight) VALUES(?,?,?,?,?,?,?,?,?)",
                       (user_id, now(), 36.7, 118, 76, 68, 7.5, 1.8, 68.4))
            user_name = "Alex Morgan"
        else:
            user_id, user_name = user["id"], user["name"]
        username = db.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()["username"]
    session.clear()
    session["user_id"], session["user_name"] = user_id, user_name
    with connect_db() as db:
        role = db.execute("SELECT role FROM users WHERE id=?", (user_id,)).fetchone()["role"]
    return jsonify(
        user={"id": user_id, "name": user_name, "username": username, "role": role},
        mode="synthetic demo",
    )


@app.get("/api/auth/me")
@login_required
def me():
    with connect_db() as db:
        user = db.execute(
            "SELECT id,name,username,role,created_at FROM users WHERE id=?",
            (current_user(),),
        ).fetchone()
    return jsonify(user=row_dict(user))


@app.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.delete("/api/account")
@login_required
def delete_account():
    with connect_db() as db:
        user = db.execute("SELECT username FROM users WHERE id=?", (current_user(),)).fetchone()
        for report in db.execute("SELECT stored_name FROM reports WHERE user_id=?", (current_user(),)).fetchall():
            path = UPLOAD_DIR / report["stored_name"]
            if path.exists():
                path.unlink()
        db.execute("DELETE FROM users WHERE id=?", (current_user(),))
    session.clear()
    return jsonify(ok=True, deleted_username=user["username"] if user else "")


@app.get("/api/account/export")
@login_required
def export_account_data():
    user_id = current_user()
    with connect_db() as db:
        user = db.execute(
            "SELECT name,username,created_at,role FROM users WHERE id=?", (user_id,)
        ).fetchone()
        reminders = db.execute(
            "SELECT id,name,dosage,time,frequency,start_date,end_date,active,created_at "
            "FROM reminders WHERE user_id=? ORDER BY id",
            (user_id,),
        ).fetchall()
        intake = db.execute(
            "SELECT id,reminder_id,taken_at,status FROM intake_history "
            "WHERE user_id=? ORDER BY id",
            (user_id,),
        ).fetchall()
        reports = db.execute(
            "SELECT id,filename,summary,extracted_text,created_at,review_required,"
            "review_reason,review_status FROM reports WHERE user_id=? ORDER BY id",
            (user_id,),
        ).fetchall()
        appointments = db.execute(
            "SELECT a.id,d.name AS doctor,d.specialty,a.appointment_date,"
            "a.appointment_time,a.reason,a.status,a.created_at "
            "FROM appointments a JOIN doctors d ON d.id=a.doctor_id "
            "WHERE a.user_id=? ORDER BY a.id",
            (user_id,),
        ).fetchall()
        health_records = db.execute(
            "SELECT id,recorded_at,temperature,systolic,diastolic,heart_rate,sleep,water,weight "
            "FROM health_records WHERE user_id=? ORDER BY id",
            (user_id,),
        ).fetchall()
        chat_history = db.execute(
            "SELECT id,role,content,created_at FROM chat_messages "
            "WHERE user_id=? ORDER BY id",
            (user_id,),
        ).fetchall()
        agent_activity = db.execute(
            "SELECT id,agent,detail,intent,created_at FROM agent_activity "
            "WHERE user_id=? ORDER BY id",
            (user_id,),
        ).fetchall()
        audit_logs = db.execute(
            "SELECT id,method,resource,response_status,created_at "
            "FROM access_audit_logs WHERE user_id=? ORDER BY id",
            (user_id,),
        ).fetchall()
    if not user:
        return jsonify(error="Account not found."), 404
    return jsonify(
        exported_at=now(),
        account=row_dict(user),
        reminders=[row_dict(row) for row in reminders],
        medicine_intake=[row_dict(row) for row in intake],
        reports=[row_dict(row) for row in reports],
        appointments=[row_dict(row) for row in appointments],
        health_records=[row_dict(row) for row in health_records],
        chat_history=[row_dict(row) for row in chat_history],
        agent_activity=[row_dict(row) for row in agent_activity],
        access_audit=[row_dict(row) for row in audit_logs],
    )


@app.get("/api/dashboard")
@login_required
def dashboard():
    uid = current_user()
    today = date.today().isoformat()
    with connect_db() as db:
        reminders = db.execute(
            "SELECT r.*,(SELECT h.status FROM intake_history h WHERE h.reminder_id=r.id "
            "AND date(h.taken_at)=? ORDER BY h.id DESC LIMIT 1) AS today_status "
            "FROM reminders r WHERE r.user_id=? AND r.active=1 ORDER BY r.time",
            (today, uid),
        ).fetchall()
        appointments = db.execute(
            "SELECT a.*,d.name AS doctor,d.specialty,d.initials,d.color FROM appointments a JOIN doctors d ON a.doctor_id=d.id WHERE a.user_id=? AND a.status='Scheduled' AND a.appointment_date>=? ORDER BY a.appointment_date,a.appointment_time LIMIT 5",
            (uid, today),
        ).fetchall()
        reports = db.execute("SELECT id,filename,created_at FROM reports WHERE user_id=? ORDER BY created_at DESC LIMIT 4", (uid,)).fetchall()
        latest = db.execute("SELECT * FROM health_records WHERE user_id=? ORDER BY recorded_at DESC,id DESC LIMIT 1", (uid,)).fetchone()
        activity = db.execute("SELECT agent,detail,created_at FROM agent_activity WHERE user_id=? ORDER BY id DESC LIMIT 4", (uid,)).fetchall()
    stats = {"heart_rate": latest["heart_rate"] if latest else None, "blood_pressure": f"{latest['systolic']}/{latest['diastolic']}" if latest and latest["systolic"] else None,
             "sleep": latest["sleep"] if latest else None, "water": latest["water"] if latest else None}
    return jsonify(reminders=[row_dict(r) for r in reminders], appointments=[row_dict(a) for a in appointments],
                   reports=[row_dict(r) for r in reports], health=stats, activity=[row_dict(a) for a in activity], date=today)


@app.get("/api/dataset/summary")
@login_required
def dataset_summary():
    with connect_db() as db:
        user = db.execute("SELECT role FROM users WHERE id=?", (current_user(),)).fetchone()
    if not user:
        return jsonify(error="Please sign in to continue."), 401
    analyst_view = user["role"] in {"analyst", "admin"}

    analytics_enabled = os.getenv("MEDIMIND_DATASET_PROVENANCE_VERIFIED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    if not analytics_enabled:
        return jsonify(
            available=False,
            source_provenance="kaggle_verified",
            source=DATASET_SOURCE,
            reason_code="analytics_disabled",
            individual_records_included=False,
        )

    with connect_db() as db:
        table_exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='synthetic_medical_dataset'"
        ).fetchone()
        imports_table_exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='synthetic_dataset_imports'"
        ).fetchone()
        if not table_exists or not imports_table_exists:
            return jsonify(
                available=False,
                source_provenance="kaggle_verified",
                source=DATASET_SOURCE,
                reason_code="dataset_not_imported",
                individual_records_included=False,
            )

        source_import = db.execute(
            "SELECT source_rows FROM synthetic_dataset_imports "
            "WHERE source_name='medical_data.csv' AND source_sha256=?",
            (DATASET_SOURCE_SHA256,),
        ).fetchone()
        if not source_import:
            return jsonify(
                available=False,
                source_provenance="kaggle_verified",
                source=DATASET_SOURCE,
                reason_code="dataset_source_mismatch",
                individual_records_included=False,
            )

        if analyst_view:
            overview = db.execute(
                "SELECT COUNT(*) AS record_count,ROUND(AVG(age),1) AS average_age,"
                "ROUND(AVG(length_of_stay),1) AS average_length_of_stay "
                "FROM synthetic_medical_dataset"
            ).fetchone()
        else:
            overview = db.execute(
                "SELECT COUNT(*) AS record_count FROM synthetic_medical_dataset"
            ).fetchone()
        if (
            source_import["source_rows"] != DATASET_SOURCE_ROWS
            or overview["record_count"] != DATASET_SOURCE_ROWS
        ):
            return jsonify(
                available=False,
                source_provenance="kaggle_verified",
                source=DATASET_SOURCE,
                reason_code="dataset_source_mismatch",
                individual_records_included=False,
            )
        if overview["record_count"] < DATASET_MIN_CELL_SIZE:
            return jsonify(
                available=False,
                source_provenance="kaggle_verified",
                source=DATASET_SOURCE,
                reason_code="insufficient_cohort",
                individual_records_included=False,
            )

        ages = db.execute("""
            SELECT CASE
              WHEN age < 18 THEN '0-17'
              WHEN age < 35 THEN '18-34'
              WHEN age < 50 THEN '35-49'
              WHEN age < 65 THEN '50-64'
              ELSE '65+'
            END AS label,COUNT(*) AS count
            FROM synthetic_medical_dataset
            GROUP BY label
            ORDER BY MIN(age)
        """).fetchall()
        if analyst_view:
            conditions = db.execute(
                "SELECT medical_condition AS label,COUNT(*) AS count "
                "FROM synthetic_medical_dataset GROUP BY medical_condition ORDER BY medical_condition"
            ).fetchall()

    response = dict(
        available=True,
        source_provenance="kaggle_verified",
        source=DATASET_SOURCE,
        record_count=overview["record_count"],
        age_distribution=privacy_safe_distribution(ages, "Other age bands (suppressed)"),
        privacy={
            "minimum_group_size": DATASET_MIN_CELL_SIZE,
            "individual_records_included": False,
        },
    )
    if not analyst_view:
        response.update(
            scope="overview",
            source_provenance="demo",
            source_note=(
                "The publisher describes this dataset as synthetic and fictitious; "
                "it has not been independently audited."
            ),
        )
        return jsonify(response)

    response.update(
        average_age=overview["average_age"],
        average_length_of_stay=overview["average_length_of_stay"],
        condition_distribution=privacy_safe_distribution(
            conditions, "Other conditions (suppressed)"
        ),
    )
    return jsonify(response)


@app.get("/api/reminders")
@login_required
def list_reminders():
    today = date.today().isoformat()
    with connect_db() as db:
        rows = db.execute(
            "SELECT r.*,(SELECT h.status FROM intake_history h WHERE h.reminder_id=r.id "
            "AND date(h.taken_at)=? ORDER BY h.id DESC LIMIT 1) AS today_status "
            "FROM reminders r WHERE r.user_id=? ORDER BY r.active DESC,r.time",
            (today, current_user()),
        ).fetchall()
    return jsonify(reminders=[row_dict(r) for r in rows])


@app.post("/api/reminders")
@login_required
def add_reminder():
    data = request.get_json(silent=True) or {}
    try:
        payload = normalize_reminder_payload(data)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    with connect_db() as db:
        action_id = create_pending(db, current_user(), "create_reminder", payload)
    return jsonify(confirmation_required=True, confirmation_id=action_id, message="Review and confirm this reminder before it is saved."), 202


def re_time(value):
    return bool(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value))


def normalize_reminder_payload(data, existing=None):
    source = dict(existing) if existing else {}
    payload = {
        "name": str(data.get("name", source.get("name", ""))).strip(),
        "dosage": str(data.get("dosage", source.get("dosage", "")))[:80],
        "time": str(data.get("time", source.get("time", ""))).strip(),
        "frequency": str(data.get("frequency", source.get("frequency", "Daily"))).strip(),
        "start_date": str(data.get("start_date", source.get("start_date")) or date.today().isoformat()),
        "end_date": str(data.get("end_date", source.get("end_date", "")) or ""),
        "active": data.get("active", source.get("active", 1)),
    }
    if not payload["name"] or len(payload["name"]) > 120:
        raise ValueError("Medicine name must contain 1 to 120 characters.")
    if not re_time(payload["time"]):
        raise ValueError("A valid 24-hour time (HH:MM) is required.")
    if payload["frequency"] not in {"Daily", "Twice daily", "Every other day", "Weekly"}:
        raise ValueError("Choose a supported reminder frequency.")
    if not isinstance(payload["active"], (bool, int)) or payload["active"] not in (0, 1, False, True):
        raise ValueError("Reminder active status must be true or false.")
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", payload["start_date"]):
            raise ValueError
        start = date.fromisoformat(payload["start_date"])
        end = None
        if payload["end_date"]:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", payload["end_date"]):
                raise ValueError
            end = date.fromisoformat(payload["end_date"])
    except ValueError:
        raise ValueError("Start and end dates must use YYYY-MM-DD and be valid calendar dates.") from None
    if end and end < start:
        raise ValueError("End date must be on or after the start date.")
    payload["active"] = int(payload["active"])
    return payload


@app.put("/api/reminders/<int:reminder_id>")
@login_required
def update_reminder(reminder_id):
    data = request.get_json(silent=True) or {}
    with connect_db() as db:
        existing = db.execute("SELECT * FROM reminders WHERE id=? AND user_id=?", (reminder_id, current_user())).fetchone()
        if not existing:
            return jsonify(error="Reminder not found."), 404
        try:
            payload = normalize_reminder_payload(data, existing)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        action_id = create_pending(db, current_user(), "update_reminder", {"id": reminder_id, **payload})
    return jsonify(confirmation_required=True, confirmation_id=action_id), 202


@app.delete("/api/reminders/<int:reminder_id>")
@login_required
def delete_reminder(reminder_id):
    with connect_db() as db:
        if not db.execute("SELECT 1 FROM reminders WHERE id=? AND user_id=?", (reminder_id, current_user())).fetchone():
            return jsonify(error="Reminder not found."), 404
        action_id = create_pending(db, current_user(), "delete_reminder", {"id": reminder_id})
    return jsonify(confirmation_required=True, confirmation_id=action_id), 202


@app.post("/api/reminders/<int:reminder_id>/intake")
@login_required
def record_intake(reminder_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status", "taken")
    if status not in ("taken", "missed", "pending"):
        return jsonify(error="Status must be taken, missed, or pending."), 400
    with connect_db() as db:
        reminder = db.execute("SELECT id FROM reminders WHERE id=? AND user_id=?", (reminder_id, current_user())).fetchone()
        if not reminder:
            return jsonify(error="Reminder not found."), 404
        db.execute("INSERT INTO intake_history(reminder_id,user_id,taken_at,status) VALUES(?,?,?,?)",
                   (reminder_id, current_user(), now(), status))
    return jsonify(ok=True, status=status), 201


@app.get("/api/reminders/history")
@login_required
def intake_history():
    with connect_db() as db:
        rows = db.execute("SELECT h.*,r.name FROM intake_history h JOIN reminders r ON h.reminder_id=r.id WHERE h.user_id=? ORDER BY h.id DESC LIMIT 50", (current_user(),)).fetchall()
    return jsonify(history=[row_dict(r) for r in rows])


@app.get("/api/doctors")
@login_required
def doctors():
    with connect_db() as db:
        rows = db.execute("SELECT * FROM doctors ORDER BY name").fetchall()
    return jsonify(doctors=[row_dict(r) for r in rows], demo_data=True)


@app.get("/api/appointments")
@login_required
def appointments():
    with connect_db() as db:
        rows = db.execute("SELECT a.*,d.name AS doctor,d.specialty,d.initials,d.color FROM appointments a JOIN doctors d ON a.doctor_id=d.id WHERE a.user_id=? ORDER BY appointment_date DESC,appointment_time", (current_user(),)).fetchall()
    return jsonify(appointments=[row_dict(r) for r in rows])


APPOINTMENT_SLOTS = ("09:00", "09:30", "10:30", "11:30", "14:00", "15:30")


def appointment_time_is_future(appointment_date, appointment_time):
    local_now = datetime.now().astimezone()
    if appointment_date < local_now.date():
        return False
    if appointment_date > local_now.date():
        return True
    return appointment_time > local_now.strftime("%H:%M")


def doctor_available_on(db, doctor_id, appointment_date):
    doctor = db.execute(
        "SELECT available_days FROM doctors WHERE id=?", (doctor_id,)
    ).fetchone()
    return bool(doctor and appointment_date.strftime("%a") in doctor["available_days"].split(" · "))


def appointment_slot_available(
    db, doctor_id, appointment_date, appointment_time, exclude_id=None, exclude_action_id=None
):
    scheduled = db.execute(
        "SELECT 1 FROM appointments WHERE doctor_id=? AND appointment_date=? "
        "AND appointment_time=? AND status='Scheduled' AND (? IS NULL OR id!=?) LIMIT 1",
        (doctor_id, appointment_date, appointment_time, exclude_id, exclude_id),
    ).fetchone()
    if scheduled:
        return False
    active_after = (datetime.now().astimezone() - timedelta(minutes=15)).isoformat(timespec="seconds")
    for row in db.execute(
        "SELECT id,action_type,payload,created_at FROM pending_actions "
        "WHERE status='pending' AND action_type IN ('create_appointment','update_appointment') "
        "AND created_at>=?",
        (active_after,),
    ):
        if row["id"] == exclude_action_id:
            continue
        payload = json.loads(row["payload"])
        if (
            int(payload.get("doctor_id", -1)) == doctor_id
            and payload.get("appointment_date") == appointment_date
            and payload.get("appointment_time") == appointment_time
        ):
            return False
    return True


@app.get("/api/appointments/slots")
@login_required
def appointment_slots():
    try:
        doctor_id = int(request.args.get("doctor_id", ""))
        appointment_date = date.fromisoformat(request.args.get("date", ""))
        raw_appointment_id = request.args.get("appointment_id")
        appointment_id = int(raw_appointment_id) if raw_appointment_id else None
    except (TypeError, ValueError):
        return jsonify(error="Select a valid demo doctor and appointment date."), 400
    if appointment_date < date.today():
        return jsonify(error="Choose a date that is today or later."), 400
    with connect_db() as db:
        if not db.execute("SELECT 1 FROM doctors WHERE id=?", (doctor_id,)).fetchone():
            return jsonify(error="Selected doctor is unavailable."), 400
        if appointment_id is not None and not db.execute(
            "SELECT 1 FROM appointments WHERE id=? AND user_id=? AND status='Scheduled'",
            (appointment_id, current_user()),
        ).fetchone():
            return jsonify(error="Appointment not found."), 404
        is_available_day = doctor_available_on(db, doctor_id, appointment_date)
        slots = []
        for slot in APPOINTMENT_SLOTS:
            future = appointment_time_is_future(appointment_date, slot)
            available = is_available_day and future and appointment_slot_available(
                db, doctor_id, appointment_date.isoformat(), slot, exclude_id=appointment_id
            )
            reason = (
                ""
                if available
                else "doctor_unavailable"
                if not is_available_day
                else "time_passed"
                if not future
                else "booked_or_reserved"
            )
            slots.append({"time": slot, "available": available, "reason": reason})
    return jsonify(doctor_id=doctor_id, date=appointment_date.isoformat(), slots=slots, demo_data=True)


@app.post("/api/appointments")
@login_required
def create_appointment():
    data = request.get_json(silent=True) or {}
    try:
        doctor_id = int(data.get("doctor_id"))
        appointment_date = date.fromisoformat(str(data.get("appointment_date", "")))
    except (TypeError, ValueError):
        return jsonify(error="Select a valid demo doctor and appointment date."), 400
    appointment_time = str(data.get("appointment_time", ""))
    if appointment_time not in APPOINTMENT_SLOTS:
        return jsonify(error="Select an available demo appointment slot."), 400
    if not re_time(appointment_time) or not appointment_time_is_future(
        appointment_date, appointment_time
    ):
        return jsonify(error="Choose a valid time and a date that is today or later."), 400
    with connect_db() as db:
        if not db.execute("SELECT 1 FROM doctors WHERE id=?", (doctor_id,)).fetchone():
            return jsonify(error="Selected doctor is unavailable."), 400
        if not doctor_available_on(db, doctor_id, appointment_date):
            return jsonify(error="This doctor is not available on the selected date."), 409
        if not appointment_slot_available(
            db, doctor_id, appointment_date.isoformat(), appointment_time
        ):
            return jsonify(error="This appointment slot is already booked or reserved."), 409
        action_id = create_pending(db, current_user(), "create_appointment", {
            "doctor_id": doctor_id, "appointment_date": appointment_date.isoformat(), "appointment_time": appointment_time,
            "reason": str(data.get("reason", ""))[:300],
        })
    return jsonify(confirmation_required=True, confirmation_id=action_id), 202


@app.put("/api/appointments/<int:appointment_id>")
@login_required
def update_appointment(appointment_id):
    data = request.get_json(silent=True) or {}
    with connect_db() as db:
        existing = db.execute("SELECT * FROM appointments WHERE id=? AND user_id=?", (appointment_id, current_user())).fetchone()
        if not existing:
            return jsonify(error="Appointment not found."), 404
        try:
            appt_date = date.fromisoformat(str(data.get("appointment_date", existing["appointment_date"])))
            appt_time = str(data.get("appointment_time", existing["appointment_time"]))
        except ValueError:
            return jsonify(error="Enter a valid appointment date."), 400
        if appt_time not in APPOINTMENT_SLOTS or not re_time(appt_time) or not appointment_time_is_future(
            appt_date, appt_time
        ):
            return jsonify(error="Choose a valid future date and time."), 400
        if not doctor_available_on(db, existing["doctor_id"], appt_date):
            return jsonify(error="This doctor is not available on the selected date."), 409
        if not appointment_slot_available(
            db, existing["doctor_id"], appt_date.isoformat(), appt_time, exclude_id=appointment_id
        ):
            return jsonify(error="This appointment slot is already booked or reserved."), 409
        action_id = create_pending(db, current_user(), "update_appointment", {"id": appointment_id, "appointment_date": appt_date.isoformat(), "appointment_time": appt_time})
    return jsonify(confirmation_required=True, confirmation_id=action_id), 202


@app.delete("/api/appointments/<int:appointment_id>")
@login_required
def cancel_appointment(appointment_id):
    with connect_db() as db:
        if not db.execute("SELECT 1 FROM appointments WHERE id=? AND user_id=?", (appointment_id, current_user())).fetchone():
            return jsonify(error="Appointment not found."), 404
        action_id = create_pending(db, current_user(), "cancel_appointment", {"id": appointment_id})
    return jsonify(confirmation_required=True, confirmation_id=action_id), 202


@app.post("/api/reports")
@login_required
def upload_report():
    file = request.files.get("file")
    if not file or not file.filename or Path(file.filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        return jsonify(error="Choose a PDF medical report."), 400
    filename = secure_filename(file.filename) or "medical-report.pdf"
    stored_name = str(uuid.uuid4()) + ".pdf"
    stored_path = UPLOAD_DIR / stored_name
    file.save(stored_path)
    try:
        document = fitz.open(stored_path)
        text = "\n".join(page.get_text() for page in document).strip()
        document.close()
        if not text:
            raise ValueError("This PDF contains no extractable text.")
    except (fitz.FileDataError, RuntimeError, ValueError) as exc:
        stored_path.unlink(missing_ok=True)
        return jsonify(error=str(exc) if isinstance(exc, ValueError) else "This PDF could not be read."), 400
    summary = summarize_report(text)
    review_required, review_reason = report_review_assessment(text)
    review_status = "recommended" if review_required else "not_required"
    with connect_db() as db:
        cursor = db.execute(
            "INSERT INTO reports(user_id,filename,stored_name,summary,extracted_text,created_at,"
            "review_required,review_reason,review_status) VALUES(?,?,?,?,?,?,?,?,?)",
            (current_user(), filename, stored_name, summary, text[:30000], now(),
             int(review_required), review_reason, review_status),
        )
        report_id = cursor.lastrowid
        add_activity(db, current_user(), "Medical Report Analyzer Agent", "Extracted text and prepared a plain-language report summary", "report")
    return jsonify(report={
        "id": report_id, "filename": filename, "summary": summary, "created_at": now(),
        "review_required": review_required, "review_reason": review_reason, "review_status": review_status,
    }), 201


def summarize_report(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    values = []
    import re
    for line in lines:
        if re.search(r"\b(reference|normal range|range)\b", line, re.I) and re.search(r"\d", line):
            values.append(line[:220])
    excerpt = " ".join(lines[:4])[:900]
    ranges = "\n".join("• " + line for line in values[:8]) if values else "No reference ranges were explicitly found in the report."
    return (
        "Plain-language overview\n" + (excerpt or "The report text was extracted.") +
        "\n\nReference ranges shown in report\n" + ranges +
        "\n\nThis summary is educational, may omit context, and is not a medical diagnosis. Discuss results with a qualified healthcare professional."
    )


@app.get("/api/reports")
@login_required
def list_reports():
    with connect_db() as db:
        rows = db.execute(
            "SELECT id,filename,summary,created_at,review_required,review_reason,review_status "
            "FROM reports WHERE user_id=? ORDER BY created_at DESC",
            (current_user(),),
        ).fetchall()
    return jsonify(reports=[row_dict(r) for r in rows])


@app.delete("/api/reports/<int:report_id>")
@login_required
def delete_report(report_id):
    with connect_db() as db:
        report = db.execute("SELECT stored_name FROM reports WHERE id=? AND user_id=?", (report_id, current_user())).fetchone()
        if not report:
            return jsonify(error="Report not found."), 404
        path = UPLOAD_DIR / report["stored_name"]
        if path.exists():
            path.unlink()
        db.execute("DELETE FROM reports WHERE id=? AND user_id=?", (report_id, current_user()))
    return jsonify(ok=True)


@app.post("/api/reports/<int:report_id>/review")
@login_required
def request_report_review(report_id):
    with connect_db() as db:
        report = db.execute(
            "SELECT review_required,review_status FROM reports WHERE id=? AND user_id=?",
            (report_id, current_user()),
        ).fetchone()
        if not report:
            return jsonify(error="Report not found."), 404
        if not report["review_required"]:
            return jsonify(error="Doctor review is only available for critical or uncertain reports."), 409
        existing = db.execute(
            "SELECT id,status,requested_at FROM report_review_requests "
            "WHERE report_id=? AND user_id=?",
            (report_id, current_user()),
        ).fetchone()
        if existing:
            request_id, status, requested_at = existing["id"], existing["status"], existing["requested_at"]
        else:
            cursor = db.execute(
                "INSERT INTO report_review_requests(report_id,user_id,status,requested_at) "
                "VALUES(?,?,'demo_queued',?)",
                (report_id, current_user(), now()),
            )
            request_id, status, requested_at = cursor.lastrowid, "demo_queued", now()
            db.execute(
                "UPDATE reports SET review_status='demo_queued' WHERE id=? AND user_id=?",
                (report_id, current_user()),
            )
    return jsonify(
        review_request={"id": request_id, "status": status, "requested_at": requested_at},
        delivery="not_sent",
        message="This synthetic demo request is stored locally and has not been sent to a clinician.",
    ), 202


@app.post("/api/health")
@login_required
def create_health_record():
    data = request.get_json(silent=True) or {}
    fields = {"temperature": (34, 43), "systolic": (50, 300), "diastolic": (30, 200),
              "heart_rate": (25, 250), "sleep": (0, 24), "water": (0, 30), "weight": (1, 500)}
    cleaned = {}
    for field, (low, high) in fields.items():
        value = data.get(field)
        if value in ("", None):
            cleaned[field] = None
        else:
            try:
                number = float(value)
            except (TypeError, ValueError):
                return jsonify(error=f"{field.replace('_', ' ').title()} must be a number."), 400
            if not low <= number <= high:
                return jsonify(error=f"{field.replace('_', ' ').title()} is outside the accepted input range."), 400
            cleaned[field] = number
    if not any(value is not None for value in cleaned.values()):
        return jsonify(error="Enter at least one health value."), 400
    with connect_db() as db:
        cursor = db.execute(
            "INSERT INTO health_records(user_id,recorded_at,temperature,systolic,diastolic,heart_rate,sleep,water,weight) VALUES(?,?,?,?,?,?,?,?,?)",
            (current_user(), now(), cleaned["temperature"], cleaned["systolic"], cleaned["diastolic"], cleaned["heart_rate"], cleaned["sleep"], cleaned["water"], cleaned["weight"]),
        )
        add_activity(db, current_user(), "Personal Health Tracking Agent", "Saved a new personal health entry", "tracking")
    return jsonify(id=cursor.lastrowid, recorded_at=now()), 201


@app.get("/api/health")
@login_required
def list_health_records():
    with connect_db() as db:
        rows = db.execute("SELECT * FROM health_records WHERE user_id=? ORDER BY recorded_at DESC,id DESC LIMIT 30", (current_user(),)).fetchall()
    return jsonify(records=[row_dict(r) for r in rows])


@app.delete("/api/health/<int:record_id>")
@login_required
def delete_health_record(record_id):
    with connect_db() as db:
        cursor = db.execute("DELETE FROM health_records WHERE id=? AND user_id=?", (record_id, current_user()))
        if cursor.rowcount == 0:
            return jsonify(error="Health entry not found."), 404
    return jsonify(ok=True)


@app.post("/api/chat")
@login_required
def chat():
    data = request.get_json(silent=True) or {}
    message = str(data.get("message", "")).strip()
    language = str(data.get("language") or request.headers.get("X-MediMind-Language", "en")).lower()
    if language == "tanglish":
        language = "tl"
    if language not in {"en", "te", "tl"}:
        language = "en"
    if not message or len(message) > 2000:
        return jsonify(error="Enter a message up to 2,000 characters."), 400
    with connect_db() as db:
        history_rows = db.execute("SELECT role,content FROM chat_messages WHERE user_id=? ORDER BY id DESC LIMIT 8", (current_user(),)).fetchall()
        history = [row_dict(r) for r in reversed(history_rows)]
        try:
            result = run_workflow(message, history, language=language)
        except AIProviderError as exc:
            app.logger.warning("Chat provider request failed (%s).", exc.code)
            return jsonify(
                error="MediMind AI could not reach the configured provider. Please try again later or use demo mode.",
                code=exc.code,
            ), 503
        db.execute("INSERT INTO chat_messages(user_id,role,content,created_at) VALUES(?,?,?,?)", (current_user(), "user", message, now()))
        db.execute("INSERT INTO chat_messages(user_id,role,content,created_at) VALUES(?,?,?,?)", (current_user(), "assistant", result["response"], now()))
        for activity in result.get("activity", []):
            agent, _, detail = activity.partition(" · ")
            add_activity(db, current_user(), agent, detail or activity, result.get("intent", "general"))
        confirmation_id = None
        if result.get("pending_action"):
            pending = result["pending_action"]
            confirmation_id = create_pending(db, current_user(), pending["type"], pending["data"])
    return jsonify(response=result["response"], intent=result.get("intent"), selected_agent=result.get("selected_agent"),
                   activity=result.get("activity", []), confirmation_id=confirmation_id,
                   confirmation_required=bool(confirmation_id), mode=result.get("provider", "demo"),
                   provider_notice=result.get("provider_notice", ""))


@app.get("/api/chat/history")
@login_required
def chat_history():
    with connect_db() as db:
        rows = db.execute("SELECT role,content,created_at FROM chat_messages WHERE user_id=? ORDER BY id DESC LIMIT 50", (current_user(),)).fetchall()
    return jsonify(messages=[row_dict(r) for r in reversed(rows)])


@app.get("/api/activity")
@login_required
def activity():
    with connect_db() as db:
        rows = db.execute("SELECT agent,detail,intent,created_at FROM agent_activity WHERE user_id=? ORDER BY id DESC LIMIT 100", (current_user(),)).fetchall()
    return jsonify(activity=[row_dict(r) for r in rows])


@app.get("/api/audit")
@login_required
def access_audit():
    try:
        limit = min(max(int(request.args.get("limit", "25")), 1), 100)
    except ValueError:
        return jsonify(error="Audit limit must be a number from 1 to 100."), 400
    with connect_db() as db:
        rows = db.execute(
            "SELECT method,resource,response_status,created_at FROM access_audit_logs "
            "WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (current_user(), limit),
        ).fetchall()
    return jsonify(
        entries=[row_dict(row) for row in rows],
        privacy_note="Only authenticated API method, route template, response status, and time are logged. Request bodies and credentials are not stored.",
    )


@app.get("/api/confirmations")
@login_required
def confirmations():
    with connect_db() as db:
        rows = db.execute("SELECT id,action_type,payload,created_at FROM pending_actions WHERE user_id=? AND status='pending' ORDER BY created_at DESC", (current_user(),)).fetchall()
    return jsonify(confirmations=[{"id": r["id"], "action_type": r["action_type"], "payload": json.loads(r["payload"])} for r in rows])


@app.post("/api/confirmations/<action_id>")
@login_required
def confirm_action(action_id):
    data = request.get_json(silent=True) or {}
    approved = data.get("approved")
    if not isinstance(approved, bool):
        return jsonify(error="Set approved to true or false."), 400
    with connect_db() as db:
        action = db.execute("SELECT * FROM pending_actions WHERE id=? AND user_id=? AND status='pending'", (action_id, current_user())).fetchone()
        if not action:
            return jsonify(error="This action is no longer pending or was not found."), 404
        payload = json.loads(action["payload"])
        if not approved:
            db.execute("UPDATE pending_actions SET status='rejected' WHERE id=?", (action_id,))
            return jsonify(ok=True, status="rejected")
        kind = action["action_type"]
        if kind == "create_reminder":
            try:
                payload = normalize_reminder_payload(payload)
            except ValueError as error:
                return jsonify(error=str(error)), 400
            db.execute("INSERT INTO reminders(user_id,name,dosage,time,frequency,start_date,end_date,created_at) VALUES(?,?,?,?,?,?,?,?)",
                       (current_user(), payload["name"], payload.get("dosage", ""), payload["time"], payload.get("frequency", "Daily"), payload.get("start_date") or date.today().isoformat(), payload.get("end_date", ""), now()))
        elif kind == "update_reminder":
            existing_reminder = db.execute(
                "SELECT * FROM reminders WHERE id=? AND user_id=?",
                (payload["id"], current_user()),
            ).fetchone()
            if not existing_reminder:
                return jsonify(error="Reminder not found."), 404
            try:
                reminder_payload = normalize_reminder_payload(payload, existing_reminder)
            except ValueError as error:
                return jsonify(error=str(error)), 400
            db.execute("UPDATE reminders SET name=?,dosage=?,time=?,frequency=?,start_date=?,end_date=?,active=? WHERE id=? AND user_id=?",
                       (reminder_payload["name"], reminder_payload["dosage"], reminder_payload["time"], reminder_payload["frequency"], reminder_payload["start_date"], reminder_payload["end_date"], reminder_payload["active"], payload["id"], current_user()))
        elif kind == "delete_reminder":
            db.execute("DELETE FROM reminders WHERE id=? AND user_id=?", (payload["id"], current_user()))
        elif kind == "create_appointment":
            if (
                payload["appointment_time"] not in APPOINTMENT_SLOTS
                or not appointment_time_is_future(
                    date.fromisoformat(payload["appointment_date"]), payload["appointment_time"]
                )
                or not doctor_available_on(
                    db, payload["doctor_id"], date.fromisoformat(payload["appointment_date"])
                )
                or not appointment_slot_available(
                    db, payload["doctor_id"], payload["appointment_date"], payload["appointment_time"],
                    exclude_action_id=action_id,
                )
            ):
                return jsonify(error="This appointment slot is no longer available. Choose another slot."), 409
            db.execute("INSERT INTO appointments(user_id,doctor_id,appointment_date,appointment_time,reason,status,created_at) VALUES(?,?,?,?,?,'Scheduled',?)",
                       (current_user(), payload["doctor_id"], payload["appointment_date"], payload["appointment_time"], payload.get("reason", ""), now()))
        elif kind == "update_appointment":
            existing = db.execute(
                "SELECT doctor_id FROM appointments WHERE id=? AND user_id=?",
                (payload["id"], current_user()),
            ).fetchone()
            if not existing:
                return jsonify(error="Appointment not found."), 404
            if (
                payload["appointment_time"] not in APPOINTMENT_SLOTS
                or not appointment_time_is_future(
                    date.fromisoformat(payload["appointment_date"]), payload["appointment_time"]
                )
                or not doctor_available_on(
                    db, existing["doctor_id"], date.fromisoformat(payload["appointment_date"])
                )
                or not appointment_slot_available(
                    db, existing["doctor_id"], payload["appointment_date"], payload["appointment_time"],
                    exclude_id=payload["id"], exclude_action_id=action_id,
                )
            ):
                return jsonify(error="This appointment slot is no longer available. Choose another slot."), 409
            db.execute("UPDATE appointments SET appointment_date=?,appointment_time=? WHERE id=? AND user_id=?",
                       (payload["appointment_date"], payload["appointment_time"], payload["id"], current_user()))
        elif kind == "cancel_appointment":
            db.execute("UPDATE appointments SET status='Cancelled' WHERE id=? AND user_id=?", (payload["id"], current_user()))
        else:
            return jsonify(error="Unsupported confirmation action."), 400
        db.execute("UPDATE pending_actions SET status='approved' WHERE id=?", (action_id,))
    return jsonify(ok=True, status="approved", message="Your confirmed change has been saved.")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG") == "1")
