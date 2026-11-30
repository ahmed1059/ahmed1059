# انحدار دخول المالك بعد إعادة النشر — تشغيل: python3 -m Core_Engine.owner_login_401_regression_test
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="owner-401-")
    db_path = Path(tmp) / "school_1059.db"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]

    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99"
    os.environ["PORTAL_OWNER_NID"] = "1059"  # عالق — يجب تجاهله لصالح OWNER_NATIONAL_ID
    os.environ["INITIAL_ADMIN_PASSWORD"] = "StaleOtherPass88"
    os.environ["SAAD_TRIAL_PASSWORD"] = "OwnerSecret99"  # نفس كلمة المالك عمداً
    os.environ["PORTAL_OWNER_NAME"] = "مالك اختبار"
    os.environ.pop("TRIAL_PASSWORD", None)
    os.environ.pop("CURSOR_APP_URL", None)
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ["PORTAL_HMAC_SECRET"] = "hmac-for-session-sign-test"

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from Core_Engine.access import (
        login,
        mint_session_token,
        parse_signed_session_token,
        prepare_access,
        session_is_limited,
        session_user,
    )
    from Core_Engine.database import connect

    # ١) قاعدة باردة: users فقط — بلا noor_staff (سباق init_db)
    connection = connect()
    try:
        prepare_access(connection)
        connection.commit()
        # احذف جداول اختيارية إن وُجدت لمحاكاة السبق
        for table in ("noor_staff", "noor_students", "school_programs"):
            connection.execute(f"DROP TABLE IF EXISTS {table}")
        connection.commit()
    finally:
        connection.close()

    # إعادة تهيئة وحدات بعد إسقاط الجداول
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    from Core_Engine.access import (  # noqa: F811
        login,
        mint_session_token,
        parse_signed_session_token,
        session_is_limited,
        session_user,
    )

    good = login("1008379958", "OwnerSecret99")
    if not good or not good.get("token"):
        errors.append("cold-start owner login must succeed without noor_staff")
    elif not str(good["token"]).startswith("s1."):
        errors.append("owner token must be signed s1.* for cross-instance sessions")
    if good and good.get("must_change_password"):
        errors.append("owner must never be limited even when password equals trial secret")

    # كلمة خاطئة بطول مختلف — لا تُسقط كاستثناء compare_digest
    try:
        denied = login("1008379958", "x")
        if denied:
            errors.append("wrong short password must not authenticate")
    except ValueError as exc:
        errors.append(f"login must not raise on length mismatch: {exc}")

    # ٢) وميض الجلسة: نسخة بلا صف auth_sessions — الرمز الموقّع يكفي
    token = (good or {}).get("token") or ""
    parsed = parse_signed_session_token(token)
    if not parsed or parsed.get("national_id") != "1008379958":
        errors.append("signed token must parse back to owner nid")

    connection = connect()
    try:
        connection.execute("DELETE FROM auth_sessions")
        connection.commit()
    finally:
        connection.close()

    user = session_user(token)
    if not user or user.get("id") != "1008379958":
        errors.append("session_user must accept signed token without auth_sessions row")
    if session_is_limited(token):
        errors.append("owner signed session must not be limited")

    # رمز ملفّق يُرفض
    fake = mint_session_token("1008379958", limited=0)[:-4] + "dead"
    if session_user(fake):
        errors.append("tampered signed token must fail")

    # هوية هندية
    eastern = login("١٠٠٨٣٧٩٩٥٨", "OwnerSecret99")
    if not eastern or not eastern.get("token"):
        errors.append("eastern digits owner login must succeed")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_login_401_regression_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
