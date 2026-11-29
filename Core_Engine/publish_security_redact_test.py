# ضوابط إعادة النشر: لا جداول Excel شخصية، بلا أسماء ثابتة، تعقيم SVG، وتقنيع البوابة
# تشغيل: python3 -m Core_Engine.publish_security_redact_test
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_NID_RE = re.compile(r"(?<!\d)[12]\d{9}(?!\d)")


def main() -> int:
    errors: list[str] = []
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    if "School_Data/*.xlsx" not in gitignore:
        errors.append(".gitignore must exclude School_Data/*.xlsx")

    tracked_xlsx = subprocess.check_output(
        ["git", "ls-files", "School_Data/*.xlsx"],
        cwd=str(ROOT),
        text=True,
    ).strip()
    if tracked_xlsx:
        errors.append("School_Data xlsx still tracked")

    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    for banned in (
        "نايف بن سمير",
        "محمد بن فايز",
        "خالد بن علي",
        "منور بن محمد",
        "عماش السهلي",
        "فهد حنيف",
    ):
        if banned in app_src:
            errors.append(f"app.py still embeds personal name: {banned}")
    if '"1008379958"' in app_src or "'1008379958'" in app_src:
        errors.append("app.py still hard-codes owner national id")
    if '"1009058346"' in app_src or "'1009058346'" in app_src:
        errors.append("app.py still hard-codes dual-role national id")
    if "leadership_overlay" not in app_src or "_evidence_workbook_path" not in app_src:
        errors.append("app.py must load leadership/evidence from private overlay paths")

    vi = (ROOT / "Core_Engine" / "nafs_visual_integrity.py").read_text(encoding="utf-8")
    if "def sanitize_diagram_svg" not in vi:
        errors.append("sanitize_diagram_svg missing")

    from Core_Engine.nafs_visual_integrity import sanitize_diagram_svg, prepare_public_question

    bad = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    if sanitize_diagram_svg(bad):
        errors.append("sanitize must drop script svg")
    ok = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>'
    if sanitize_diagram_svg(ok) != ok:
        errors.append("sanitize must keep safe svg")
    prepared = prepare_public_question({"domain": "math", "stem": "س", "diagram_svg": bad})
    if prepared.get("diagram_svg"):
        errors.append("prepare_public_question must strip unsafe svg")

    portal_src = (ROOT / "Core_Engine" / "portal_session_api.py").read_text(encoding="utf-8")
    if "def _safe_student_view" not in portal_src:
        errors.append("_safe_student_view missing")
    if "_safe_student_view(student)" not in portal_src:
        errors.append("portal me/home must use _safe_student_view")

    # سلوك النشر: لا formal_name ولا هوية كاملة
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-secret-not-for-prod"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    try:
        from Core_Engine.access import prepare_access
        from Core_Engine.database import connect
        from Core_Engine.portal_ssot import normalize_phone
        from Core_Engine.portal_session_api import (
            StudentLoginBody,
            _ensure,
            portal_login_student,
            portal_me,
            portal_student_home,
            portal_leaderboards,
        )

        connection = connect()
        try:
            prepare_access(connection)
            _ensure(connection)
            connection.execute(
                """
                INSERT INTO noor_students(
                    national_id, name, grade, classroom, status, guardian_phone, is_deleted
                ) VALUES (?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(national_id) DO UPDATE SET
                    name = excluded.name,
                    guardian_phone = excluded.guardian_phone,
                    is_deleted = 0
                """,
                ("1099001001", "طالب اختبار نشر كامل", "ثالث متوسط", "1", "منتظم", "0501232619"),
            )
            connection.execute("DELETE FROM portal_guardian_index WHERE student_nid = ?", ("1099001001",))
            connection.execute(
                """
                INSERT INTO portal_guardian_index(phone_norm, student_nid, student_name, grade, section)
                VALUES (?, ?, ?, ?, ?)
                """,
                (normalize_phone("0501232619"), "1099001001", "طالب اختبار نشر كامل", "ثالث متوسط", "1"),
            )
            from datetime import datetime, timezone

            now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            connection.execute("DELETE FROM portal_challenge_runs WHERE student_nid = ?", ("1099001001",))
            connection.execute(
                """
                INSERT INTO portal_challenge_runs(
                    student_nid, mode, started_at, finished_at, total_questions,
                    correct_count, score_pct, xp_earned, duration_sec, detail_json
                ) VALUES (?, 'daily', ?, ?, 5, 4, 80.0, 40, 90, '{}')
                """,
                ("1099001001", now, now),
            )
            connection.commit()
        finally:
            connection.close()

        login = portal_login_student(
            StudentLoginBody(national_id="1099001001", guardian_phone="0501232619")
        )
        token = login["token"]
        me = portal_me(x_portal_token=token)
        student = me.get("student") or {}
        if student.get("national_id") or student.get("guardian_phone"):
            errors.append("published portal/me leaked full nid or phone")
        if student.get("name") and " " in student.get("name"):
            errors.append("published portal/me must use first name only")
        home = portal_student_home(x_portal_token=token)
        home_student = home.get("student") or {}
        if home_student.get("national_id") or home_student.get("guardian_phone"):
            errors.append("published portal/home leaked full nid or phone")
        boards = portal_leaderboards(x_portal_token=token)
        for period in ("day", "week", "month"):
            for row in boards.get(period) or []:
                if row.get("formal_name") or row.get("national_id") or row.get("_nid"):
                    errors.append(f"leaderboard {period} leaked formal/full identity")
                    break
    finally:
        os.environ.pop("PORTAL_REQUIRE_SECRET", None)
        os.environ.pop("PORTAL_HMAC_SECRET", None)

    # لا أسماء شخصية ثابتة في ملف app بعد التحميل المنشور
    from Core_Engine import app as app_module

    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    try:
        app_module._apply_leadership_overlay()
        if app_module._OFFICIAL_PRINCIPAL_NAME or app_module._DUAL_ROLES:
            errors.append("published leadership overlay must be empty")
    finally:
        os.environ.pop("PORTAL_REQUIRE_SECRET", None)
        app_module._apply_leadership_overlay()

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_security_redact_test")
    print(json.dumps({"xlsx_tracked": bool(tracked_xlsx)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
