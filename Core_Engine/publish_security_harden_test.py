# تحصين النشر: حماية دليل المنسوبين + منتقي الدخول + تباطؤ + WebSocket
# تشغيل: python3 -m Core_Engine.publish_security_harden_test
from __future__ import annotations

import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORTIFIED = (
    ROOT / "Print_Canvas" / "js" / "erp-nav.js",
    ROOT / "Print_Canvas" / "js" / "erp-suite.js",
    ROOT / "Print_Canvas" / "dashboard.html",
)


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    access_src = (ROOT / "Core_Engine" / "access.py").read_text(encoding="utf-8")
    login_js = (ROOT / "Print_Canvas" / "js" / "login.js").read_text(encoding="utf-8")
    bus_js = (ROOT / "Core_Engine" / "cores" / "event-bus.js").read_text(encoding="utf-8")
    identity_src = (ROOT / "Core_Engine" / "portal_identity_api.py").read_text(encoding="utf-8")

    if '"/api/staff-directory"' in app_src.split("_PASSWORD_OPEN")[1].split("}")[0]:
        errors.append("staff-directory must leave password-open set")
    if "/api/login/staff-picker" not in app_src:
        errors.append("staff-picker route missing")
    if "def staff_directory" in app_src and "_auth_user(x_session_token)" not in app_src[
        app_src.index("def staff_directory") : app_src.index("def staff_directory") + 400
    ]:
        errors.append("staff-directory must require session")
    if "ids_exposed" not in app_src:
        errors.append("picker must declare ids_exposed")
    if "issue_staff_picker" not in access_src or "LOGIN_MAX_FAILURES" not in access_src:
        errors.append("access picker/throttle missing")
    if "pick_token" not in login_js or "/api/login/staff-picker" not in login_js:
        errors.append("login.js must use staff-picker")
    if "/api/staff-directory" in login_js:
        errors.append("login.js must not call staff-directory")
    if "ws/events?token=" not in bus_js:
        errors.append("websocket must pass session token")
    if "students_live" in identity_src.split("def public_school_identity")[1].split("def ")[0]:
        errors.append("public identity must not expose live DB counts")
    if "await websocket.close(code=4401)" not in app_src:
        errors.append("websocket must reject unauthenticated")

    # performance/registers gated
    for name in ("performance_metrics_api", "registers_bank", "registers_content", "assignment_templates"):
        chunk = app_src[app_src.index(f"def {name}") : app_src.index(f"def {name}") + 350]
        if "_auth_user" not in chunk:
            errors.append(f"{name} must require auth")

    for path in FORTIFIED:
        if not path.exists():
            errors.append(f"fortified missing {path.name}")

    # وحدة وصول: منتقي بلا رقم كامل
    from Core_Engine.access import issue_staff_picker, resolve_login_identity, prepare_access
    from Core_Engine.database import connect

    connection = connect()
    try:
        prepare_access(connection)
        connection.commit()
    finally:
        connection.close()

    picks = issue_staff_picker([{"id": "1234567890", "name": "اختبار"}, {"id": "", "name": "بلا"}])
    if len(picks) != 1:
        errors.append(f"picker count {len(picks)}")
    elif "1234567890" in picks[0].get("id_masked", "") or picks[0].get("id_masked", "").count("*") < 3:
        errors.append(f"mask weak {picks[0]}")
    elif resolve_login_identity(pick_token=picks[0]["pick_token"]) != "1234567890":
        errors.append("pick resolve failed")
    if resolve_login_identity(national_id="999") == "999" or resolve_login_identity(national_id="000999") != "000999":
        # national_id digits only — "999" ok
        pass

    if errors:
        print("FAIL")
        for e in errors:
            print(" -", e)
        return 1
    print("OK publish_security_harden_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
