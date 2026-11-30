# تشخيص مطابقة دخول المالك — تشغيل: python3 -m Core_Engine.owner_login_match_diagnose_test
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER_NID = "1008379958"
OWNER_PWD = "CorrectOwnerPass99"


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="owner-match-")
    os.environ["DATABASE_PATH"] = str(Path(tmp) / "school_1059.db")
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    os.environ["OWNER_ADMIN_PASSWORD"] = OWNER_PWD
    os.environ["INITIAL_ADMIN_PASSWORD"] = OWNER_PWD
    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    def reload():
        for key in list(sys.modules):
            if key == "Core_Engine" or key.startswith("Core_Engine."):
                del sys.modules[key]

    reload()
    from Core_Engine.access import login, owner_health_flags
    from Core_Engine.database import init_db

    init_db()
    flags = owner_health_flags()
    if flags.get("owner_nid_fingerprint") != "b89972e05a95":
        errors.append("fingerprint for 1008379958 must be b89972e05a95")
    if not flags.get("owner_nid_fp_match"):
        errors.append("fp_match must be true")
    if flags.get("owner_login_build") != "owner-match-diag-v3":
        errors.append("build marker")

    good = login(OWNER_NID, OWNER_PWD)
    if not good or not good.get("token"):
        errors.append("direct owner login must succeed")

    # استرداد: OWNER_NATIONAL_ID خاطئ لكن صالح + كلمة السر صحيحة + الدخول بالهوية المعتمدة
    reload()
    os.environ["OWNER_NATIONAL_ID"] = "1046940365"
    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["OWNER_ADMIN_PASSWORD"] = OWNER_PWD
    from Core_Engine.access import login as login2
    from Core_Engine.access import owner_health_flags as flags2
    from Core_Engine.database import init_db as init2

    init2()
    f2 = flags2()
    if f2.get("owner_nid_fp_match"):
        errors.append("fp_match must be false when OWNER_NATIONAL_ID is not principal")
    recovered = login2(OWNER_NID, OWNER_PWD)
    if not recovered or not recovered.get("token"):
        errors.append("recovery login as principal NID must succeed when owner password matches")
    if recovered and recovered.get("id") != OWNER_NID:
        errors.append("recovered session id must be principal NID")

    # اقتباس محيط حول كلمة السر في السر المحقون
    reload()
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    os.environ["OWNER_ADMIN_PASSWORD"] = f'"{OWNER_PWD}"'
    os.environ["INITIAL_ADMIN_PASSWORD"] = f'"{OWNER_PWD}"'
    from Core_Engine.access import login as login3
    from Core_Engine.database import init_db as init3

    init3()
    quoted = login3(OWNER_NID, OWNER_PWD)
    if not quoted or not quoted.get("token"):
        errors.append("quoted OWNER_ADMIN_PASSWORD must still match typed password")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_login_match_diagnose_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
