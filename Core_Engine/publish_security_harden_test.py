# تحصين النشر: حماية دليل المنسوبين + إلغاء منتقي الأسماء + تباطؤ + WebSocket
# تشغيل: python3 -m Core_Engine.publish_security_harden_test
from __future__ import annotations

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
    login_html = (ROOT / "Print_Canvas" / "login.html").read_text(encoding="utf-8")
    bus_js = (ROOT / "Core_Engine" / "cores" / "event-bus.js").read_text(encoding="utf-8")
    identity_src = (ROOT / "Core_Engine" / "portal_identity_api.py").read_text(encoding="utf-8")

    open_block = app_src.split("_PASSWORD_OPEN")[1].split("}")[0]
    if '"/api/staff-directory"' in open_block:
        errors.append("staff-directory must leave password-open set")
    if "/api/login/staff-picker" in open_block or "/api/login/staff-picker" in app_src:
        errors.append("staff-picker route must be removed")
    if "def staff_directory" in app_src and "_auth_user(x_session_token)" not in app_src[
        app_src.index("def staff_directory") : app_src.index("def staff_directory") + 400
    ]:
        errors.append("staff-directory must require session")
    if "LOGIN_MAX_FAILURES" not in access_src:
        errors.append("access throttle missing")
    if "pick_token" in login_js or "/api/login/staff-picker" in login_js or "staff-search" in login_js:
        errors.append("login.js must not use staff-picker")
    if "staff-search" in login_html or "اختر الاسم من كشف الكادر" in login_html:
        errors.append("login.html must not expose staff name picker")
    if "/api/staff-directory" in login_js:
        errors.append("login.js must not call staff-directory")
    if "ws/events?token=" in bus_js:
        errors.append("websocket must not put session token in query string")
    if "/ws/events" not in bus_js:
        errors.append("websocket client must connect to /ws/events")
    if "students_live" in identity_src.split("def public_school_identity")[1].split("def ")[0]:
        errors.append("public identity must not expose live DB counts")
    if "await websocket.close(code=4401)" not in app_src:
        errors.append("websocket must reject unauthenticated")
    ws_chunk = app_src[app_src.index("async def events_socket") : app_src.index("async def events_socket") + 900]
    if "query_params.get(\"token\")" not in ws_chunk or "_SESSION_COOKIE" not in ws_chunk:
        errors.append("websocket must reject query tokens and read HttpOnly cookie")

    for name in ("performance_metrics_api", "registers_bank", "registers_content", "assignment_templates"):
        chunk = app_src[app_src.index(f"def {name}") : app_src.index(f"def {name}") + 350]
        if "_auth_user" not in chunk:
            errors.append(f"{name} must require auth")

    for path in FORTIFIED:
        if not path.exists():
            errors.append(f"fortified missing {path.name}")

    from Core_Engine.access import login, resolve_login_identity, prepare_access
    from Core_Engine.database import connect

    connection = connect()
    try:
        prepare_access(connection)
        connection.commit()
    finally:
        connection.close()

    if resolve_login_identity(national_id="000999") != "000999":
        errors.append("national id resolve failed")
    # منتقي الأسماء مُعطّل في مسار الدخول حتى لو وُجد رمز قديم
    bogus = login("", "anything", pick_token="dead-token")
    if bogus not in (None,):
        if isinstance(bogus, dict) and bogus.get("token"):
            errors.append("pick_token must not authenticate")

    if errors:
        print("FAIL")
        for e in errors:
            print(" -", e)
        return 1
    print("OK publish_security_harden_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
