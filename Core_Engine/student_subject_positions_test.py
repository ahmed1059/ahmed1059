# الوحدة الثانية — مواضع المواد من السجل الإلحاقي، بلا اختراع وبلا صفوف جديدة على القاعدة الحية.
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
TEMP_DB = Path(tempfile.mkdtemp(prefix="ssp-unit2-")) / "trial.db"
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
)
from Core_Engine.student_subject_positions_api import (
    MASTERY_THRESHOLD,
    portal_append_scored_round,
    portal_student_positions,
    session_student_positions,
)

FORBIDDEN_FILES = (
    "Print_Canvas/js/erp-nav.js",
    "Print_Canvas/js/erp-suite.js",
    "Print_Canvas/dashboard.html",
    "Print_Canvas/js/dashboard.js",
    "Print_Canvas/js/official-frame-core.js",
    "School_Data/school_1059.db",
)
STUDENT_TOKEN = "ssp-unit2-student"
OTHER_TOKEN = "ssp-unit2-other"
TEACHER_TOKEN = "ssp-unit2-teacher"
PRINCIPAL_TOKEN = "ssp-unit2-principal"
OWNER_TOKEN = "ssp-unit2-owner"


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
            CREATE TABLE IF NOT EXISTS noor_staff (
                national_id TEXT,
                name TEXT,
                role TEXT,
                specialty TEXT,
                is_deleted INTEGER DEFAULT 0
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
            CREATE TABLE IF NOT EXISTS portal_ssot_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            INSERT OR REPLACE INTO portal_ssot_meta(key, value) VALUES ('synced_at', '2026-01-01T00:00:00');
            CREATE TABLE IF NOT EXISTS school_settings (
                id INTEGER PRIMARY KEY,
                school_name TEXT
            );
            CREATE TABLE IF NOT EXISTS committee_seat (
                id INTEGER PRIMARY KEY,
                committee_id TEXT
            );
            """
        )
        created = datetime.now(timezone.utc).replace(microsecond=0)
        expires = created + timedelta(hours=8)
        for token, nid in ((STUDENT_TOKEN, "0000000000"), (OTHER_TOKEN, "0000000001")):
            connection.execute(
                """
                INSERT INTO portal_sessions(
                    token, actor_type, actor_key, student_nid, display_name, payload_json, created_at, expires_at
                ) VALUES (?, 'student', ?, ?, '', '{}', ?, ?)
                """,
                (token, "ticket-" + nid, nid, created.isoformat(), expires.isoformat()),
            )
        hashed = hash_password("unit2-staff-ok")
        staff = (
            ("2000000001", "مدير النظام", "", OWNER_TOKEN),
            ("2000000002", "مدير المدرسة", "", PRINCIPAL_TOKEN),
            ("2000000003", "معلم", "رياضيات", TEACHER_TOKEN),
        )
        for nid, role, specialty, token in staff:
            connection.execute(
                """
                INSERT INTO users(national_id, name, role, specialty, password_hash, failed_attempts, is_active)
                VALUES (?, '', ?, ?, ?, 0, 1)
                """,
                (nid, role, specialty, hashed),
            )
            connection.execute(
                "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, ?, ?, 0)",
                (token, nid, created.isoformat(sep=" ")),
            )
        connection.commit()
    finally:
        connection.close()


def _blob(connection: sqlite3.Connection) -> str:
    tickets = connection.execute(
        "SELECT ticket, password_hash, created_at FROM student_activity_tickets"
    ).fetchall()
    ledger = connection.execute("SELECT * FROM student_activity_ledger").fetchall()
    return str(tickets) + str(ledger)


def _subject(pack: dict, label: str) -> dict:
    for item in pack.get("subjects") or []:
        if item.get("label") == label:
            return item
    return {}


def main() -> int:
    errors: list[str] = []
    live_before = _sha(LIVE) if LIVE.is_file() else ""
    _seed()

    try:
        portal_student_positions(x_portal_token="")
        errors.append("empty portal token must 401")
    except HTTPException as error:
        if error.status_code != 401:
            errors.append(f"empty portal token status {error.status_code}")

    try:
        session_student_positions(x_session_token="")
        errors.append("empty staff token must 401")
    except HTTPException as error:
        if error.status_code != 401:
            errors.append(f"empty staff token status {error.status_code}")

    empty = portal_student_positions(x_portal_token=STUDENT_TOKEN)
    if empty.get("ticket") and not str(empty.get("ticket")).startswith("sat_"):
        errors.append("ticket not opaque")
    if any(key in empty for key in ("name", "email", "mobile", "national_id", "student_nid")):
        errors.append("empty pack leaked pii key")
    subjects = empty.get("subjects") or []
    if [row.get("label") for row in subjects] != ["الرياضيات", "العلوم", "اللغة العربية"]:
        errors.append(f"empty subjects { [row.get('label') for row in subjects] }")
    for row in subjects:
        if row.get("correct_rate", {}).get("value") is not None:
            errors.append(f"invented rate for {row.get('label')}")
        if row.get("gap_width", {}).get("value") is not None:
            errors.append(f"invented gap for {row.get('label')}")
        if row.get("round_count", {}).get("value") is not None:
            errors.append(f"invented rounds for {row.get('label')}")
        positions = row.get("positions") or {}
        if any(positions.get(key) for key in ("القوة", "الفجوة", "الاتجاه", "الفعل الواحد")):
            errors.append(f"invented positions for {row.get('label')}: {positions}")

    dirty = {
        "subject": "رياضيات",
        "program": "تحدي الأرقام",
        "class": "٣/١",
        "correct": 8,
        "total": 10,
        "name": "طالب تجريبي",
    }
    try:
        portal_append_scored_round(body=dict(dirty), x_portal_token=STUDENT_TOKEN)
        errors.append("pii payload accepted")
    except HTTPException as error:
        if error.status_code != 400:
            errors.append(f"pii status {error.status_code}")
        if str(error.detail) != PII_REJECT:
            errors.append(f"pii detail {error.detail}")

    after_reject = portal_student_positions(x_portal_token=STUDENT_TOKEN)
    if any((row.get("round_count") or {}).get("value") for row in after_reject.get("subjects") or []):
        errors.append("pii reject wrote a ledger row")

    portal_append_student_activity(
        body={"subject": "علوم", "program": "محاكاة نافس", "class": "٣/١", "time": "الحصة الأولى"},
        x_portal_token=STUDENT_TOKEN,
    )
    unscored = portal_student_positions(x_portal_token=STUDENT_TOKEN)
    science = _subject(unscored, "العلوم")
    if (science.get("round_count") or {}).get("value") != 1:
        errors.append(f"unscored round count {science.get('round_count')}")
    if (science.get("correct_rate") or {}).get("value") is not None:
        errors.append("unscored round invented a rate")
    if (science.get("positions") or {}).get("الفعل الواحد"):
        errors.append("unscored round invented an action")

    honor = portal_append_scored_round(
        body={
            "subject": "رياضيات",
            "program": "تحدي الأرقام",
            "class": "٣/١",
            "time": "الحصة الثانية",
            "correct": "٩",
            "total": "١٠",
        },
        x_portal_token=STUDENT_TOKEN,
    )
    honor = portal_append_scored_round(
        body={
            "subject": "رياضيات",
            "program": "تحدي الأرقام",
            "class": "٣/١",
            "time": "الحصة الثالثة",
            "correct": 8,
            "total": 10,
        },
        x_portal_token=STUDENT_TOKEN,
    )
    math = _subject(honor, "الرياضيات")
    if (math.get("round_count") or {}).get("value") != 2:
        errors.append(f"math rounds {math.get('round_count')}")
    if (math.get("correct_rate") or {}).get("value") != 85.0:
        errors.append(f"math rate {math.get('correct_rate')}")
    if (math.get("correct_rate") or {}).get("value_ar") != "٨٥٪":
        errors.append(f"math rate ar {math.get('correct_rate')}")
    if "%" in str((math.get("correct_rate") or {}).get("value_ar") or ""):
        errors.append(f"latin percent in math rate {(math.get('correct_rate') or {}).get('value_ar')}")
    if (math.get("gap_width") or {}).get("value") != 0:
        errors.append(f"math gap {math.get('gap_width')}")
    if (math.get("gap_width") or {}).get("value_ar") != "٠ نقطة":
        errors.append(f"math gap ar {math.get('gap_width')}")
    if (math.get("positions") or {}).get("القوة") != "تحدي الأرقام":
        errors.append(f"math strength {math.get('positions')}")
    if (math.get("positions") or {}).get("الفجوة") != "٠ نقطة":
        errors.append(f"math gap cell {math.get('positions')}")
    if (math.get("positions") or {}).get("الاتجاه") != "مستمر":
        errors.append(f"math trend {math.get('positions')}")
    if (math.get("positions") or {}).get("الفعل الواحد") != "تكريم":
        errors.append(f"math action {math.get('positions')}")
    if MASTERY_THRESHOLD != 0.70:
        errors.append(f"threshold {MASTERY_THRESHOLD}")

    reading = portal_append_scored_round(
        body={
            "subject": "قراءة نافس",
            "program": "قارئ الحصيف",
            "class": "٣/١",
            "time": "الحصة الرابعة",
            "correct": 9,
            "total": 10,
        },
        x_portal_token=STUDENT_TOKEN,
    )
    arabic = _subject(reading, "اللغة العربية")
    if not arabic:
        errors.append("nafs reading was not shown as اللغة العربية")
    if (arabic.get("round_count") or {}).get("value") != 1:
        errors.append(f"arabic rounds {arabic.get('round_count')}")
    if (arabic.get("positions") or {}).get("القوة") != "قارئ الحصيف":
        errors.append(f"arabic strength {arabic.get('positions')}")
    if (arabic.get("positions") or {}).get("الفجوة") != "٠ نقطة":
        errors.append(f"arabic gap cell {arabic.get('positions')}")
    if (arabic.get("positions") or {}).get("الاتجاه") != "مستجد":
        errors.append(f"arabic trend {arabic.get('positions')}")
    if (arabic.get("positions") or {}).get("الفعل الواحد") != "إثراء":
        errors.append(f"arabic action {arabic.get('positions')}")
    if any(row.get("label") == "قراءة نافس" for row in reading.get("subjects") or []):
        errors.append("raw nafs reading label leaked")

    treat = portal_append_scored_round(
        body={
            "subject": "علوم",
            "program": "محاكاة نافس",
            "class": "٣/١",
            "time": "الحصة الخامسة",
            "correct": 4,
            "total": 10,
        },
        x_portal_token=STUDENT_TOKEN,
    )
    science = _subject(treat, "العلوم")
    if (science.get("positions") or {}).get("الاتجاه") != "مستجد":
        errors.append(f"science emerging trend {science.get('positions')}")
    treat = portal_append_scored_round(
        body={
            "subject": "علوم",
            "program": "محاكاة نافس",
            "class": "٣/١",
            "time": "الحصة السادسة",
            "correct": 3,
            "total": 10,
        },
        x_portal_token=STUDENT_TOKEN,
    )
    science = _subject(treat, "العلوم")
    if (science.get("positions") or {}).get("الاتجاه") != "مستمر":
        errors.append(f"science trend {science.get('positions')}")
    if (science.get("positions") or {}).get("الفعل الواحد") != "معالجة":
        errors.append(f"science action {science.get('positions')}")
    if (science.get("positions") or {}).get("القوة"):
        errors.append(f"science unexpected strength {science.get('positions')}")
    if (science.get("positions") or {}).get("الفجوة") != "محاكاة نافس":
        errors.append(f"science gap skill {science.get('positions')}")
    if (science.get("round_count") or {}).get("value") != 3:
        errors.append(f"science rounds include unscored {science.get('round_count')}")

    other_line = portal_student_positions(x_portal_token=OTHER_TOKEN)
    if any((row.get("round_count") or {}).get("value") for row in other_line.get("subjects") or []):
        errors.append("other student saw a foreign line")
    if other_line.get("ticket") == honor.get("ticket"):
        errors.append("tickets collided across students")

    teacher = session_student_positions(x_session_token=TEACHER_TOKEN)
    labels = [row.get("label") for row in teacher.get("subjects") or []]
    if labels != ["الرياضيات"]:
        errors.append(f"teacher subjects {labels}")
    if teacher.get("scope") != "subject":
        errors.append(f"teacher scope {teacher.get('scope')}")
    if any(key in teacher for key in ("name", "email", "mobile", "national_id")):
        errors.append("teacher pack leaked pii")

    principal = session_student_positions(x_session_token=PRINCIPAL_TOKEN)
    owner = session_student_positions(x_session_token=OWNER_TOKEN)
    if principal.get("scope") != "aggregate" or owner.get("scope") != "aggregate":
        errors.append(f"aggregate scope {principal.get('scope')} {owner.get('scope')}")
    principal_math = _subject(principal, "الرياضيات")
    if (principal_math.get("round_count") or {}).get("value") != 2:
        errors.append(f"principal math rounds {principal_math.get('round_count')}")
    if "ticket" in principal:
        errors.append("aggregate must not list a student ticket")

    connection = connect()
    try:
        blob = _blob(connection)
        for needle in ("طالب تجريبي", "0501234567", "student@moe.gov.sa", "unit2-staff-ok"):
            if needle in blob:
                errors.append(f"public tables stored {needle}")
        staff_n = connection.execute("SELECT COUNT(*) FROM noor_staff").fetchone()[0]
        student_n = connection.execute("SELECT COUNT(*) FROM noor_students").fetchone()[0]
        if int(staff_n or 0) != 0:
            errors.append(f"new staff rows {staff_n}")
        if int(student_n or 0) != 0:
            errors.append(f"new student rows {student_n}")
        seats = connection.execute("SELECT COUNT(*) FROM committee_seat").fetchone()[0]
        if int(seats or 0) != 0:
            errors.append(f"committee seats {seats}")
        settings = connection.execute("SELECT COUNT(*) FROM school_settings").fetchone()[0]
        if int(settings or 0) != 0:
            errors.append(f"school settings {settings}")
    finally:
        connection.close()

    app_py = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    if '"student_subject_positions_api"' not in app_py:
        errors.append("router not registered")
    js = (ROOT / "Print_Canvas" / "js" / "app-journey-student-activity.js").read_text(encoding="utf-8")
    if "localStorage" in js:
        errors.append("activity script must not use localStorage")
    if "student-positions-board" not in js and "aj-positions-root" not in js:
        errors.append("positions paint missing")
    if "aj-pos-qty" not in js:
        errors.append("rtl quantity isolate missing")
    if "aj-pos-rate" not in js or "aj-pos-sign" not in js:
        errors.append("rtl percent rate mark missing")
    if "positionHtml" not in js:
        errors.append("gap cell paint missing")
    if 'class=\\"aj-pos-rate\\" dir=\\"ltr\\"' not in js:
        errors.append("percent rate must be ltr so ٪ follows the digits")
    css = (ROOT / "Print_Canvas" / "css" / "app-journey-student-activity.css").read_text(encoding="utf-8")
    if "inline-flex" not in css or ".aj-pos-rate" not in css:
        errors.append("rtl percent flex missing")
    if "العوده" in js or "االعودة" in js:
        errors.append("back button typo in activity script")
    portal = (ROOT / "Print_Canvas" / "portal-student.html").read_text(encoding="utf-8")
    if "student-positions-board" not in portal:
        errors.append("portal positions board missing")
    html = (ROOT / "Print_Canvas" / "app-journey.html").read_text(encoding="utf-8")
    if "aj-positions-root" not in html:
        errors.append("journey positions root missing")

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
