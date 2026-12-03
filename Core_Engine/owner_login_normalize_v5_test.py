# دخول المالك بعد secure-health-v4 مع تطبيع الأسرار — تشغيل: python3 -m Core_Engine.owner_login_normalize_v5_test
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER_NID = "1008379958"
OWNER_PWD = "OwnerNormPass99"


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="owner-norm-v5-")
    os.environ["DATABASE_PATH"] = str(Path(tmp) / "school_1059.db")

    def reload():
        for key in list(sys.modules):
            if key == "Core_Engine" or key.startswith("Core_Engine."):
                del sys.modules[key]

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    # ١) نشر: هوية عربية + اقتباس محيط حول الهوية وكلمة المرور
    reload()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ["OWNER_NATIONAL_ID"] = f'"١٠٠٨٣٧٩٩٥٨"'
    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["OWNER_ADMIN_PASSWORD"] = f'"{OWNER_PWD}"'
    os.environ["INITIAL_ADMIN_PASSWORD"] = f"'{OWNER_PWD}'"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"

    from Core_Engine.access import (
        login,
        match_owner_env_login,
        normalize_national_id,
        owner_env_ready,
        owner_health_flags,
        owner_nid_valid,
        prepare_access,
    )
    from Core_Engine.database import connect, init_db

    init_db()
    if normalize_national_id("١٠٠٨٣٧٩٩٥٨") != OWNER_NID:
        errors.append("Arabic-Indic NID must normalize to ASCII")
    if normalize_national_id("۱۰۰۸۳۷۹۹۵۸") != OWNER_NID:
        errors.append("Persian/extended NID must normalize to ASCII")
    if not owner_nid_valid(OWNER_NID):
        errors.append("canonical owner NID must be valid")
    if owner_nid_valid("0000001059"):
        errors.append("zero-padded school code must be rejected")
    if not owner_env_ready():
        errors.append("quoted eastern OWNER_NATIONAL_ID must make owner_env_ready")

    flags = owner_health_flags()
    if flags.get("owner_login_build") != "owner-session-kick-fix-v1":
        errors.append("published build marker must be owner-session-kick-fix-v1")
    for banned in (
        "owner_nid_fingerprint",
        "owner_nid_fp_match",
        "session_hmac_source",
        "owner_nid_source",
        "owner_nid_tail",
    ):
        if banned in flags:
            errors.append(f"published health must omit {banned}")
    if not flags.get("session_hmac_configured") or not flags.get("owner_env_ready"):
        errors.append("published health must keep ready booleans")

    hit = match_owner_env_login(OWNER_NID, OWNER_PWD)
    if not hit:
        errors.append("match must accept ASCII login against quoted eastern env NID")
    hit_east = match_owner_env_login("١٠٠٨٣٧٩٩٥٨", OWNER_PWD)
    if not hit_east:
        errors.append("match must accept Arabic-Indic login NID")

    user = login(OWNER_NID, OWNER_PWD)
    if not user or not user.get("token"):
        errors.append("login 1008379958 must succeed after normalize-v5")
    elif user.get("id") != OWNER_NID:
        errors.append("login payload id must be ASCII owner NID")
    elif not str(user["token"]).startswith("s1."):
        errors.append("owner token must be signed s1.*")

    # مزامنة الحساب عند prepare_access
    conn = connect()
    try:
        prepare_access(conn)
        conn.commit()
        row = conn.execute(
            "SELECT national_id, role FROM users WHERE national_id = ?",
            (OWNER_NID,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        errors.append("prepare_access must sync owner row for normalized NID")
    elif "مدير" not in str(row[1] or ""):
        errors.append("synced owner role should be system manager")

    # ٢) هوية ممتدة (فارسية) في السر + كلمة بعلامات اقتباس ذكية
    reload()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = "۱۰۰۸۳۷۹۹۵۸"
    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["OWNER_ADMIN_PASSWORD"] = "\u201c" + OWNER_PWD + "\u201d"
    os.environ["INITIAL_ADMIN_PASSWORD"] = "\u201c" + OWNER_PWD + "\u201d"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    from Core_Engine.access import login as login2
    from Core_Engine.database import init_db as init2

    init2()
    persian = login2(OWNER_NID, OWNER_PWD)
    if not persian or not persian.get("token"):
        errors.append("Persian env NID + smart-quoted password must login")

    # ٣) لا بصمة ثابتة في المصدر
    access_src = (ROOT / "Core_Engine" / "access.py").read_text(encoding="utf-8")
    if "_OWNER_NID_FP_EXPECTED" in access_src or "b89972e05a95" in access_src:
        errors.append("fingerprint recovery must stay removed")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_login_normalize_v5_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
