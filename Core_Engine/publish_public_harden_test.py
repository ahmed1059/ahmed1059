# تحصين النشر العام — تشغيل: python3 -m Core_Engine.publish_public_harden_test
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    tmp = tempfile.mkdtemp(prefix="pub-harden-")
    os.environ["DATABASE_PATH"] = str(Path(tmp) / "school_1059.db")
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine.") or key == "asgi":
            del sys.modules[key]

    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99xx"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    os.environ["TRIAL_PASSWORD"] = "TrialSecret99"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ.pop("PORTAL_LOGIN_ENABLED", None)
    os.environ.pop("PORTAL_FAMILY_PIN", None)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    cfg = json.loads((ROOT / "config" / "trial_launch.json").read_text(encoding="utf-8"))
    if cfg.get("enabled"):
        errors.append("trial_launch.json must ship with enabled=false")

    from Core_Engine.access import owner_health_flags
    from Core_Engine.nafs_visual_integrity import sanitize_diagram_svg
    from Core_Engine.portal_session_api import _family_pin_ok, _public_question

    flags = owner_health_flags()
    allowed = {
        "owner_env_ready",
        "session_hmac_configured",
        "published_runtime",
        "owner_login_build",
    }
    extra = set(flags) - allowed
    if extra:
        errors.append(f"published health must stay minimal, unexpected keys: {sorted(extra)}")
    for banned in (
        "owner_nid_tail",
        "owner_nid_len",
        "owner_password_lens",
        "secret_keys_present",
        "owner_nid_source",
        "owner_nid_fingerprint",
        "owner_nid_fp_match",
        "owner_nid_looks_like_school_code",
        "owner_nid_configured",
        "owner_password_configured",
        "session_hmac_source",
        "session_hmac_fail_reason",
        "session_hmac_key_present",
        "session_hmac_env_fail_reason",
        "trial_password_configured",
        "owner_password_ready_count",
        "owner_password_aliases_agree",
    ):
        if banned in flags:
            errors.append(f"published health must omit {banned}")
    if not flags.get("session_hmac_configured"):
        errors.append("published health should confirm session_hmac_configured")
    if not flags.get("owner_env_ready"):
        errors.append("published health should confirm owner_env_ready")
    if flags.get("owner_login_build") != "owner-session-kick-fix-v1":
        errors.append("owner_login_build marker missing")

    access_src = (ROOT / "Core_Engine" / "access.py").read_text(encoding="utf-8")
    if "_OWNER_NID_FP_EXPECTED" in access_src or "owner_nid_fingerprint" in access_src:
        errors.append("access.py must not ship owner NID fingerprint recovery")
    if (ROOT / "Core_Engine" / "owner_login_match_diagnose_test.py").is_file():
        errors.append("owner_login_match_diagnose_test.py must be removed from the package")

    bad = '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>'
    if sanitize_diagram_svg(bad):
        errors.append("dangerous SVG must be stripped")
    pub = _public_question(
        {
            "id": 1,
            "domain": "math",
            "skill": "s",
            "stem": "س",
            "choices": ["أ", "ب", "ج", "د"],
            "diagram_svg": bad,
        }
    )
    if pub.get("diagram_svg"):
        errors.append("_public_question must not return unsanitized SVG")

    if _family_pin_ok("anything"):
        errors.append("published family pin must fail when PORTAL_FAMILY_PIN unset")
    os.environ["PORTAL_FAMILY_PIN"] = "FamilyGate9"
    for key in list(sys.modules):
        if key.startswith("Core_Engine.portal_session_api"):
            del sys.modules[key]
    from Core_Engine.portal_session_api import _family_pin_ok as pin_ok2

    if not pin_ok2("FamilyGate9"):
        errors.append("correct family pin must pass on published")
    if pin_ok2("wrong-pin"):
        errors.append("wrong family pin must fail")

    src = (ROOT / "Core_Engine" / "portal_session_api.py").read_text(encoding="utf-8")
    if "SELECT national_id FROM noor_students WHERE COALESCE(is_deleted,0)=0" in src and "_qr_code_for(cand" in src:
        errors.append("student QR login must not scan all noor_students rows")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_public_harden_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
