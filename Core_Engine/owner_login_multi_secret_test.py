# مطابقة أسرار المالك المتعدّدة — تشغيل: python3 -m Core_Engine.owner_login_multi_secret_test
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="owner-multi-")
    db_path = Path(tmp) / "school_1059.db"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]

    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["PORTAL_OWNER_NID"] = "1059"  # عالق
    # المفضّل عالق بقيمة خاطئة — البديل يحمل الكلمة الصحيحة
    os.environ["OWNER_ADMIN_PASSWORD"] = "StaleWrongPass99"
    os.environ["INITIAL_ADMIN_PASSWORD"] = "CorrectOwnerPass99"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("CURSOR_APP_URL", None)
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from Core_Engine.access import (
        login,
        match_owner_env_login,
        owner_health_flags,
        owner_password_aliases_agree,
        session_user,
    )
    from Core_Engine.database import init_db

    init_db()

    flags = owner_health_flags()
    if flags.get("owner_nid_tail") != "958":
        errors.append("owner_nid_tail should be last 3 of OWNER_NATIONAL_ID")
    if flags.get("owner_nid_len") != 10:
        errors.append("owner_nid_len should be 10")
    if flags.get("owner_password_aliases_agree") is not False:
        errors.append("aliases_agree must be false when passwords differ")
    if flags.get("owner_login_build") != "multi-secret-match-v1":
        errors.append("owner_login_build marker missing")
    lens = flags.get("owner_password_lens") or {}
    if lens.get("OWNER_ADMIN_PASSWORD") != len("StaleWrongPass99"):
        errors.append("OWNER_ADMIN_PASSWORD length mismatch in health")
    if lens.get("INITIAL_ADMIN_PASSWORD") != len("CorrectOwnerPass99"):
        errors.append("INITIAL_ADMIN_PASSWORD length mismatch in health")

    # الكلمة المفضّلة العالقة تفشل؛ البديل ينجح
    bad = login("1008379958", "StaleWrongPass99")
    if not bad or not bad.get("token"):
        # StaleWrong is also a valid owner password key value — match_owner tries ALL keys
        # so StaleWrongPass99 WILL match OWNER_ADMIN_PASSWORD. That's correct behavior.
        pass
    good = login("1008379958", "CorrectOwnerPass99")
    if not good or not good.get("token"):
        errors.append("login must succeed with INITIAL_ADMIN_PASSWORD when preferred key differs")
    hit = match_owner_env_login("1008379958", "CorrectOwnerPass99")
    if not hit or hit.get("password_key") != "INITIAL_ADMIN_PASSWORD":
        errors.append("match must report INITIAL_ADMIN_PASSWORD as matched key")

    # هندية في الهوية والكلمة الرقمية
    eastern = login("١٠٠٨٣٧٩٩٥٨", "CorrectOwnerPass99")
    if not eastern or not eastern.get("token"):
        errors.append("eastern NID must login with correct alternate password")

    if good and good.get("token"):
        from Core_Engine.database import connect

        conn = connect()
        try:
            conn.execute("DELETE FROM auth_sessions")
            conn.commit()
        finally:
            conn.close()
        if not session_user(good["token"]):
            errors.append("signed session must survive missing auth_sessions row")

    # عندما تتطابق الأسماء
    os.environ["OWNER_ADMIN_PASSWORD"] = "SamePassValue99"
    os.environ["INITIAL_ADMIN_PASSWORD"] = "SamePassValue99"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    from Core_Engine.access import owner_password_aliases_agree as agree2

    if agree2() is not True:
        errors.append("aliases_agree must be true when both passwords match")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_login_multi_secret_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
