# الوحدة الثانية — مواضع المواد الأربع من سجل الجولات الإلحاقي فقط.
# لا صفوف طلاب أو منسوبين جديدة. لا أسماء ولا هوية ولا جوال ولا بريد على المسار العام.
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException

from .database import connect
from .student_activity_ticket_api import (
    PROGRAMS,
    SUBJECTS,
    _clean_round,
    _iso,
    _portal_student,
    _staff_user,
    ensure_tables,
    issue_ticket,
    reject_public_pii,
    to_eastern,
    western_digits,
)

router = APIRouter(tags=["student-subject-positions"])

MASTERY_THRESHOLD = 0.70
SUBJECT_ORDER = ("الرياضيات", "العلوم", "اللغة العربية")
READING_ALIASES = {
    "قراءة": "اللغة العربية",
    "القراءة": "اللغة العربية",
    "قراءة نافس": "اللغة العربية",
    "نافس قراءة": "اللغة العربية",
    "reading": "اللغة العربية",
    "Reading": "اللغة العربية",
}
SUBJECT_MAP = {**SUBJECTS, **READING_ALIASES}
PII_KEYS = ("name", "email", "mobile", "phone", "national_id", "student_nid", "display_name", "password_hash")


def _normalize_subject(raw: Any) -> str:
    text = str(raw or "").strip()
    return SUBJECT_MAP.get(text, "")


def ensure_score_columns(connection: sqlite3.Connection) -> None:
    ensure_tables(connection)
    try:
        existing = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(student_activity_ledger)").fetchall()
        }
    except sqlite3.Error:
        return
    if "correct_count" not in existing:
        connection.execute("ALTER TABLE student_activity_ledger ADD COLUMN correct_count INTEGER")
    if "total_count" not in existing:
        connection.execute("ALTER TABLE student_activity_ledger ADD COLUMN total_count INTEGER")


def _has_score_columns(connection: sqlite3.Connection) -> bool:
    try:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(student_activity_ledger)").fetchall()
        }
    except sqlite3.Error:
        return False
    return "correct_count" in columns and "total_count" in columns


def _int_count(value: Any) -> int | None:
    text = western_digits(value).strip()
    if not text:
        return None
    try:
        number = int(float(text))
    except (TypeError, ValueError):
        return None
    if number < 0:
        raise HTTPException(status_code=400, detail="العدد لا يكون سالباً.")
    return number


def _parse_scores(payload: dict[str, Any]) -> tuple[int | None, int | None]:
    correct = _int_count(
        payload.get("correct_count", payload.get("correct", payload.get("الصحيح")))
    )
    total = _int_count(
        payload.get("total_count", payload.get("total", payload.get("المجموع")))
    )
    if correct is None or total is None:
        return None, None
    if total == 0:
        raise HTTPException(status_code=400, detail="عدد الأسئلة مطلوب.")
    if correct > total:
        raise HTTPException(status_code=400, detail="الصحيح لا يتجاوز المجموع.")
    return correct, total


def _empty_num() -> dict[str, Any]:
    return {"value": None, "value_ar": ""}


def _num_pack(value: float | int | None, *, percent: bool = False, points: bool = False) -> dict[str, Any]:
    if value is None:
        return _empty_num()
    if isinstance(value, float) and value.is_integer():
        shown = int(value)
    else:
        shown = value
    text = to_eastern(str(shown)).replace(".", "٫").replace("%", "٪")
    if percent:
        text = text + "٪"
    if points:
        text = text + " نقطة"
    return {"value": shown, "value_ar": text}


def _rate(correct: int, total: int) -> float | None:
    if total <= 0:
        return None
    return correct / total


def _round_rate(row: dict[str, Any]) -> float | None:
    correct = row.get("correct_count")
    total = row.get("total_count")
    if correct is None or total is None:
        return None
    try:
        return _rate(int(correct), int(total))
    except (TypeError, ValueError):
        return None


def _ledger_rows(connection: sqlite3.Connection, ticket: str | None = None) -> list[dict[str, Any]]:
    ensure_score_columns(connection)
    scored = _has_score_columns(connection)
    if scored:
        sql = """
            SELECT id, ticket, subject, program, class_label, round_time, activity_key, created_at,
                   correct_count, total_count
            FROM student_activity_ledger
        """
    else:
        sql = """
            SELECT id, ticket, subject, program, class_label, round_time, activity_key, created_at
            FROM student_activity_ledger
        """
    params: tuple = ()
    if ticket:
        sql += " WHERE ticket = ?"
        params = (ticket,)
    sql += " ORDER BY id ASC"
    try:
        raw = connection.execute(sql, params).fetchall()
    except sqlite3.Error:
        return []
    rows: list[dict[str, Any]] = []
    for item in raw:
        subject = _normalize_subject(item[2]) or str(item[2] or "")
        if subject not in SUBJECT_ORDER:
            continue
        program = PROGRAMS.get(str(item[3] or "").strip(), str(item[3] or "").strip())
        if program not in PROGRAMS:
            continue
        correct = item[8] if scored and len(item) > 8 else None
        total = item[9] if scored and len(item) > 9 else None
        rows.append(
            {
                "id": int(item[0]),
                "ticket": str(item[1]),
                "subject": subject,
                "program": program,
                "class_label": str(item[4]),
                "round_time": str(item[5]),
                "activity_key": str(item[6]),
                "created_at": str(item[7]),
                "correct_count": None if correct is None else int(correct),
                "total_count": None if total is None else int(total),
            }
        )
    return rows


def _skill_stats(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    skills: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = str(row.get("program") or "").strip()
        if name not in PROGRAMS:
            continue
        bucket = skills.setdefault(
            name,
            {"correct": 0, "total": 0, "rounds": 0, "scored": []},
        )
        bucket["rounds"] += 1
        rate = _round_rate(row)
        if rate is None:
            continue
        bucket["correct"] += int(row["correct_count"])
        bucket["total"] += int(row["total_count"])
        bucket["scored"].append(rate)
    return skills


def _consecutive_below(rates: list[float | None]) -> tuple[bool, bool]:
    scored = [rate for rate in rates if rate is not None]
    if not scored:
        return False, False
    last_gap = scored[-1] < MASTERY_THRESHOLD
    if not last_gap:
        return False, False
    if len(scored) == 1:
        return True, False
    prior_gap = scored[-2] < MASTERY_THRESHOLD
    if prior_gap:
        return False, True
    return True, False


def _trend_word(rates: list[float | None]) -> str:
    scored = [rate for rate in rates if rate is not None]
    if not scored:
        return ""
    last_gap = scored[-1] < MASTERY_THRESHOLD
    if len(scored) == 1:
        return "مستجد"
    prior_gap = scored[-2] < MASTERY_THRESHOLD
    if last_gap == prior_gap:
        return "مستمر"
    return "مستجد"


def _consecutive_mastery(rates: list[float | None]) -> bool:
    scored = [rate for rate in rates if rate is not None]
    if len(scored) < 2:
        return False
    return scored[-1] >= MASTERY_THRESHOLD and scored[-2] >= MASTERY_THRESHOLD


def _skill_stable(rates: list[float]) -> bool:
    if len(rates) < 2:
        return False
    return rates[-1] >= MASTERY_THRESHOLD and rates[-2] >= MASTERY_THRESHOLD


def _subject_pack(label: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    scored_rows = [row for row in rows if _round_rate(row) is not None]
    round_count = len(rows)
    correct = sum(int(row["correct_count"]) for row in scored_rows)
    total = sum(int(row["total_count"]) for row in scored_rows)
    rate = _rate(correct, total) if scored_rows else None
    gap_width = None if rate is None else max(0.0, MASTERY_THRESHOLD - rate)
    skills = _skill_stats(rows)
    strength_name = ""
    gap_name = ""
    widest = -1.0
    best_strength: tuple[int, float] = (-1, -1.0)
    has_strength = False
    for name, bucket in skills.items():
        skill_rate = _rate(int(bucket["correct"]), int(bucket["total"])) if bucket["total"] else None
        if skill_rate is None:
            continue
        if skill_rate >= MASTERY_THRESHOLD:
            has_strength = True
            rank = (1 if _skill_stable(bucket["scored"]) else 0, skill_rate)
            if rank > best_strength:
                best_strength = rank
                strength_name = name
        skill_gap = max(0.0, MASTERY_THRESHOLD - skill_rate)
        if skill_gap > 0 and skill_gap > widest:
            widest = skill_gap
            gap_name = name
    subject_rates = [_round_rate(row) for row in rows]
    _, ongoing = _consecutive_below(subject_rates)
    trend = _trend_word(subject_rates)
    action = ""
    mastery_stable = _consecutive_mastery(subject_rates)
    if ongoing:
        action = "معالجة"
    elif mastery_stable:
        action = "تكريم"
    elif has_strength and not gap_name:
        action = "إثراء"
    rate_pct = None if rate is None else round(rate * 100, 1)
    gap_pts = None if gap_width is None else round(gap_width * 100, 1)
    empty = not rows
    gap_cell = gap_name
    if scored_rows and not gap_name and gap_pts == 0:
        gap_cell = _num_pack(0, points=True)["value_ar"]
    return {
        "key": label,
        "label": label,
        "programs": list(PROGRAMS.keys()),
        "correct_rate": _num_pack(rate_pct, percent=True),
        "gap_width": _num_pack(gap_pts, points=True),
        "round_count": _num_pack(None if empty else round_count),
        "positions": {
            "القوة": strength_name,
            "الفجوة": gap_cell,
            "الاتجاه": trend,
            "الفعل الواحد": action,
        },
        "graphic": {
            "bar": 0 if rate_pct is None else max(0, min(100, rate_pct)),
            "trend": trend,
            "action": action,
        },
    }


def _strip_pii(node: Any) -> None:
    if isinstance(node, dict):
        for key in list(node.keys()):
            if str(key).lower() in PII_KEYS:
                raise HTTPException(status_code=500, detail="حُجب حقل محظور.")
            _strip_pii(node[key])
    elif isinstance(node, list):
        for item in node:
            _strip_pii(item)


def _specialty_for(connection: sqlite3.Connection, national_id: str) -> str:
    identity = str(national_id or "").strip()
    if not identity:
        return ""
    for sql in (
        "SELECT specialty FROM users WHERE national_id = ? LIMIT 1",
        "SELECT specialty FROM noor_staff WHERE national_id = ? LIMIT 1",
    ):
        try:
            row = connection.execute(sql, (identity,)).fetchone()
        except sqlite3.Error:
            continue
        if row and str(row[0] or "").strip():
            return str(row[0]).strip()
    return ""


def _teacher_subject(raw: str) -> str:
    text = str(raw or "").strip()
    mapped = _normalize_subject(text)
    if mapped:
        return mapped
    if "رياض" in text:
        return "الرياضيات"
    if "علوم" in text:
        return "العلوم"
    if any(part in text for part in ("عربي", "قراء", "لغة")):
        return "اللغة العربية"
    return ""


def _staff_scope(user: dict[str, Any], connection: sqlite3.Connection) -> dict[str, str]:
    role = str(user.get("role") or "")
    roles = [str(item or "") for item in (user.get("roles") or [])]
    blob = " ".join([role, *roles])
    if "مدير النظام" in blob:
        return {"kind": "aggregate", "subject": ""}
    if role.startswith("مدير") or any(item.startswith("مدير") for item in roles):
        return {"kind": "aggregate", "subject": ""}
    if "معلم" in blob:
        subject = _teacher_subject(_specialty_for(connection, str(user.get("id") or "")))
        return {"kind": "subject", "subject": subject}
    return {"kind": "empty", "subject": ""}


def build_positions(
    connection: sqlite3.Connection,
    *,
    ticket: str | None,
    scope: dict[str, str],
) -> dict[str, Any]:
    ensure_score_columns(connection)
    if scope.get("kind") == "empty":
        rows: list[dict[str, Any]] = []
    else:
        rows = _ledger_rows(connection, ticket)
    wanted = list(SUBJECT_ORDER)
    if scope.get("kind") == "subject":
        subject = str(scope.get("subject") or "")
        wanted = [subject] if subject in SUBJECT_ORDER else []
        rows = [row for row in rows if row["subject"] in wanted]
    grouped: dict[str, list[dict[str, Any]]] = {label: [] for label in wanted}
    for row in rows:
        grouped.setdefault(row["subject"], []).append(row)
    subjects = [_subject_pack(label, grouped.get(label) or []) for label in wanted]
    pack = {
        "ok": True,
        "school": "متوسطة سعد بن الربيع الأنصاري",
        "threshold": MASTERY_THRESHOLD,
        "threshold_ar": to_eastern(int(MASTERY_THRESHOLD * 100)) + "٪",
        "scope": scope.get("kind") or "line",
        "subjects": subjects,
    }
    _strip_pii(pack)
    return pack


def append_scored_round(
    connection: sqlite3.Connection, ticket: str, payload: dict[str, Any]
) -> dict[str, Any]:
    ensure_score_columns(connection)
    body = dict(payload or {})
    mapped = _normalize_subject(body.get("subject"))
    if mapped:
        body["subject"] = mapped
    fields = _clean_round(body)
    correct, total = _parse_scores(body)
    created = _iso()
    connection.execute(
        """
        INSERT INTO student_activity_ledger(
            ticket, subject, program, class_label, round_time, activity_key, created_at,
            correct_count, total_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ticket,
            fields["subject"],
            fields["program"],
            fields["class_label"],
            fields["round_time"],
            fields["activity_key"],
            created,
            correct,
            total,
        ),
    )
    return fields


@router.get("/api/portal/student-activity/positions")
def portal_student_positions(x_portal_token: str = Header(default="")):
    session = _portal_student(x_portal_token)
    connection = connect()
    try:
        issued = issue_ticket(connection, session["token"], session.get("student_nid") or "")
        pack = build_positions(
            connection,
            ticket=issued["ticket"],
            scope={"kind": "line", "subject": ""},
        )
        pack["ticket"] = issued["ticket"]
        _strip_pii(pack)
        connection.commit()
        return pack
    finally:
        connection.close()


@router.post("/api/portal/student-activity/positions/round")
def portal_append_scored_round(
    body: dict[str, Any] = Body(default_factory=dict),
    x_portal_token: str = Header(default=""),
):
    reject_public_pii(body)
    session = _portal_student(x_portal_token)
    connection = connect()
    try:
        issued = issue_ticket(connection, session["token"], session.get("student_nid") or "")
        append_scored_round(connection, issued["ticket"], body if isinstance(body, dict) else {})
        pack = build_positions(
            connection,
            ticket=issued["ticket"],
            scope={"kind": "line", "subject": ""},
        )
        pack["ticket"] = issued["ticket"]
        _strip_pii(pack)
        connection.commit()
        return pack
    finally:
        connection.close()


@router.get("/api/session/student-activity/positions")
def session_student_positions(x_session_token: str = Header(default="")):
    user = _staff_user(x_session_token)
    connection = connect()
    try:
        scope = _staff_scope(user, connection)
        return build_positions(connection, ticket=None, scope=scope)
    finally:
        connection.close()
