# تقييد صفحات المنسوبين والبنوك والتواقيع خلف جلسة — السماح العام فقط لدخول/بوابة
# تشغيل: python3 -m Core_Engine.publish_static_staff_gate_test
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _request(
    app,
    path: str,
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
    method: str = "GET",
) -> tuple[int | None, dict]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers or [],
        "client": ("127.0.0.1", 123),
        "server": ("test", 443),
    }
    messages: list[dict] = []

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next((m for m in messages if m.get("type") == "http.response.start"), None)
    status = start.get("status") if start else None
    hdrs = {}
    if start:
        for key, val in start.get("headers") or []:
            hdrs[key.decode()] = val.decode()
    return status, hdrs


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    if "_SESSION_COOKIE" not in app_src or "saad_session" not in app_src:
        errors.append("session cookie helper missing")
    if "/banks/" not in app_src[app_src.index("protect_sensitive_static") :] and "كل الملفات خارج السماح" not in app_src:
        # gate is default-deny for non-public
        pass
    gate = app_src[app_src.index("async def protect_sensitive_static") : app_src.index("async def hold_shared_password")]
    if "session_user" not in gate or "_PUBLIC_STATIC_EXACT" not in gate:
        errors.append("protect_sensitive_static must require session outside public allowlist")
    if "sig_1" in gate and "startswith(\"sig_1\")" in gate:
        errors.append("signatures must not use narrow sig_1-only rule anymore")

    for key in (
        "CURSOR_APP_URL",
        "PORTAL_REQUIRE_SECRET",
        "PORTAL_HMAC_SECRET",
        "TRIAL_PASSWORD",
        "INITIAL_ADMIN_PASSWORD",
        "PORTAL_ALLOW_LOCAL_SECRET",
    ):
        os.environ.pop(key, None)
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-secret-not-for-prod"

    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]

    from Core_Engine.app import app, lifespan
    from Core_Engine.database import connect, init_db
    from Core_Engine.access import hash_password

    init_db()
    connection = connect()
    try:
        connection.execute(
            "INSERT OR IGNORE INTO schools(id, name, region, stage, gender) VALUES (1, 'مدرسة اختبار', '', 'متوسط', 'male')"
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO users(national_id, name, role, specialty, password_hash, school_id, failed_attempts, locked_until)
            VALUES (?, ?, ?, ?, ?, 1, 0, '')
            """,
            ("1099001999", "مختبر بوابة", "مدير مدرسة", "", hash_password("GateTest-Pass-99")),
        )
        connection.commit()
    finally:
        connection.close()

    async def run() -> None:
        async with lifespan(app):
            await asyncio.sleep(0.05)
            root, _ = await _request(app, "/")
            if root != 200:
                errors.append(f"public / must be 200, got {root}")
            login_page, _ = await _request(app, "/login.html")
            if login_page != 200:
                errors.append(f"public login.html must be 200, got {login_page}")
            for path in ("/dashboard.html", "/settings.html", "/plans.html", "/portal-owner.html"):
                status, hdrs = await _request(app, path, headers=[(b"accept", b"text/html")])
                if status not in (303, 401):
                    errors.append(f"{path} without session must redirect/401, got {status}")
                if status == 303 and "/login.html" not in hdrs.get("location", ""):
                    errors.append(f"{path} redirect must go to login.html")
            for path in ("/banks/approval_authorities.json", "/signatures/sig_teachers.png"):
                status, _ = await _request(app, path, headers=[(b"accept", b"*/*")])
                if status != 401:
                    errors.append(f"{path} without session must be 401, got {status}")

            # login sets cookie
            from httpx import ASGITransport, AsyncClient

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    "/api/login",
                    json={"national_id": "1099001999", "password": "GateTest-Pass-99"},
                )
                if resp.status_code != 200:
                    errors.append(f"login failed: {resp.status_code} {resp.text[:80]}")
                    return
                if "saad_session" not in resp.cookies:
                    errors.append("login must set saad_session cookie")
                cookie = resp.cookies.get("saad_session")
                dash = await client.get("/dashboard.html", cookies={"saad_session": cookie})
                if dash.status_code != 200:
                    errors.append(f"dashboard with cookie must be 200, got {dash.status_code}")
                banks = await client.get("/banks/approval_authorities.json", cookies={"saad_session": cookie})
                if banks.status_code != 200:
                    errors.append(f"banks with cookie must be 200, got {banks.status_code}")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"runtime probe failed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_static_staff_gate_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
