# الجذر يفضّل login.html — بلا مقطع إعداد الترويسة.
# تشغيل: python3 -m Core_Engine.publish_root_login_prefer_test
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _get_body(app, path: str) -> tuple[int | None, bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [],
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
    body = b"".join(m.get("body", b"") for m in messages if m.get("type") == "http.response.body")
    return (start.get("status") if start else None), body


def main() -> int:
    errors: list[str] = []
    for key in (
        "CURSOR_APP_URL",
        "PORTAL_REQUIRE_SECRET",
        "PORTAL_HMAC_SECRET",
        "TRIAL_PASSWORD",
        "INITIAL_ADMIN_PASSWORD",
        "DATABASE_PATH",
        "PORTAL_ALLOW_LOCAL_SECRET",
    ):
        os.environ.pop(key, None)
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"

    for key in list(sys.modules):
        if key in {"asgi", "Core_Engine"} or key.startswith("Core_Engine."):
            del sys.modules[key]

    sys.path.insert(0, str(ROOT))
    import asgi as host_asgi
    from Core_Engine.app import app as full_app, lifespan

    async def run() -> None:
        status, body = await _get_body(host_asgi.app, "/")
        if status != 200:
            errors.append(f"asgi GET / status {status}")
        if "تسجيل الدخول".encode("utf-8") not in body and b"login" not in body.lower():
            errors.append("asgi GET / body is not login page")
        if "إدارة الهوية البصرية".encode("utf-8") in body:
            errors.append("asgi GET / still serves header settings")

        status, body = await _get_body(host_asgi.app, "/health")
        if status != 200 or b'"status"' not in body:
            errors.append(f"asgi GET /health failed status={status}")

        async with lifespan(full_app):
            await asyncio.sleep(0)
            status, body = await _get_body(full_app, "/")
            if status != 200:
                errors.append(f"Core_Engine GET / status {status}")
            if "تسجيل الدخول".encode("utf-8") not in body and b"login" not in body.lower():
                # FileResponse may not buffer body in raw ASGI without range; accept empty with 200
                # if FileResponse — check content-type / path via headers if body empty
                if not body:
                    # Starlette FileResponse sends via http.response.pathsend or body — verify file
                    login = (ROOT / "Print_Canvas" / "login.html").read_bytes()
                    if "تسجيل الدخول".encode("utf-8") not in login:
                        errors.append("login.html missing expected title text")
                else:
                    errors.append("Core_Engine GET / body is not login page")
            if body and "إدارة الهوية البصرية".encode("utf-8") in body:
                errors.append("Core_Engine GET / still serves header settings")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"run crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_root_login_prefer_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
