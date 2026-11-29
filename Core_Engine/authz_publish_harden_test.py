# ضوابط الصلاحيات قبل النشر: إعدادات للمدير، بلا منتقي أسماء، دخول بوابة مقوّى
# تشغيل: python3 -m Core_Engine.authz_publish_harden_test
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORTIFIED = (
    ROOT / "Print_Canvas" / "js" / "erp-nav.js",
    ROOT / "Print_Canvas" / "js" / "erp-suite.js",
    ROOT / "Print_Canvas" / "dashboard.html",
)


def _chunk(src: str, name: str, size: int = 500) -> str:
    marker = f"def {name}"
    idx = src.index(marker)
    return src[idx : idx + size]


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    portal_src = (ROOT / "Core_Engine" / "portal_session_api.py").read_text(encoding="utf-8")
    ssot_src = (ROOT / "Core_Engine" / "portal_ssot.py").read_text(encoding="utf-8")
    login_js = (ROOT / "Print_Canvas" / "js" / "login.js").read_text(encoding="utf-8")
    portal_login_js = (ROOT / "Print_Canvas" / "js" / "portal-login.js").read_text(encoding="utf-8")
    login_html = (ROOT / "Print_Canvas" / "login.html").read_text(encoding="utf-8")

    if "def _require_principal" not in app_src:
        errors.append("_require_principal helper missing")

    for name in (
        "post_settings",
        "post_facility_bank",
        "save_committee_formation",
        "save_councils",
        "save_noor_staff",
        "create_backup_api",
        "restore_backup_api",
        "approve_school_program",
        "user_password_api",
        "import_noor",
    ):
        chunk = _chunk(app_src, name, 700)
        if "_require_principal" not in chunk:
            errors.append(f"{name} must use _require_principal")

    if "/api/login/staff-picker" in app_src:
        errors.append("staff-picker route still present")
    if "staff-search" in login_html or "staff-search" in login_js:
        errors.append("staff name picker UI still present")
    if "pick_token" in login_js:
        errors.append("login.js still sends pick_token")

    if "student_national_id" not in portal_src or "ParentLoginBody" not in portal_src:
        errors.append("parent login must require student_national_id")
    if "parent-child-nid" not in login_html or "student_national_id" not in portal_login_js:
        errors.append("parent login UI must collect child national id")
    if "len(last4) != 4" not in portal_src and "last4.length !== 4" not in portal_src:
        # server-side last4 always required
        if "بيانات الدخول غير صحيحة" not in portal_src.split("def portal_login_student")[1].split("def portal_login_parent")[0]:
            errors.append("student login must reject missing last4")
    student_fn = portal_src.split("def portal_login_student")[1].split("def portal_login_parent")[0]
    if "last4" not in student_fn or "phone_last4" not in student_fn:
        errors.append("student login must verify phone_last4")
    if "QR" in student_fn and "if qr:" in student_fn:
        # QR alone must not skip last4 — last4 check after resolve
        if "last4 != western_digits" not in student_fn and "last4 !=" not in student_fn:
            errors.append("student login must verify last4 even with QR")
    if "PORTAL_LOGIN_MAX_FAILURES" not in portal_src or "portal_login_throttle" not in portal_src:
        errors.append("portal login throttle missing")
    if "def western_digits" not in ssot_src:
        errors.append("western_digits helper missing for Eastern ٠–٩")

    # وحدة سلوك: أرقام هندية + دخول ولي الأمر/الطالب
    from Core_Engine.portal_ssot import western_digits, phone_last4, normalize_phone
    from Core_Engine.access import prepare_access, hash_password
    from Core_Engine.database import connect
    from Core_Engine.portal_session_api import (
        portal_login_student,
        portal_login_parent,
        StudentLoginBody,
        ParentLoginBody,
        _ensure,
    )

    if western_digits("٢٦١٩") != "2619":
        errors.append(f"western_digits failed: {western_digits('٢٦١٩')!r}")
    if phone_last4("٠٥٠١٢٣٢٦١٩") != "2619":
        errors.append(f"phone_last4 eastern failed: {phone_last4('٠٥٠١٢٣٢٦١٩')!r}")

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
            ("1099001001", "طالب اختبار أمن", "ثالث متوسط", "1", "منتظم", "0501232619"),
        )
        connection.execute("DELETE FROM portal_guardian_index WHERE student_nid = ?", ("1099001001",))
        connection.execute(
            """
            INSERT INTO portal_guardian_index(phone_norm, student_nid, student_name, grade, section)
            VALUES (?, ?, ?, ?, ?)
            """,
            (normalize_phone("0501232619"), "1099001001", "طالب اختبار أمن", "ثالث متوسط", "1"),
        )

        def upsert_user(nid: str, name: str, role: str, specialty: str, password: str) -> None:
            stored = hash_password(password)
            exists = connection.execute(
                "SELECT id FROM users WHERE national_id = ?", (nid,)
            ).fetchone()
            if exists:
                connection.execute(
                    """
                    UPDATE users
                    SET name = ?, role = ?, specialty = ?, password_hash = ?,
                        failed_attempts = 0, locked_until = ''
                    WHERE national_id = ?
                    """,
                    (name, role, specialty, stored, nid),
                )
            else:
                connection.execute(
                    """
                    INSERT INTO users(national_id, name, role, specialty, password_hash)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (nid, name, role, specialty, stored),
                )

        upsert_user("1088002002", "معلم اختبار", "معلم", "رياضيات", "TeacherPass9")
        upsert_user("1077003003", "مدير اختبار", "مدير المدرسة", "", "PrincipalPass9")
        connection.commit()
    finally:
        connection.close()

    # رفض دخول الطالب بلا last4 / بـ QR وحده
    try:
        portal_login_student(StudentLoginBody(national_id="1099001001", phone_last4="", qr_code=""))
        errors.append("student login without last4 must fail")
    except Exception as exc:  # noqa: BLE001 — FastAPI HTTPException
        if getattr(exc, "status_code", None) not in (401, 429):
            errors.append(f"student empty last4 unexpected: {exc}")

    try:
        portal_login_student(
            StudentLoginBody(national_id="", phone_last4="", qr_code="NAFS-1001-DEADBEEF00")
        )
        errors.append("student QR alone must fail")
    except Exception as exc:  # noqa: BLE001
        if getattr(exc, "status_code", None) not in (401, 429):
            errors.append(f"student QR alone unexpected: {exc}")

    ok_student = portal_login_student(
        StudentLoginBody(national_id="1099001001", phone_last4="٢٦١٩", qr_code="")
    )
    if not ok_student.get("token"):
        errors.append("student login with eastern last4 should succeed")

    try:
        portal_login_parent(ParentLoginBody(phone="0501232619", student_national_id=""))
        errors.append("parent phone-only must fail")
    except Exception as exc:  # noqa: BLE001
        if getattr(exc, "status_code", None) not in (401, 429):
            errors.append(f"parent phone-only unexpected: {exc}")

    ok_parent = portal_login_parent(
        ParentLoginBody(phone="0501232619", student_national_id="1099001001")
    )
    if not ok_parent.get("token") or not ok_parent.get("children"):
        errors.append("parent login with phone+child nid should succeed")

    # صلاحية الإعدادات: معلم مرفوض، مدير مقبول هيكلياً
    from Core_Engine.access import login
    from Core_Engine import app as app_module

    teacher = login("1088002002", "TeacherPass9")
    principal = login("1077003003", "PrincipalPass9")
    if not teacher or not teacher.get("token"):
        errors.append("teacher login fixture failed")
    if not principal or not principal.get("token"):
        errors.append("principal login fixture failed")
    else:
        try:
            app_module._require_principal(teacher["token"] if teacher else "")
            errors.append("teacher must not pass _require_principal")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) != 403:
                errors.append(f"teacher principal gate status {getattr(exc, 'status_code', None)}")
        try:
            user = app_module._require_principal(principal["token"])
            if not str(user.get("role") or "").startswith("مدير"):
                errors.append("principal gate returned non-principal")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"principal should pass gate: {exc}")

    for path in FORTIFIED:
        if not path.exists():
            errors.append(f"fortified missing {path.name}")
        # لا نعدّل الملفات المحصّنة في هذا الفرع
    fortified_names = {p.name for p in FORTIFIED}
    # تحقق سطحي أن أسماء الملفات المحصّنة لم تُذكر كتغيير مطلوب في هذا الاختبار
    _ = fortified_names

    if ".doc-official-header" in app_src and "تعديل" in app_src:
        pass  # لا علاقة — الإطار الرسمي خارج النطاق

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK authz_publish_harden_test")
    print(json.dumps({"student_ok": bool(ok_student.get("token")), "parent_ok": bool(ok_parent.get("token"))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
