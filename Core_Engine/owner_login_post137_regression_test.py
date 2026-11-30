# انحدار دخول المالك بعد #137 — تشغيل: python3 -m Core_Engine.owner_login_post137_regression_test
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER_NID = "1008379958"
OWNER_PWD_9 = "Owner9ch!"  # طول ٩ كما في LOGIN_OK الحي


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="post137-")
    db_path = Path(tmp) / "school_1059.db"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]

    # محاكاة إعدادات النشر بعد #137
    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["OWNER_ADMIN_PASSWORD"] = OWNER_PWD_9
    os.environ["INITIAL_ADMIN_PASSWORD"] = OWNER_PWD_9
    # HMAC بطول ٩ (سيناريو شائع بعد الربط) — كان يُرفض بعتبة ١٦ فيتم session_hmac=false
    os.environ["PORTAL_HMAC_SECRET"] = OWNER_PWD_9
    os.environ["PORTAL_FAMILY_PIN"] = "FamilyGate9"
    os.environ["SAAD_TRIAL_PASSWORD"] = "TrialPass9"
    os.environ.pop("TRIAL_PASSWORD", None)
    os.environ.pop("CURSOR_APP_URL", None)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    cfg_path = ROOT / "config" / "trial_launch.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    if cfg.get("enabled"):
        errors.append("post-137 package expects trial_launch enabled=false")

    from Core_Engine.access import (
        login,
        match_owner_env_login,
        mint_session_token,
        owner_health_flags,
        parse_signed_session_token,
        session_user,
    )
    from Core_Engine.database import init_db

    init_db()

    flags = owner_health_flags()
    if not flags.get("published_runtime"):
        errors.append("PORTAL_REQUIRE_SECRET must mark published_runtime")
    if not flags.get("session_hmac_configured"):
        errors.append("HMAC length 9 must configure session signing after post-137 fix")
    if not flags.get("owner_env_ready"):
        errors.append("owner_env_ready must be true")
    if "owner_nid_tail" in flags:
        errors.append("published health must not expose owner_nid_tail")

    hit = match_owner_env_login(OWNER_NID, OWNER_PWD_9)
    if not hit:
        errors.append("match_owner_env_login must accept 9-char OWNER_ADMIN_PASSWORD")
    good = login(OWNER_NID, OWNER_PWD_9)
    if not good or not good.get("token"):
        errors.append("login must succeed for 1008379958 with 9-char owner password under #137 settings")
    elif good.get("must_change_password"):
        errors.append("owner must not be limited")
    elif not str(good["token"]).startswith("s1."):
        errors.append("token should be signed s1.* when HMAC (≥8) present")
    else:
        from Core_Engine.database import connect

        conn = connect()
        try:
            conn.execute("DELETE FROM auth_sessions")
            conn.commit()
        finally:
            conn.close()
        if not session_user(good["token"]):
            errors.append("signed session must work across empty auth_sessions")

    # بديل: كلمة التجربة مربوطة فقط / أو المالك يكتبها بالخطأ لنفس الهوية
    os.environ["OWNER_ADMIN_PASSWORD"] = "StaleOther99"
    os.environ["INITIAL_ADMIN_PASSWORD"] = "StaleOther99"
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    from Core_Engine.access import login as login2
    from Core_Engine.database import init_db as init2

    init2()
    via_trial = login2(OWNER_NID, "TrialPass9")
    if not via_trial or not via_trial.get("token"):
        errors.append("owner NID must accept SAAD_TRIAL_PASSWORD as stuck-alias fallback")
    elif via_trial.get("must_change_password"):
        errors.append("owner via trial-alias must not be limited")

    # هندية
    eastern = login2("١٠٠٨٣٧٩٩٥٨", "TrialPass9")
    if not eastern or not eastern.get("token"):
        errors.append("eastern digits NID must login")

    tok = mint_session_token(OWNER_NID, limited=0)
    if not parse_signed_session_token(tok):
        errors.append("9-char HMAC must mint/parse signed tokens")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_login_post137_regression_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
