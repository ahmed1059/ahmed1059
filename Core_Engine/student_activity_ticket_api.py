# الوحدة الأولى — تذكرة جلسة مبهمة وسجل جولات بالإضافة فقط على النسخة العامة.
# لا يُكتب بريد وزاري ولا جوال ولا اسم ولا هوية في جدولي التذكرة والسجل.
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException

from .database import connect

router = APIRouter(tags=["student-activity-ticket"])

EASTERN = "٠١٢٣٤٥٦٧٨٩"
WESTERN = "0123456789"
_DIGIT_TRANS = str.maketrans(EASTERN, WESTERN)

SUBJECTS = {
    "رياضيات": "الرياضيات",
    "الرياضيات": "الرياضيات",
    "علوم": "العلوم",
    "العلوم": "العلوم",
    "لغة عربية": "اللغة العربية",
    "اللغة العربية": "اللغة العربية",
}
PROGRAMS = {
    "قارئ الحصيف": "قارئ الحصيف",
    "تحدي الأرقام": "تحدي الأرقام",
    "محاكاة نافس": "محاكاة نافس",
}
PII_REJECT = "رُفضت الحمولة لأنها تحتوي اسمًا أو بريدًا أو جوالًا."
TICKET_PREFIX = "sat_"
TICKET_SALT = "student-activity-ticket-v1|"

FORBIDDEN_KEYS = frozenset(
    {
        "name",
        "display_name",
        "student_name",
        "full_name",
        "first_name",
        "last_name",
        "الاسم",
        "اسم",
        "اسم_الطالب",
        "email",
        "e_mail",
        "mail",
        "ministry_email",
        "البريد",
        "البريد_الوزاري",
        "mobile",
        "phone",
        "telephone",
        "guardian_phone",
        "الجوال",
        "الهاتف",
        "رقم_الجوال",
        "national_id",
        "student_nid",
        "nid",
        "الهوية",
        "رقم_الهوية",
    }
)
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
MOBILE_RE = re.compile(r"(?<!\d)(?:\+?9665\d{8}|05\d{8}|5\d{8})(?!\d)")

SCHEMA = """
CREATE TABLE IF NOT EXISTS student_activity_tickets (
    ticket TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS student_activity_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket TEXT NOT NULL,
    subject TEXT NOT NULL,
    program TEXT NOT NULL,
    class_label TEXT NOT NULL,
    round_time TEXT NOT NULL,
    activity_key TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_student_activity_ledger_ticket
    ON student_activity_ledger(ticket, id);
CREATE TRIGGER IF NOT EXISTS student_activity_ledger_no_update
BEFORE UPDATE ON student_activity_ledger
BEGIN
    SELECT RAISE(ABORT, 'append-only');
END;
CREATE TRIGGER IF NOT EXISTS student_activity_ledger_no_delete
BEFORE DELETE ON student_activity_ledger
BEGIN
    SELECT RAISE(ABORT, 'append-only');
END;
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime | None = None) -> str:
    return (moment or _now()).replace(microsecond=0).isoformat()


def to_eastern(value: Any) -> str:
    text = str("" if value is None else value)
    return "".join(EASTERN[int(ch)] if ch.isdigit() else ch for ch in text)


def western_digits(value: Any) -> str:
    return str("" if value is None else value).translate(_DIGIT_TRANS)


def ensure_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)


def opaque_ticket(session_token: str) -> str:
    raw = TICKET_SALT + str(session_token or "")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return TICKET_PREFIX + digest[:32]


def _norm_key(key: Any) -> str:
    return str(key or "").strip().lower().replace("-", "_").replace(" ", "_")


def payload_has_pii(payload: Any) -> bool:
    stack: list[Any] = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if _norm_key(key) in FORBIDDEN_KEYS:
                    return True
                stack.append(value)
        elif isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, str):
            text = western_digits(node).strip()
            if not text:
                continue
            if EMAIL_RE.search(text) or "@" in text:
                return True
            compact = re.sub(r"[\s\-()]", "", text)
            if MOBILE_RE.search(compact):
                return True
    return False


def reject_public_pii(payload: Any) -> None:
    if payload_has_pii(payload):
        raise HTTPException(status_code=400, detail=PII_REJECT)


def _staff_user(token: str) -> dict:
    from .access import require_user

    try:
        return require_user(str(token or "").strip())
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


def _portal_student(token: str) -> dict:
    from .portal_session_api import _require_portal

    return _require_portal(token, ("student",))


def _lookup_password_hash(connection: sqlite3.Connection, student_nid: str) -> str:
    nid = str(student_nid or "").strip()
    if not nid:
        return ""
    try:
        row = connection.execute(
            "SELECT password_hash FROM portal_credentials WHERE student_nid = ? LIMIT 1",
            (nid,),
        ).fetchone()
    except sqlite3.Error:
        return ""
    if not row:
        return ""
    return str(row[0] or "")


def issue_ticket(connection: sqlite3.Connection, session_token: str, student_nid: str = "") -> dict[str, Any]:
    ensure_tables(connection)
    ticket = opaque_ticket(session_token)
    created = _iso()
    password_hash = _lookup_password_hash(connection, student_nid)
    connection.execute(
        """
        INSERT INTO student_activity_tickets(ticket, password_hash, created_at)
        VALUES (?, ?, ?)
        ON CONFLICT(ticket) DO NOTHING
        """,
        (ticket, password_hash, created),
    )
    if password_hash:
        connection.execute(
            """
            UPDATE student_activity_tickets
            SET password_hash = ?
            WHERE ticket = ? AND TRIM(password_hash) = ''
            """,
            (password_hash, ticket),
        )
    row = connection.execute(
        "SELECT ticket, password_hash, created_at FROM student_activity_tickets WHERE ticket = ? LIMIT 1",
        (ticket,),
    ).fetchone()
    stored_hash = str(row[1] or "") if row else password_hash
    return {
        "ticket": ticket,
        "has_password_hash": bool(stored_hash),
        "created_at": str(row[2] if row else created),
        "created_at_ar": to_eastern(row[2] if row else created),
    }


def activity_key(subject: str, program: str, class_label: str, round_time: str) -> str:
    return "|".join((subject, program, class_label, round_time))


def _clean_round(payload: dict[str, Any]) -> dict[str, str]:
    subject_raw = str(payload.get("subject") or "").strip()
    program_raw = str(payload.get("program") or "").strip()
    class_label = str(payload.get("class_label") or payload.get("class") or "").strip()
    round_time = str(payload.get("round_time") or payload.get("time") or "").strip()
    subject = SUBJECTS.get(subject_raw)
    program = PROGRAMS.get(program_raw)
    if not subject:
        raise HTTPException(status_code=400, detail="المادة غير مسموحة.")
    if not program:
        raise HTTPException(status_code=400, detail="البرنامج غير مسموح.")
    if not class_label:
        raise HTTPException(status_code=400, detail="الصف مطلوب.")
    if not round_time:
        round_time = _iso()
    return {
        "subject": subject,
        "program": program,
        "class_label": class_label,
        "round_time": round_time,
        "activity_key": activity_key(subject, program, class_label, round_time),
    }


def append_round(connection: sqlite3.Connection, ticket: str, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_tables(connection)
    fields = _clean_round(payload)
    created = _iso()
    cursor = connection.execute(
        """
        INSERT INTO student_activity_ledger(
            ticket, subject, program, class_label, round_time, activity_key, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ticket,
            fields["subject"],
            fields["program"],
            fields["class_label"],
            fields["round_time"],
            fields["activity_key"],
            created,
        ),
    )
    return _row_public(
        (
            cursor.lastrowid,
            ticket,
            fields["subject"],
            fields["program"],
            fields["class_label"],
            fields["round_time"],
            fields["activity_key"],
            created,
        )
    )


def _row_public(row: tuple) -> dict[str, Any]:
    return {
        "id": int(row[0]),
        "id_ar": to_eastern(row[0]),
        "ticket": str(row[1]),
        "subject": str(row[2]),
        "program": str(row[3]),
        "class_label": str(row[4]),
        "class_label_ar": to_eastern(row[4]),
        "round_time": str(row[5]),
        "round_time_ar": to_eastern(row[5]),
        "activity_key": str(row[6]),
        "activity_key_ar": to_eastern(row[6]),
        "created_at": str(row[7]),
        "created_at_ar": to_eastern(row[7]),
    }


def list_ledger(connection: sqlite3.Connection, ticket: str | None = None) -> list[dict[str, Any]]:
    ensure_tables(connection)
    if ticket:
        rows = connection.execute(
            """
            SELECT id, ticket, subject, program, class_label, round_time, activity_key, created_at
            FROM student_activity_ledger
            WHERE ticket = ?
            ORDER BY id ASC
            """,
            (ticket,),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT id, ticket, subject, program, class_label, round_time, activity_key, created_at
            FROM student_activity_ledger
            ORDER BY id ASC
            """
        ).fetchall()
    return [_row_public(row) for row in rows]


def ticket_pack(connection: sqlite3.Connection, session_token: str, student_nid: str = "") -> dict[str, Any]:
    issued = issue_ticket(connection, session_token, student_nid)
    rows = list_ledger(connection, issued["ticket"])
    return {
        "ticket": issued["ticket"],
        "has_password_hash": issued["has_password_hash"],
        "created_at": issued["created_at"],
        "created_at_ar": issued["created_at_ar"],
        "count": len(rows),
        "count_ar": to_eastern(len(rows)),
        "rows": rows,
    }


def _public_ticket_response(connection: sqlite3.Connection, session: dict) -> dict[str, Any]:
    pack = ticket_pack(connection, session["token"], session.get("student_nid") or "")
    connection.commit()
    return pack


@router.get("/api/portal/student-activity/ticket")
def portal_student_activity_ticket(x_portal_token: str = Header(default="")):
    session = _portal_student(x_portal_token)
    connection = connect()
    try:
        return _public_ticket_response(connection, session)
    finally:
        connection.close()


@router.get("/api/portal/student-activity/ledger")
def portal_student_activity_ledger(x_portal_token: str = Header(default="")):
    session = _portal_student(x_portal_token)
    connection = connect()
    try:
        return _public_ticket_response(connection, session)
    finally:
        connection.close()


@router.post("/api/portal/student-activity/ledger")
def portal_append_student_activity(
    body: dict[str, Any] = Body(default_factory=dict),
    x_portal_token: str = Header(default=""),
):
    reject_public_pii(body)
    session = _portal_student(x_portal_token)
    connection = connect()
    try:
        issued = issue_ticket(connection, session["token"], session.get("student_nid") or "")
        row = append_round(connection, issued["ticket"], body if isinstance(body, dict) else {})
        rows = list_ledger(connection, issued["ticket"])
        connection.commit()
        return {
            "ticket": issued["ticket"],
            "has_password_hash": issued["has_password_hash"],
            "appended": row,
            "count": len(rows),
            "count_ar": to_eastern(len(rows)),
            "rows": rows,
        }
    finally:
        connection.close()


@router.get("/api/session/student-activity/ledger")
def session_student_activity_ledger(x_session_token: str = Header(default="")):
    _staff_user(x_session_token)
    connection = connect()
    try:
        rows = list_ledger(connection)
        return {
            "count": len(rows),
            "count_ar": to_eastern(len(rows)),
            "rows": rows,
        }
    finally:
        connection.close()
