# أمان النشر: مفتاح بوابة بلا افتراضي ثابت + كتابة المنسوبين للمدير فقط
# تشغيل: python3 -m Core_Engine.portal_hmac_staff_authz_test
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORTIFIED = (
    ROOT / "Print_Canvas" / "js" / "erp-nav.js",
    ROOT / "Print_Canvas" / "js" / "erp-suite.js",
    ROOT / "Print_Canvas" / "dashboard.html",
)


def main() -> int:
    errors: list[str] = []
    portal_src = (ROOT / "Core_Engine" / "portal_session_api.py").read_text(encoding="utf-8")
    staff_src = (ROOT / "Core_Engine" / "staff_session_api.py").read_text(encoding="utf-8")
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")

    if 'or "portal-1059"' in portal_src or "or 'portal-1059'" in portal_src:
        errors.append("portal secret must not fall back to portal-1059")
    if "PORTAL_HMAC_SECRET" not in portal_src or "_published_or_remote_runtime" not in portal_src:
        errors.append("portal secret must fail closed on published runtimes")
    if "_WEAK_PORTAL_DEFAULTS" not in portal_src:
        errors.append("weak default rejection missing")

    for name in ("save_session_staff", "delete_session_staff"):
        chunk = staff_src[staff_src.index(f"def {name}") : staff_src.index(f"def {name}") + 350]
        if "_require_principal" not in chunk:
            errors.append(f"{name} must require principal")
    del_chunk = app_src[app_src.index("def delete_noor_staff") : app_src.index("def delete_noor_staff") + 350]
    if "_require_principal" not in del_chunk:
        errors.append("delete_noor_staff must require principal")
    save_chunk = app_src[app_src.index("def save_noor_staff") : app_src.index("def save_noor_staff") + 350]
    if "_require_principal" not in save_chunk:
        errors.append("save_noor_staff must require principal")

    # سلوك المفتاح
    import Core_Engine.portal_session_api as portal

    saved = {
        "PORTAL_HMAC_SECRET": os.environ.get("PORTAL_HMAC_SECRET"),
        "INITIAL_ADMIN_PASSWORD": os.environ.get("INITIAL_ADMIN_PASSWORD"),
        "PORTAL_REQUIRE_SECRET": os.environ.get("PORTAL_REQUIRE_SECRET"),
        "PORTAL_ALLOW_LOCAL_SECRET": os.environ.get("PORTAL_ALLOW_LOCAL_SECRET"),
        "RAILWAY_ENVIRONMENT": os.environ.get("RAILWAY_ENVIRONMENT"),
    }
    portal._local_ephemeral_secret = None

    def clear_secrets() -> None:
        for key in (
            "PORTAL_HMAC_SECRET",
            "INITIAL_ADMIN_PASSWORD",
            "PORTAL_REQUIRE_SECRET",
            "PORTAL_ALLOW_LOCAL_SECRET",
            "RAILWAY_ENVIRONMENT",
        ):
            os.environ.pop(key, None)

    try:
        clear_secrets()
        os.environ["PORTAL_HMAC_SECRET"] = "portal-1059"
        try:
            portal._secret()
            errors.append("weak portal-1059 must be rejected")
        except RuntimeError:
            pass

        clear_secrets()
        os.environ["PORTAL_REQUIRE_SECRET"] = "1"
        portal._local_ephemeral_secret = None
        try:
            portal._secret()
            errors.append("published mode must fail closed without secret")
        except RuntimeError:
            pass

        clear_secrets()
        os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
        if portal._secret() != "unit-test-portal-hmac-secret-32chars":
            errors.append("configured PORTAL_HMAC_SECRET not used")

        clear_secrets()
        os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
        portal._local_ephemeral_secret = None
        local_a = portal._secret()
        local_b = portal._secret()
        if not local_a or local_a == "portal-1059" or local_a != local_b:
            errors.append("local ephemeral secret unstable or weak")
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        portal._local_ephemeral_secret = None

    # صلاحية كتابة المنسوبين
    from Core_Engine.access import hash_password, login, prepare_access, require_principal
    from Core_Engine.database import connect
    from Core_Engine import staff_session_api as staff_api

    connection = connect()
    try:
        prepare_access(connection)

        def upsert(nid: str, name: str, role: str, password: str) -> None:
            stored = hash_password(password)
            row = connection.execute("SELECT id FROM users WHERE national_id = ?", (nid,)).fetchone()
            if row:
                connection.execute(
                    """
                    UPDATE users
                    SET name = ?, role = ?, password_hash = ?, failed_attempts = 0,
                        locked_until = '', is_active = 1
                    WHERE national_id = ?
                    """,
                    (name, role, stored, nid),
                )
            else:
                connection.execute(
                    """
                    INSERT INTO users(national_id, name, role, specialty, password_hash, failed_attempts, is_active)
                    VALUES (?, ?, ?, '', ?, 0, 1)
                    """,
                    (nid, name, role, stored),
                )

        upsert("1099008001", "معلم أمن", "معلم", "TeacherGate9")
        upsert("1099008002", "مدير أمن", "مدير المدرسة", "PrincipalGate9")
        connection.commit()
    finally:
        connection.close()

    teacher = login("1099008001", "TeacherGate9")
    principal = login("1099008002", "PrincipalGate9")
    if not teacher or not teacher.get("token"):
        errors.append("teacher fixture login failed")
    if not principal or not principal.get("token"):
        errors.append("principal fixture login failed")
    else:
        try:
            require_principal(principal["token"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"principal gate failed: {exc}")

    if teacher and teacher.get("token"):
        try:
            staff_api.save_session_staff(
                staff_api.StaffWriteBody(national_id="1099008999", name="يجب أن يُرفض"),
                x_session_token=teacher["token"],
            )
            errors.append("teacher must not create staff via session API")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) != 403:
                errors.append(f"teacher staff create status {getattr(exc, 'status_code', None)}")
        try:
            staff_api.delete_session_staff("1099008999", x_session_token=teacher["token"])
            errors.append("teacher must not delete staff via session API")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) != 403:
                errors.append(f"teacher staff delete status {getattr(exc, 'status_code', None)}")

    if principal and principal.get("token"):
        try:
            saved_staff = staff_api.save_session_staff(
                staff_api.StaffWriteBody(
                    national_id="1099008777",
                    name="منسوب اختبار صلاحية",
                    role="معلم",
                ),
                x_session_token=principal["token"],
            )
            if saved_staff.get("saved") != "1099008777":
                errors.append("principal staff create failed")
            deleted = staff_api.delete_session_staff(
                "1099008777", x_session_token=principal["token"]
            )
            if deleted.get("deleted") != "1099008777":
                errors.append("principal staff delete failed")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"principal staff write failed: {exc}")

    for path in FORTIFIED:
        if not path.exists():
            errors.append(f"fortified missing {path.name}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK portal_hmac_staff_authz_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
