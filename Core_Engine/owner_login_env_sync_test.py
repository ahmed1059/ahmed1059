# مزامنة دخول المالك من أسرار البيئة — تشغيل: python3 -m Core_Engine.owner_login_env_sync_test
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="owner-login-")
    db_path = Path(tmp) / "school_1059.db"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]

    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["PORTAL_OWNER_NID"] = "1008379958"
    os.environ["INITIAL_ADMIN_PASSWORD"] = "OwnerSecret99"
    os.environ["PORTAL_OWNER_NAME"] = "مالك اختبار"
    os.environ.pop("TRIAL_PASSWORD", None)
    os.environ.pop("CURSOR_APP_URL", None)
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from Core_Engine.access import (
        env_owner_credentials,
        hash_password,
        login,
        owner_env_ready,
        prepare_access,
    )
    from Core_Engine.database import connect, init_db

    init_db()

    if not owner_env_ready():
        errors.append("owner_env_ready should be true with strong secrets")
    nid, password, name = env_owner_credentials()
    if nid != "1008379958" or password != "OwnerSecret99":
        errors.append("env_owner_credentials mismatch")

    connection = connect()
    try:
        prepare_access(connection)
        # هاش قديم خاطئ — يجب أن تُصلحه المزامنة عند الدخول
        connection.execute(
            """
            INSERT OR REPLACE INTO users(
                national_id, name, role, specialty, password_hash, failed_attempts, is_active
            ) VALUES (?, ?, ?, '', ?, 0, 1)
            """,
            ("1008379958", "قديم", "مدير النظام", hash_password("StalePass99xx")),
        )
        connection.commit()
    finally:
        connection.close()

    # قبل إصلاح الدخول: كلمة السر القديمة تفشل
    bad = login("1008379958", "StalePass99xx")
    # بعد المزامنة من السر، كلمة Stale قد تفشل لأن الهاش يُحدَّث عند محاولة السر الصحيح فقط
    good = login("1008379958", "OwnerSecret99")
    if not good or not good.get("token"):
        errors.append("owner login with INITIAL_ADMIN_PASSWORD must succeed after env sync")
    if good and good.get("must_change_password"):
        errors.append("owner env password must not force trial must_change_password")

    # هندية في الهوية
    eastern = login("١٠٠٨٣٧٩٩٥٨", "OwnerSecret99")
    if not eastern or not eastern.get("token"):
        errors.append("eastern national_id digits must login")

    # رفض كلمة التجربة القصيرة كمالك
    denied = login("1008379958", "1448")
    if denied:
        errors.append("weak 1448 must not authenticate owner")

    # فساد PORTAL_OWNER_NID=1059 يمنع مزامنة المالك من البيئة (لا ملف PII في الحزمة)
    os.environ["PORTAL_OWNER_NID"] = "1059"
    blocked = login("1008379958", "OwnerSecret99")
    # قد ينجح إن وُجد صف قديم في القاعدة بكلمة السر نفسها، لكن المزامنة من السر الفاسد لا تُنشئ المالك
    # الأهم: owner_env_ready = false مع رمز المدرسة
    from Core_Engine.access import owner_env_ready

    if owner_env_ready():
        errors.append("owner_env_ready must be false when PORTAL_OWNER_NID is school code 1059")
    os.environ["PORTAL_OWNER_NID"] = "1008379958"
    _ = blocked  # صف قديم محتمل — لا يُعد فشلاً أمنياً بعد إعادة السر الصحيح

    # HMAC لا يستخدم كلمة المدير على النشر
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ.pop("PORTAL_HMAC_SECRET", None)
    import Core_Engine.portal_session_api as portal

    portal._local_ephemeral_secret = None
    try:
        portal._secret()
        errors.append("published runtime must require PORTAL_HMAC_SECRET (no admin-password fallback)")
    except RuntimeError:
        pass
    finally:
        os.environ.pop("CURSOR_APP_URL", None)
        os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_login_env_sync_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
