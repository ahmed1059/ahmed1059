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
    for banned in (
        "owner_nid_tail",
        "owner_nid_len",
        "owner_password_lens",
        "secret_keys_present",
    ):
        if banned in flags:
            errors.append(f"published health must omit {banned}")
    if not flags.get("session_hmac_configured"):
        errors.append("published health should confirm session_hmac_configured")
    if flags.get("owner_login_build") != "owner-match-diag-v3":
        errors.append("owner_login_build marker missing")
    if "owner_nid_fingerprint" not in flags or "owner_nid_fp_match" not in flags:
        errors.append("published health must expose owner nid fingerprint flags")
    if flags.get("owner_nid_fp_match") is not True:
        errors.append("fp_match must be true for configured principal NID")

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
