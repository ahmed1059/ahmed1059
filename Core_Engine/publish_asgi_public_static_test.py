# أصول عامة من asgi.py بلا Core_Engine — تنسيق صفحة الدخول على المضيف.
# تشغيل: python3 -m Core_Engine.publish_asgi_public_static_test
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _get(app, path: str) -> tuple[int | None, bytes, bytes | None]:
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
    ctype = None
    if start:
        for key, value in start.get("headers") or []:
            if key.lower() == b"content-type":
                ctype = value
                break
    return (start.get("status") if start else None), body, ctype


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

    app = host_asgi.app
    app.block_full_load = True  # إجبار مسار القرص بلا Core_Engine

    async def run() -> None:
        status, body, _ctype = await _get(app, "/")
        if status != 200:
            errors.append(f"GET / status {status}")
        if "تسجيل الدخول".encode("utf-8") not in body:
            errors.append("GET / must remain login.html")
        if "إدارة الهوية البصرية".encode("utf-8") in body:
            errors.append("GET / must not serve header settings")

        status, body, _ctype = await _get(app, "/health")
        if status != 200 or b'"status"' not in body:
            errors.append("GET /health failed")

        samples = [
            ("/css/login-opening.css", b"text/css", b".opening"),
            ("/css/fonts.css", b"text/css", b"@font-face"),
            ("/js/login.js", b"javascript", b"login"),
            ("/assets/ministry_logo.png", b"image/", None),
        ]
        for path, needle_type, needle_body in samples:
            status, body, ctype = await _get(app, path)
            if status != 200:
                errors.append(f"public asset {path} status {status}")
                continue
            if ctype is None or needle_type not in ctype.lower():
                errors.append(f"public asset {path} bad content-type {ctype!r}")
            if needle_body is not None and needle_body not in body.lower() and needle_body not in body:
                # fonts.css may use different casing; login-opening should match
                if path.endswith(".css") and needle_body not in body:
                    errors.append(f"public asset {path} unexpected body")
            if path.endswith(".png") and len(body) < 100:
                errors.append(f"public asset {path} too small")

        # path traversal / disallowed
        for path in (
            "/css/../../asgi.py",
            "/css/../login.html",
            "/assets/../../pyproject.toml",
            "/fonts/../../Core_Engine/app.py",
            "/js/../../School_Data/private/x",
        ):
            status, body, _ctype = await _get(app, path)
            if status != 404:
                errors.append(f"traversal {path} expected 404 got {status}")

        # بادئة عامة لكن ملف غير موجود
        status, _body, _ctype = await _get(app, "/css/does-not-exist-xyz.css")
        if status != 404:
            errors.append(f"missing css expected 404 got {status}")

        # خارج البادئات العامة مع block_full_load → 503
        status, body, _ctype = await _get(app, "/api/session")
        if status != 503:
            errors.append(f"non-public without Core_Engine expected 503 got {status}")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"run crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_asgi_public_static_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
