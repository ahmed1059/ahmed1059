# تشخيص حقن HMAC واشتقاق آمن — تشغيل: python3 -m Core_Engine.hmac_inject_diagnose_test
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="hmac-inj-")
    os.environ["DATABASE_PATH"] = str(Path(tmp) / "school_1059.db")

    def reload():
        for key in list(sys.modules):
            if key == "Core_Engine" or key.startswith("Core_Engine."):
                del sys.modules[key]

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    # ١) نشر بلا PORTAL_HMAC_SECRET لكن أسرار مالك جاهزة → derived_owner
    reload()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99"
    for k in (
        "PORTAL_HMAC_SECRET",
        "SESSION_HMAC_SECRET",
        "SAAD_HMAC_SECRET",
        "APP_HMAC_SECRET",
        "HMAC_SECRET",
    ):
        os.environ.pop(k, None)

    from Core_Engine.access import (
        login,
        mint_session_token,
        owner_health_flags,
        parse_signed_session_token,
        session_user,
    )
    from Core_Engine.database import init_db

    init_db()
    flags = owner_health_flags()
    if not flags.get("session_hmac_configured"):
        errors.append("without injected HMAC, derived_owner must set session_hmac_configured")
    if flags.get("session_hmac_source") != "derived_owner":
        errors.append("session_hmac_source must be derived_owner when HMAC env missing")
    if flags.get("session_hmac_key_present"):
        errors.append("session_hmac_key_present must be false when no HMAC env keys")
    if flags.get("session_hmac_fail_reason") != "ok":
        errors.append("fail_reason must be ok with derived material")

    tok = mint_session_token("1008379958", limited=0)
    if not tok.startswith("s1."):
        errors.append("derived material must mint s1 tokens on published host")
    user = login("1008379958", "OwnerSecret99")
    if not user or not user.get("token"):
        errors.append("owner login must succeed with derived HMAC path")
    elif not parse_signed_session_token(user["token"]):
        # opaque still ok but should be signed now
        if not str(user["token"]).startswith("s1."):
            errors.append("owner login token should be signed via derived HMAC")

    # ٢) حقن تحت اسم بديل SESSION_HMAC_SECRET
    reload()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99"
    os.environ.pop("PORTAL_HMAC_SECRET", None)
    os.environ["SESSION_HMAC_SECRET"] = "alias-hmac-secret-value-32chars!!"
    from Core_Engine.access import owner_health_flags as flags2
    from Core_Engine.access import mint_session_token as mint2

    f2 = flags2()
    if f2.get("session_hmac_source") != "SESSION_HMAC_SECRET":
        errors.append("alias SESSION_HMAC_SECRET must be preferred source")
    if not mint2("1008379958").startswith("s1."):
        errors.append("alias HMAC must mint s1")

    # ٣) PORTAL_HMAC_SECRET الصريح يغلب
    reload()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99"
    os.environ["PORTAL_HMAC_SECRET"] = "primary-portal-hmac-secret-32ch"
    os.environ["SESSION_HMAC_SECRET"] = "alias-hmac-secret-value-32chars!!"
    from Core_Engine.access import owner_health_flags as flags3

    f3 = flags3()
    if f3.get("session_hmac_source") != "PORTAL_HMAC_SECRET":
        errors.append("PORTAL_HMAC_SECRET must win over aliases")
    if f3.get("owner_login_build") != "owner-match-diag-v3":
        errors.append("owner_login_build marker must be owner-match-diag-v3")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK hmac_inject_diagnose_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
