# تحصين سطح النشر: بوابة مغلقة افتراضياً، بوابة /api، وخريطة البيانات بجلسة
# تشغيل: python3 -m Core_Engine.publish_portal_surface_harden_test
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    errors: list[str] = []
    portal_src = (ROOT / "Core_Engine" / "portal_session_api.py").read_text(encoding="utf-8")
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    clinics = (ROOT / "Core_Engine" / "nafs_remedial_clinics.py").read_text(encoding="utf-8")
    seed = (ROOT / "Core_Engine" / "seed_pilot_data.py").read_text(encoding="utf-8")
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")

    if "def _portal_login_enabled" not in portal_src:
        errors.append("portal login gate missing")
    if "PORTAL_LOGIN_ENABLED" not in portal_src:
        errors.append("PORTAL_LOGIN_ENABLED env missing")
    if "require_api_identity" not in app_src:
        errors.append("global API identity middleware missing")
    if "protect_sensitive_static" not in app_src:
        errors.append("sensitive static middleware missing")
    map_fn = app_src[app_src.index("def integration_map") : app_src.index("def integration_map") + 280]
    if "_auth_user" not in map_fn:
        errors.append("integration_map must require session")
    if '"1011057906"' in clinics or "'1011057906'" in clinics:
        errors.append("remedial clinics still embed teacher national ids")
    if "1036307674" in seed:
        errors.append("seed_pilot_data still embeds personal national id")
    if "apps_script_cloud/" not in gitignore or "artifacts/" not in gitignore:
        errors.append(".gitignore must exclude apps_script_cloud and artifacts from publish pack")
    import subprocess

    gas_tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "apps_script_cloud"],
        capture_output=True,
        text=True,
    )
    if (gas_tracked.stdout or "").strip():
        errors.append("apps_script_cloud must be untracked so publish pack cannot ship anonymous webapp")
    for rel in (
        "Print_Canvas/js/app-journey.js",
        "Print_Canvas/js/app-journey-accreditation-self.js",
        "Print_Canvas/js/app-journey-nafs-analytics.js",
        "Core_Engine/registers_bank/individual_assignments_templates.json",
        "Core_Engine/master_core_engine.py",
        "Core_Engine/export_pilot_seed.py",
    ):
        blob = (ROOT / rel).read_text(encoding="utf-8")
        for nid in ("1008379958", "1046940365", "1036307674", "1011057906"):
            if nid in blob:
                errors.append(f"{rel} still embeds {nid}")

    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-secret-not-for-prod"
    os.environ.pop("PORTAL_LOGIN_ENABLED", None)
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    try:
        from importlib import reload
        import Core_Engine.portal_session_api as portal

        reload(portal)
        if portal._portal_login_enabled():
            errors.append("published portal login must default closed")
        try:
            portal.portal_login_student(portal.StudentLoginBody(national_id="1099001001", guardian_phone="0501232619"))
            errors.append("student login must reject when portal closed")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) != 403:
                errors.append(f"student login unexpected: {exc}")
        try:
            portal.portal_login_parent(
                portal.ParentLoginBody(
                    phone="0501232619",
                    student_national_id="1099001001",
                    student_nid_tail="1001",
                )
            )
            errors.append("parent login must reject when portal closed")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) != 403:
                errors.append(f"parent login unexpected: {exc}")

        from Core_Engine.app import integration_map

        try:
            integration_map(x_session_token="")
            errors.append("integration_map must reject empty session")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) not in (401, 403):
                errors.append(f"integration_map unexpected: {exc}")
    finally:
        os.environ.pop("PORTAL_REQUIRE_SECRET", None)
        os.environ.pop("PORTAL_HMAC_SECRET", None)
        os.environ.pop("PORTAL_LOGIN_ENABLED", None)

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_portal_surface_harden_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
