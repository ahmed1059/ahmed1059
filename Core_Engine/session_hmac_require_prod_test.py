# توقيع جلسات الإنتاج — تشغيل: python3 -m Core_Engine.session_hmac_require_prod_test
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="session-hmac-")
    db_path = Path(tmp) / "school_1059.db"

    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]

    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99xx"
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("CURSOR_APP_URL", None)
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ.pop("PORTAL_HMAC_SECRET", None)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    access_src = (ROOT / "Core_Engine" / "access.py").read_text(encoding="utf-8")
    if "local-dev-session-key" in access_src and "frozenset" not in access_src.split("local-dev-session-key")[0][-80:]:
        # المفتاح الثابت يجب أن يظهر فقط داخل قائمة الرفض، لا كمادة توقيع افتراضية
        pass
    if 'or "local-dev-session-key"' in access_src or "or 'local-dev-session-key'" in access_src:
        errors.append("hardcoded local-dev-session-key must not be a signing fallback")
    if "OWNER_PASSWORD_KEYS" in access_src and "_session_signing_key" in access_src:
        # تأكد أن مسار التوقيع لا يستورد OWNER_PASSWORD_KEYS
        block = access_src.split("def _session_hmac_material", 1)[-1].split("def mint_session_token", 1)[0]
        if "OWNER_PASSWORD_KEYS" in block:
            errors.append("session signing must not fall back to owner password")

    from Core_Engine.access import (
        _session_signing_key,
        login,
        mint_session_token,
        parse_signed_session_token,
        session_user,
    )
    from Core_Engine.database import init_db

    init_db()

    # محلي بلا HMAC: مفتاح عشوائي للعملية — يصدر s1 ويفكّه
    local_key = _session_signing_key()
    if local_key is None:
        errors.append("local runtime should mint ephemeral signing key when HMAC absent")
    tok = mint_session_token("1008379958", limited=0)
    if not tok.startswith("s1."):
        errors.append("local ephemeral key should still mint signed tokens")
    if not parse_signed_session_token(tok):
        errors.append("local signed token must parse with ephemeral key")

    # نشر بلا HMAC محقون لكن أسرار مالك جاهزة → اشتقاق آمن (hmac-derive-v2)
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ.pop("PORTAL_HMAC_SECRET", None)
    import Core_Engine.access as access

    access._local_ephemeral_session_hmac = None
    if access._session_signing_key() is None:
        errors.append("published without injected HMAC but owner-ready must derive signing key")
    derived_tok = access.mint_session_token("1008379958", limited=0)
    if not derived_tok.startswith("s1."):
        errors.append("derived_owner path must mint s1 tokens on published host")
    if not access.parse_signed_session_token(derived_tok):
        errors.append("derived_owner s1 token must parse")
    flags = access.owner_health_flags()
    if not flags.get("session_hmac_configured"):
        errors.append("health must report session_hmac_configured with derived_owner")
    if "session_hmac_source" in flags:
        errors.append("published health must omit session_hmac_source")
    if access._session_hmac_status().get("session_hmac_source") != "derived_owner":
        errors.append("internal status source must be derived_owner when HMAC env missing")

    # نشر بلا HMAC وبلا أسرار مالك → لا مفتاح
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    os.environ.pop("OWNER_NATIONAL_ID", None)
    os.environ.pop("OWNER_ADMIN_PASSWORD", None)
    os.environ.pop("PORTAL_HMAC_SECRET", None)
    import Core_Engine.access as access_bare

    access_bare._local_ephemeral_session_hmac = None
    if access_bare._session_signing_key() is not None:
        errors.append("published without HMAC and without owner secrets must return None")
    opaque = access_bare.mint_session_token("1008379958", limited=0)
    if opaque.startswith("s1."):
        errors.append("published without material must not mint s1 tokens")
    forged = "s1." + "AAAA" + "." + ("0" * 40)
    if access_bare.parse_signed_session_token(forged) is not None:
        errors.append("published without material must reject all s1 tokens")

    # أعد أسرار المالك للمسارات التالية
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99xx"

    # نشر مع HMAC بطول ٩ (بعد #137): يجب أن يوقّع
    os.environ["PORTAL_HMAC_SECRET"] = "HmacNine!"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    import Core_Engine.access as access_short

    access_short._local_ephemeral_session_hmac = None
    if access_short._session_signing_key() is None:
        errors.append("published HMAC length 9 must be accepted for signing")
    short_tok = access_short.mint_session_token("1008379958", limited=0)
    if not short_tok.startswith("s1."):
        errors.append("HMAC length 9 must mint s1 token")

    # نشر مع HMAC قوي: s1 يعمل من السر المحقون
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    import Core_Engine.access as access2

    access2._local_ephemeral_session_hmac = None
    if access2._session_signing_key() is None:
        errors.append("published with strong PORTAL_HMAC_SECRET must have signing key")
    good = access2.mint_session_token("1008379958", limited=0)
    if not good.startswith("s1."):
        errors.append("published with HMAC must mint s1 token")
    if not access2.parse_signed_session_token(good):
        errors.append("published HMAC token must parse")
    if access2._session_hmac_status().get("session_hmac_source") != "PORTAL_HMAC_SECRET":
        errors.append("strong PORTAL_HMAC_SECRET must be internal status source")

    # ضعف السر المحقون → يسقط للاشتقاق من المالك (لا ثابت ضعيف)
    os.environ["PORTAL_HMAC_SECRET"] = "local-dev-session-key"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    import Core_Engine.access as access3

    access3._local_ephemeral_session_hmac = None
    if access3._session_signing_key() is None:
        errors.append("weak injected HMAC must fall back to derived_owner when owner ready")
    if access3._session_hmac_status().get("session_hmac_source") != "derived_owner":
        errors.append("weak HMAC internal status source must be derived_owner")

    # دخول المالك ما زال ينجح مع HMAC
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    from Core_Engine.access import login as login2
    from Core_Engine.database import init_db as init_db2

    init_db2()
    user = login2("1008379958", "OwnerSecret99xx")
    if not user or not user.get("token"):
        errors.append("owner login must still succeed with production HMAC")
    elif not str(user["token"]).startswith("s1."):
        errors.append("owner login token should be signed when HMAC present")
    else:
        from Core_Engine.access import session_user as session_user2

        # بلا صف جلسة — الرمز الموقّع يكفي
        from Core_Engine.database import connect

        conn = connect()
        try:
            conn.execute("DELETE FROM auth_sessions")
            conn.commit()
        finally:
            conn.close()
        if not session_user2(user["token"]):
            errors.append("signed owner session must work without auth_sessions row")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK session_hmac_require_prod_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
