# الوحدة الأولى — رفض الاسم/البريد/الجوال، والإضافة لا تستبدل صفاً سابقاً.
from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIVE = ROOT / "School_Data" / "school_1059.db"
TEMP_DB = Path(tempfile.mkdtemp(prefix="sat-unit1-")) / "trial.db"
os.environ["DATABASE_PATH"] = str(TEMP_DB)
os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
os.environ.pop("PORTAL_REQUIRE_SECRET", None)

from fastapi import HTTPException

from Core_Engine.access import hash_password
from Core_Engine.database import connect
from Core_Engine.portal_session_api import PORTAL_SCHEMA
from Core_Engine.student_activity_ticket_api import (
    PII_REJECT,
    portal_append_student_activity,
    portal_student_activity_ticket,
    session_student_activity_ledger,
)

FORBIDDEN_FILES = (
    "Print_Canvas/js/erp-nav.js",
    "Print_Canvas/js/erp-suite.js",
    "Print_Canvas/dashboard.html",
    "Print_Canvas/js/dashboard.js",
    "Print_Canvas/js/official-frame-core.js",
    "School_Data/school_1059.db",
)
PII_COLUMNS = ("name", "email", "ministry_email", "mobile", "phone", "national_id", "student_nid", "display_name")
TOKEN = "sat-unit1-portal-token"
STAFF_TOKEN = "sat-unit1-staff-token"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _seed() -> None:
    connection = connect()
    try:
        connection.executescript(PORTAL_SCHEMA)
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS portal_credentials (
                student_nid TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS auth_sessions (
                token TEXT PRIMARY KEY,
                national_id TEXT,
                created_at TEXT,
                limited INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS users (
                national_id TEXT PRIMARY KEY,
                name TEXT,
                role TEXT,
                specialty TEXT,
                password_hash TEXT,
                failed_attempts INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS noor_students (
                national_id TEXT,
                name TEXT,
                grade TEXT,
                classroom TEXT,
                status TEXT,
                guardian_phone TEXT,
                is_deleted INTEGER DEFAULT 0
            );
            """
        )
        created = datetime.now(timezone.utc).replace(microsecond=0)
        expires = created + timedelta(hours=8)
        connection.execute(
            """
            INSERT INTO portal_sessions(
                token, actor_type, actor_key, student_nid, display_name, payload_json, created_at, expires_at
            ) VALUES (?, 'student', ?, ?, '', '{}', ?, ?)
            """,
            (TOKEN, "ticket-actor", "0000000000", created.isoformat(), expires.isoformat()),
        )
        connection.execute(
            """
            INSERT INTO portal_credentials(student_nid, password_hash, created_at, updated_at)
            VALUES ('0000000000', ?, ?, ?)
            """,
            (hash_password("unit1-pass-ok"), created.isoformat(), created.isoformat()),
        )
        connection.execute(
            """
            INSERT INTO users(national_id, name, role, specialty, password_hash, failed_attempts, is_active)
            VALUES ('2000000001', '', 'مدير النظام', '', ?, 0, 1)
            """,
            (hash_password("staff-pass-ok"),),
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '2000000001', ?, 0)",
            (STAFF_TOKEN, created.isoformat(sep=" ")),
        )
        connection.commit()
    finally:
        connection.close()


def _ticket_table(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute("PRAGMA table_info(student_activity_tickets)").fetchall()
    return [str(row[1]) for row in rows]


def _public_blob(connection: sqlite3.Connection) -> str:
    tickets = connection.execute(
        "SELECT ticket, password_hash, created_at FROM student_activity_tickets"
    ).fetchall()
    ledger = connection.execute(
        "SELECT ticket, subject, program, class_label, round_time, activity_key FROM student_activity_ledger"
    ).fetchall()
    return str(tickets) + str(ledger)


def main() -> int:
    errors: list[str] = []
    live_before = _sha(LIVE) if LIVE.is_file() else ""
    _seed()

    try:
        portal_student_activity_ticket(x_portal_token="")
        errors.append("empty portal token must 401")
    except HTTPException as error:
        if error.status_code != 401:
            errors.append(f"empty portal token status {error.status_code}")

    try:
        session_student_activity_ledger(x_session_token="")
        errors.append("empty staff token must 401")
    except HTTPException as error:
        if error.status_code != 401:
            errors.append(f"empty staff token status {error.status_code}")

    first = portal_student_activity_ticket(x_portal_token=TOKEN)
    ticket = first.get("ticket") or ""
    if not str(ticket).startswith("sat_"):
        errors.append(f"ticket not opaque: {ticket}")
    if first.get("has_password_hash") is not True:
        errors.append("password hash from existing session was not stored")
    if "0000000000" in str(first) or "unit1-pass-ok" in str(first):
        errors.append("ticket response leaked nid or password")
    if any(key in first for key in ("name", "email", "mobile", "password_hash", "student_nid")):
        errors.append("ticket response contains pii key")

    dirty_payloads = (
        {"subject": "رياضيات", "program": "تحدي الأرقام", "class": "٣/١", "name": "طالب تجريبي"},
        {"subject": "علوم", "program": "محاكاة نافس", "class": "٣/١", "email": "student@moe.gov.sa"},
        {"subject": "لغة عربية", "program": "قارئ الحصيف", "class": "٣/١", "mobile": "0501234567"},
        {"subject": "رياضيات", "program": "تحدي الأرقام", "class": "٣/١", "time": "ولي@school.edu.sa"},
        {"subject": "رياضيات", "program": "تحدي الأرقام", "class": "٠٥٠١٢٣٤٥٦٧"},
    )
    for payload in dirty_payloads:
        try:
            portal_append_student_activity(body=dict(payload), x_portal_token=TOKEN)
            errors.append(f"pii payload accepted: {payload}")
        except HTTPException as error:
            if error.status_code != 400:
                errors.append(f"pii status {error.status_code} for {payload}")
            if str(error.detail) != PII_REJECT:
                errors.append(f"pii detail {error.detail}")

    clean = portal_append_student_activity(
        body={
            "subject": "رياضيات",
            "program": "تحدي الأرقام",
            "class": "٣/١",
            "time": "الحصة الثانية",
        },
        x_portal_token=TOKEN,
    )
    if clean.get("count") != 1:
        errors.append(f"first append count {clean.get('count')}")
    first_row = (clean.get("rows") or [{}])[0]
    first_id = first_row.get("id")
    first_key = first_row.get("activity_key")
    if first_key != "الرياضيات|تحدي الأرقام|٣/١|الحصة الثانية":
        errors.append(f"activity key {first_key}")
    if "٢" not in str(clean.get("count_ar") or "") and clean.get("count_ar") != "١":
        errors.append(f"eastern count {clean.get('count_ar')}")

    second = portal_append_student_activity(
        body={
            "subject": "علوم",
            "program": "محاكاة نافس",
            "class": "٣/١",
            "time": "الحصة الثالثة",
        },
        x_portal_token=TOKEN,
    )
    if second.get("count") != 2:
        errors.append(f"second append count {second.get('count')}")
    rows = second.get("rows") or []
    if len(rows) != 2:
        errors.append(f"ledger rows {len(rows)}")
    if rows and rows[0].get("id") != first_id:
        errors.append("first row id changed")
    if rows and rows[0].get("activity_key") != first_key:
        errors.append("first row overwritten")
    if rows and rows[1].get("subject") != "العلوم":
        errors.append("second row missing")

    connection = connect()
    try:
        columns = _ticket_table(connection)
        if columns != ["ticket", "password_hash", "created_at"]:
            errors.append(f"ticket columns {columns}")
        for column in PII_COLUMNS:
            if column in columns:
                errors.append(f"ticket pii column {column}")
        ledger_cols = [
            str(row[1])
            for row in connection.execute("PRAGMA table_info(student_activity_ledger)").fetchall()
        ]
        for column in PII_COLUMNS:
            if column in ledger_cols:
                errors.append(f"ledger pii column {column}")
        blob = _public_blob(connection)
        for needle in (
            "student@moe.gov.sa",
            "0501234567",
            "طالب تجريبي",
            "ولي@school.edu.sa",
            "ministry",
            "unit1-pass-ok",
        ):
            if needle in blob:
                errors.append(f"public tables stored {needle}")
        stored_hash = connection.execute(
            "SELECT password_hash FROM student_activity_tickets WHERE ticket = ?",
            (ticket,),
        ).fetchone()
        if not stored_hash or not stored_hash[0] or stored_hash[0] == "unit1-pass-ok":
            errors.append("password hash missing or stored in plaintext")
        snapshot = connection.execute(
            "SELECT id, subject, activity_key FROM student_activity_ledger WHERE id = ?",
            (first_id,),
        ).fetchone()
        try:
            connection.execute(
                "UPDATE student_activity_ledger SET subject = 'مطموس' WHERE id = ?",
                (first_id,),
            )
            errors.append("ledger update must abort")
        except sqlite3.Error:
            pass
        try:
            connection.execute("DELETE FROM student_activity_ledger WHERE id = ?", (first_id,))
            errors.append("ledger delete must abort")
        except sqlite3.Error:
            pass
        after = connection.execute(
            "SELECT id, subject, activity_key FROM student_activity_ledger WHERE id = ?",
            (first_id,),
        ).fetchone()
        if snapshot != after:
            errors.append("prior ledger row changed")
        count = connection.execute("SELECT COUNT(*) FROM student_activity_ledger").fetchone()[0]
        if int(count or 0) != 2:
            errors.append(f"ledger count after mutate {count}")
    finally:
        connection.close()

    app_py = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    if '"student_activity_ticket_api"' not in app_py:
        errors.append("router not registered")
    js = (ROOT / "Print_Canvas" / "js" / "app-journey-student-activity.js").read_text(encoding="utf-8")
    if "localStorage" in js:
        errors.append("activity script must not use localStorage")
    portal = (ROOT / "Print_Canvas" / "portal-student.html").read_text(encoding="utf-8")
    if "student-activity-board" not in portal:
        errors.append("portal board missing")
    html = (ROOT / "Print_Canvas" / "app-journey.html").read_text(encoding="utf-8")
    if "view-student-activity" not in html:
        errors.append("journey view missing")

    if live_before and LIVE.is_file() and _sha(LIVE) != live_before:
        errors.append("live school_1059.db was written")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
