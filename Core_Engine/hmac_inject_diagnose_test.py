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

    # ١) نشر بلا PORTAL_HMAC_SECRET لكن أسرار مالك جاهزة → derived + /health ضيّق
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
        _session_hmac_status,
        login,
        mint_session_token,
        owner_health_flags,
        parse_signed_session_token,
    )
    from Core_Engine.database import init_db

    init_db()
    status = _session_hmac_status()
    if status.get("session_hmac_source") != "derived_owner":
        errors.append("internal status source must be derived_owner when HMAC env missing")
    if not status.get("session_hmac_configured"):
        errors.append("derived_owner must configure session HMAC")
    flags = owner_health_flags()
    if not flags.get("session_hmac_configured"):
        errors.append("published health must report session_hmac_configured")
    if flags.get("owner_login_build") != "owner-session-kick-fix-v1":
        errors.append("owner_login_build marker must be owner-session-kick-fix-v1")
    for banned in (
        "session_hmac_source",
        "session_hmac_fail_reason",
        "session_hmac_key_present",
        "owner_nid_fingerprint",
        "owner_nid_fp_match",
        "owner_nid_source",
        "owner_nid_configured",
        "trial_password_configured",
    ):
        if banned in flags:
            errors.append(f"published health must omit {banned}")

    tok = mint_session_token("1008379958", limited=0)
    if not tok.startswith("s1."):
        errors.append("derived material must mint s1 tokens on published host")
    user = login("1008379958", "OwnerSecret99")
    if not user or not user.get("token"):
        errors.append("owner login must succeed with derived HMAC path")
    elif not str(user["token"]).startswith("s1."):
        errors.append("owner login token should be signed via derived HMAC")
    elif not parse_signed_session_token(user["token"]):
        errors.append("derived signed token must parse")

    # ٢) حقن تحت اسم بديل SESSION_HMAC_SECRET
    reload()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99"
    os.environ.pop("PORTAL_HMAC_SECRET", None)
    os.environ["SESSION_HMAC_SECRET"] = "alias-hmac-secret-value-32chars!!"
    from Core_Engine.access import _session_hmac_status as status2
    from Core_Engine.access import mint_session_token as mint2

    if status2().get("session_hmac_source") != "SESSION_HMAC_SECRET":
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
    from Core_Engine.access import _session_hmac_status as status3
    from Core_Engine.access import owner_health_flags as flags3

    if status3().get("session_hmac_source") != "PORTAL_HMAC_SECRET":
        errors.append("PORTAL_HMAC_SECRET must win over aliases")
    f3 = flags3()
    if f3.get("owner_login_build") != "owner-session-kick-fix-v1":
        errors.append("owner_login_build marker must be owner-session-kick-fix-v1")
    if "session_hmac_source" in f3:
        errors.append("published health must omit session_hmac_source")

    # ٤) اقتباس محيط حول كلمة السر لا يمنع المطابقة
    reload()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = '"QuotedPass99x"'
    os.environ["INITIAL_ADMIN_PASSWORD"] = '"QuotedPass99x"'
    os.environ["PORTAL_HMAC_SECRET"] = "primary-portal-hmac-secret-32ch"
    from Core_Engine.access import login as login_q
    from Core_Engine.database import init_db as init_q

    init_q()
    quoted = login_q("1008379958", "QuotedPass99x")
    if not quoted or not quoted.get("token"):
        errors.append("quoted OWNER_ADMIN_PASSWORD must match typed password")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK hmac_inject_diagnose_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
