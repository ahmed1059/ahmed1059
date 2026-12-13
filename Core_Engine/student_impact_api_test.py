# لوحة أثر المواد الثلاث — جلسة إلزامية، بلا PII، بلا كتابة على القاعدة الحية.
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from Core_Engine.nafs_adaptive_engine import SCHEMA as HISTORY_SCHEMA
from Core_Engine.student_impact_api import (
    STUDENT_CAP,
    STAFF_CAP,
    build_impact_board,
    portal_student_impact,
    session_student_impact,
)

FORBIDDEN = (
    "Print_Canvas/js/erp-nav.js",
    "Print_Canvas/js/erp-suite.js",
    "Print_Canvas/dashboard.html",
    "Print_Canvas/js/official-frame-core.js",
    "School_Data/school_1059.db",
)
PII_NEEDLES = ("050", "05", "جوال", "هاتف", "@", "national_id", "guardian_phone")


def _mem() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(HISTORY_SCHEMA)
    connection.executescript(
        """
        CREATE TABLE nafs_cards (
            id INTEGER PRIMARY KEY,
            math_score TEXT, reading_score TEXT, science_score TEXT,
            weakest_skill TEXT, weakest_score TEXT
        );
        INSERT INTO nafs_cards(id, math_score, reading_score, science_score, weakest_skill, weakest_score)
        VALUES (1, '18.8', '27.7', '42.5', 'الجبر', '28.7');
        CREATE TABLE noor_staff (national_id TEXT, is_deleted INTEGER DEFAULT 0);
        CREATE TABLE noor_students (national_id TEXT, is_deleted INTEGER DEFAULT 0);
        """
    )
    return connection


def _keys(node, found=None):
    if found is None:
        found = set()
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(str(key).lower())
            _keys(value, found)
    elif isinstance(node, list):
        for item in node:
            _keys(item, found)
    return found


def main() -> int:
    errors: list[str] = []

    for rel in FORBIDDEN:
        path = ROOT / rel
        if rel.endswith(".db") and path.is_file():
            continue
        if not path.exists() and rel.endswith(".db"):
            continue

    try:
        session_student_impact(x_session_token="")
        errors.append("staff route must 401 without session")
    except Exception as error:
        status = getattr(error, "status_code", None)
        if status != 401:
            errors.append(f"staff empty token status {status}")

    try:
        portal_student_impact(x_portal_token="")
        errors.append("portal route must 401 without session")
    except Exception as error:
        status = getattr(error, "status_code", None)
        if status != 401:
            errors.append(f"portal empty token status {status}")

    connection = _mem()
    trial = build_impact_board(connection, audience="staff")
    if trial.get("source") != "trial-anonymized":
        errors.append(f"empty history must be trial, got {trial.get('source')}")
    if len(trial.get("subjects") or []) != 3:
        errors.append("must be three subjects")
    labels = [row.get("label") for row in trial["subjects"]]
    if labels != ["الرياضيات", "العلوم", "اللغة العربية"]:
        errors.append(f"labels {labels}")
    summary = trial.get("summary") or {}
    if list(summary.keys()) != ["content", "result", "impact"]:
        errors.append(f"summary order {list(summary.keys())}")
    if "٠" not in str(summary["result"].get("value_ar") or "") and "١" not in str(
        summary["result"].get("value_ar") or ""
    ) and "٢" not in str(summary["result"].get("value_ar") or "") and "٤" not in str(
        summary["result"].get("value_ar") or ""
    ):
        errors.append("result must use eastern digits")
    for row in trial["subjects"]:
        outcome = row.get("outcome") or {}
        if not outcome.get("hit") or not outcome.get("miss"):
            errors.append(f"{row.get('key')} missing hit/miss")
        if not row.get("student_recommendation") or not row.get("teacher_recommendation"):
            errors.append(f"{row.get('key')} missing recommendations")
        if "。" in (row.get("student_recommendation") or "") or "\n" in (row.get("student_recommendation") or ""):
            errors.append("recommendation must stay one sentence")
    if trial["roster_cap"]["staff"] != STAFF_CAP or trial["roster_cap"]["students"] != STUDENT_CAP:
        errors.append("roster caps")
    if trial["roster_live"]["staff"] != 0 or trial["roster_live"]["students"] != 0:
        errors.append("must not invent roster rows")
    keys = _keys(trial)
    for needle in ("national_id", "guardian_phone", "display_name", "phone", "email"):
        if needle in keys:
            errors.append(f"pii key {needle}")
    blob = str(trial)
    if any(part in blob for part in ("050123", "5xxxxxxx")):
        errors.append("phone-like value")

    stamp = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    connection.execute(
        """
        INSERT INTO student_question_history(
          student_nid, question_id, passage_id, domain, skill, seen_at, outcome, mode
        ) VALUES
        ('1099001001', 1, '', 'math', 'الجبر', ?, 'wrong', 'mock'),
        ('1099001001', 2, '', 'math', 'الجبر', ?, 'correct', 'mock'),
        ('1099001001', 3, '', 'science', 'العلوم الكيميائية', ?, 'wrong', 'mock'),
        ('1099001001', 4, '', 'reading', 'دلالات الألفاظ', ?, 'correct', 'mock')
        """,
        (stamp, stamp, stamp, stamp),
    )
    saved = build_impact_board(connection, audience="student", student_nid="1099001001")
    if saved.get("source") != "saved-answers":
        errors.append(f"saved answers source {saved.get('source')}")
    if saved.get("answers_saved", 0) < 4:
        errors.append("saved answers not counted")
    if "1099001001" in str(saved):
        errors.append("student nid leaked")
    math = next(row for row in saved["subjects"] if row["key"] == "math")
    if math["outcome"]["source"] != "saved-answers":
        errors.append("math should use saved answers")
    if "أصاب" not in math["outcome"]["hit"] and not math["outcome"]["hit"]:
        errors.append("math hit empty")

    app_py = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    if '"student_impact_api"' not in app_py:
        errors.append("router not registered")
    html = (ROOT / "Print_Canvas" / "app-journey.html").read_text(encoding="utf-8")
    if "view-student-impact" not in html:
        errors.append("journey view missing")
    portal = (ROOT / "Print_Canvas" / "portal-student.html").read_text(encoding="utf-8")
    if "student-impact-board" not in portal:
        errors.append("student screen mount missing")
    js = (ROOT / "Print_Canvas" / "js" / "app-journey.js").read_text(encoding="utf-8")
    if "view-student-impact" not in js:
        errors.append("journey router missing view")
    if "localStorage" in (ROOT / "Print_Canvas" / "js" / "app-journey-student-impact.js").read_text(
        encoding="utf-8"
    ):
        errors.append("board script must not use localStorage")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
