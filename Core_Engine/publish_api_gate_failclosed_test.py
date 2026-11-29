# بوابة /api مغلقة عند الخطأ، وبطاقة البوابة تُتحقق من portal_sessions
# تشغيل: python3 -m Core_Engine.publish_api_gate_failclosed_test
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _request(app, path: str, headers: list[tuple[bytes, bytes]] | None = None) -> int | None:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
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
    return start.get("status") if start else None


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    portal_src = (ROOT / "Core_Engine" / "portal_session_api.py").read_text(encoding="utf-8")

    gate = app_src[app_src.index("async def require_api_identity") : app_src.index("async def protect_sensitive_static")]
    if "return await call_next(request)" in gate[gate.rfind("except Exception") :]:
        errors.append("require_api_identity must not fail-open on exception")
    if "portal_token_active" not in gate:
        errors.append("require_api_identity must validate portal tokens")
    if "def portal_token_active" not in portal_src:
        errors.append("portal_token_active helper missing")

    for key in (
        "CURSOR_APP_URL",
        "PORTAL_REQUIRE_SECRET",
        "PORTAL_HMAC_SECRET",
        "PORTAL_LOGIN_ENABLED",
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
    from Core_Engine.portal_session_api import portal_token_active

    if portal_token_active("x"):
        errors.append("garbage portal token must be inactive")
    if portal_token_active(""):
        errors.append("empty portal token must be inactive")

    async def run() -> None:
        async with lifespan(app):
            await asyncio.sleep(0.05)
            root = await _request(app, "/")
            if root != 200:
                errors.append(f"GET / must stay 200 without viewer, got {root}")
            api = await _request(app, "/api/settings")
            if api != 401:
                errors.append(f"GET /api/settings without session must be 401, got {api}")
            fake = await _request(
                app,
                "/api/portal/me",
                headers=[(b"x-portal-token", b"x")],
            )
            if fake != 401:
                errors.append(f"GET /api/portal/me with fake token must be 401, got {fake}")
            login = await _request(app, "/api/trial-launch")
            if login != 200:
                errors.append(f"anon trial-launch must stay open, got {login}")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"runtime probe failed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_api_gate_failclosed_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
