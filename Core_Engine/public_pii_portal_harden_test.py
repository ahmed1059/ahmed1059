# ضوابط النشر العام: لا بيانات شخصية في الحزمة العامة، دخول مقوّى، هوية مقنّعة في الصدارة
# تشغيل: python3 -m Core_Engine.public_pii_portal_harden_test
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORTIFIED = (
    ROOT / "Print_Canvas" / "js" / "erp-nav.js",
    ROOT / "Print_Canvas" / "js" / "erp-suite.js",
    ROOT / "Print_Canvas" / "dashboard.html",
)

PUBLIC_STUBS = (
    ROOT / "data" / "pilot-1448-seed.json",
    ROOT / "School_Data" / "council_minutes.json",
    ROOT / "Print_Canvas" / "banks" / "students_registry.json",
    ROOT / "Core_Engine" / "database" / "students_registry.json",
)

# أنماط هوية وطنية سعودية شائعة (١٠ أرقام تبدأ بـ ١ أو ٢)
_NID_RE = re.compile(r"(?<!\d)[12]\d{9}(?!\d)")


def _assert_public_safe_stub(path: Path, errors: list[str]) -> None:
    if not path.is_file():
        errors.append(f"missing public stub {path.relative_to(ROOT)}")
        return
    raw = path.read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        errors.append(f"stub not json {path.name}: {exc}")
        return
    if not isinstance(payload, dict):
        errors.append(f"stub must be object: {path.name}")
        return
    if not payload.get("public_safe"):
        errors.append(f"stub missing public_safe: {path.name}")
    # لا صفوف شخصية في المسارات العامة
    if path.name == "pilot-1448-seed.json":
        tables = payload.get("tables") or {}
        if any(isinstance(v, list) and v for v in tables.values()):
            errors.append("public pilot seed must have empty tables")
    if path.name == "council_minutes.json":
        minutes = payload.get("minutes") or []
        if minutes:
            errors.append("public council_minutes must be empty")
    if path.name == "students_registry.json":
        students = payload.get("students") or []
        if students:
            errors.append("public students_registry must be empty")
    if _NID_RE.search(raw):
        errors.append(f"public stub still contains national-id-like digits: {path.name}")


def main() -> int:
    errors: list[str] = []

    for path in FORTIFIED:
        if not path.exists():
            errors.append(f"fortified missing {path.name}")

    for stub in PUBLIC_STUBS:
        _assert_public_safe_stub(stub, errors)

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for marker in (
        "data/private/",
        "School_Data/private/",
        "Print_Canvas/banks/private/",
        "Core_Engine/database/private/",
        "School_Data/imports/_pending/",
        "School_Data/imports/*.xlsx",
        "School_Data/*.xlsx",
        "School_Data/signatures/",
    ):
        if marker not in gitignore:
            errors.append(f".gitignore missing {marker}")

    # لا تُتتبّع مسارات شخصية في الفهرس
    import subprocess

    for pattern in (
        "School_Data/imports/_pending",
        "School_Data/imports/*.xlsx",
        "School_Data/signatures",
    ):
        tracked = subprocess.check_output(
            ["git", "ls-files", pattern],
            cwd=str(ROOT),
            text=True,
        ).strip()
        if tracked:
            errors.append(f"{pattern} still tracked by git")

    # احتياطيات أدوار الطباعة العامة بلا خط يد حقيقي (ملفات صغيرة)
    for role_sig in (
        ROOT / "Print_Canvas" / "signatures" / "sig_manager.png",
        ROOT / "Print_Canvas" / "signatures" / "sig_teachers.png",
        ROOT / "Print_Canvas" / "signatures" / "sig_students.png",
    ):
        if not role_sig.is_file():
            errors.append(f"missing role signature placeholder {role_sig.name}")
        elif role_sig.stat().st_size > 2048:
            errors.append(f"role signature too large for public placeholder: {role_sig.name}")

    runtime_src = (ROOT / "Core_Engine" / "runtime_env.py").read_text(encoding="utf-8")
    if "def published_or_remote_runtime" not in runtime_src:
        errors.append("runtime_env.published_or_remote_runtime missing")

    seed_src = (ROOT / "Core_Engine" / "seed_pilot_data.py").read_text(encoding="utf-8")
    if "published_or_remote_runtime" not in seed_src or "allow_auto_import" not in seed_src:
        errors.append("seed must skip auto-import when published")

    portal_src = (ROOT / "Core_Engine" / "portal_session_api.py").read_text(encoding="utf-8")
    student_fn = portal_src.split("def portal_login_student")[1].split("def portal_login_parent")[0]
    parent_fn = portal_src.split("def portal_login_parent")[1].split("def portal_me")[0]
    if "guardian_phone" not in student_fn:
        errors.append("student login must require guardian_phone")
    if "_published_or_remote_runtime" not in student_fn:
        errors.append("student login must tighten rules when published")
    if "student_nid_tail" not in parent_fn or "tail_ok" not in parent_fn:
        errors.append("parent login must verify nid tail")

    board_fn = portal_src.split("def portal_leaderboards")[1].split("def portal_counseling")[0]
    if "national_id_masked" not in board_fn or "mask_nid" not in board_fn:
        errors.append("leaderboards must expose national_id_masked only")
    if 'row.pop("national_id", None)' not in board_fn and "pop(\"national_id\"" not in board_fn:
        errors.append("leaderboards must strip national_id from payload")
    if '"_nid"' in board_fn and "pop(\"_nid\"" not in board_fn and "pop('_nid'" not in board_fn:
        errors.append("leaderboards must strip internal _nid before return")

    login_html = (ROOT / "Print_Canvas" / "login.html").read_text(encoding="utf-8")
    portal_login = (ROOT / "Print_Canvas" / "js" / "portal-login.js").read_text(encoding="utf-8")
    if "student-guardian-phone" not in login_html:
        errors.append("login.html missing student guardian phone field")
    if "parent-child-nid-tail" not in login_html:
        errors.append("login.html missing parent nid tail field")
    if "guardian_phone" not in portal_login or "student_nid_tail" not in portal_login:
        errors.append("portal-login.js must send guardian_phone and student_nid_tail")

    # سلوك: وضع النشر يرفض آخر ٤ وحدها ويُقنّع الصدارة
    from Core_Engine.portal_ssot import normalize_phone, western_digits
    from Core_Engine.access import prepare_access
    from Core_Engine.database import connect
    from Core_Engine.portal_owner_api import mask_nid
    from Core_Engine.portal_session_api import (
        StudentLoginBody,
        ParentLoginBody,
        _ensure,
        portal_login_student,
        portal_login_parent,
        portal_leaderboards,
    )
    from Core_Engine import seed_pilot_data

    if western_digits("١٠٩٩٠٠١٠٠١") != "1099001001":
        errors.append("western_digits nid failed")
    masked = mask_nid("1099001001")
    if masked == "1099001001" or not masked.endswith("001") or "1099001" in masked:
        errors.append(f"mask_nid weak: {masked!r}")

    saved_env = {
        "PORTAL_REQUIRE_SECRET": os.environ.get("PORTAL_REQUIRE_SECRET"),
        "PORTAL_ALLOW_LOCAL_SECRET": os.environ.get("PORTAL_ALLOW_LOCAL_SECRET"),
        "PORTAL_HMAC_SECRET": os.environ.get("PORTAL_HMAC_SECRET"),
        "CURSOR_APP_URL": os.environ.get("CURSOR_APP_URL"),
    }

    def restore_env() -> None:
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    try:
        os.environ["PORTAL_REQUIRE_SECRET"] = "1"
        os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-secret-not-for-prod"
        os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
        os.environ.pop("CURSOR_APP_URL", None)

        if seed_pilot_data.allow_auto_import():
            errors.append("allow_auto_import must be False when published")
        if seed_pilot_data.seed_path() != ROOT / "data" / "pilot-1448-seed.json":
            errors.append("published seed_path must be public stub")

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
                ("1099001001", "طالب اختبار نشر", "ثالث متوسط", "1", "منتظم", "0501232619"),
            )
            connection.execute("DELETE FROM portal_guardian_index WHERE student_nid = ?", ("1099001001",))
            connection.execute(
                """
                INSERT INTO portal_guardian_index(phone_norm, student_nid, student_name, grade, section)
                VALUES (?, ?, ?, ?, ?)
                """,
                (normalize_phone("0501232619"), "1099001001", "طالب اختبار نشر", "ثالث متوسط", "1"),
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

        # آخر ٤ وحدها مرفوضة في النشر
        try:
            portal_login_student(
                StudentLoginBody(national_id="1099001001", phone_last4="2619", guardian_phone="")
            )
            errors.append("published student last4-only must fail")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) not in (401, 429):
                errors.append(f"published last4-only unexpected: {exc}")

        ok = portal_login_student(
            StudentLoginBody(national_id="1099001001", guardian_phone="0501232619")
        )
        if not ok.get("token"):
            errors.append("published student full-phone login failed")
        student = ok.get("student") or {}
        if student.get("national_id"):
            errors.append("published student login must omit full national_id")
        if not student.get("national_id_masked"):
            errors.append("published student login must include national_id_masked")

        try:
            portal_login_parent(
                ParentLoginBody(phone="0501232619", student_national_id="1099001001", student_nid_tail="")
            )
            errors.append("published parent without tail must fail")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) not in (401, 429):
                errors.append(f"published parent no-tail unexpected: {exc}")

        parent = portal_login_parent(
            ParentLoginBody(
                phone="0501232619",
                student_national_id="1099001001",
                student_nid_tail="1001",
            )
        )
        if not parent.get("token"):
            errors.append("published parent login failed")
        for child in parent.get("children") or []:
            if child.get("national_id"):
                errors.append("published parent children must omit full national_id")
                break

        boards = portal_leaderboards(x_portal_token=ok["token"])
        for period in ("day", "week", "month"):
            for row in boards.get(period) or []:
                if row.get("national_id") or row.get("_nid"):
                    errors.append(f"leaderboard {period} leaked full nid")
                    break
                masked_val = str(row.get("national_id_masked") or "")
                if "1099001001" in masked_val or re.search(r"[12]\d{9}", masked_val):
                    errors.append(f"leaderboard {period} masked value still full: {masked_val!r}")
                    break
    finally:
        restore_env()

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK public_pii_portal_harden_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
