# مدخل asgi.py على المضيف: GET / و /health = 200 بلا أسرار وبلا زائر، حتى قبل/بدون Core_Engine.
# تشغيل: python3 -m Core_Engine.publish_asgi_host_adapter_test
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _get(app, path: str) -> tuple[int | None, bytes]:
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


async def _lifespan_startup(app) -> None:
    queue: asyncio.Queue = asyncio.Queue()
    await queue.put({"type": "lifespan.startup"})
    await queue.put({"type": "lifespan.shutdown"})

    async def receive():
        return await queue.get()

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    await app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send)
    types = [m.get("type") for m in sent]
    if "lifespan.startup.complete" not in types:
        raise RuntimeError(f"lifespan startup incomplete: {types}")


def main() -> int:
    errors: list[str] = []

    if not (ROOT / "asgi.py").is_file():
        errors.append("asgi.py missing at repo root")
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if 'entrypoint = "asgi:app"' not in pyproject:
        errors.append("pyproject.toml must set entrypoint = asgi:app")
    if (ROOT / "_extract_live.js").exists():
        errors.append("root _extract_live.js must be moved away (Node hijack risk)")
    if not (ROOT / "scripts" / "_extract_live.js").is_file():
        errors.append("scripts/_extract_live.js missing after move")

    for key in (
        "CURSOR_APP_URL",
        "PORTAL_REQUIRE_SECRET",
        "PORTAL_HMAC_SECRET",
        "PORTAL_OWNER_NID",
        "PORTAL_OWNER_NAME",
        "TRIAL_PASSWORD",
        "INITIAL_ADMIN_PASSWORD",
        "DATABASE_PATH",
        "PORTAL_ALLOW_LOCAL_SECRET",
    ):
        os.environ.pop(key, None)
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"

    # استيراد المدخل فقط — دون Core_Engine مسبقاً
    for key in list(sys.modules):
        if key in {"asgi", "Core_Engine"} or key.startswith("Core_Engine."):
            del sys.modules[key]

    sys.path.insert(0, str(ROOT))
    try:
        import asgi as host_asgi
    except Exception as exc:  # noqa: BLE001
        print("FAIL")
        print(" - asgi import failed:", exc)
        return 1

    if "Core_Engine.app" in sys.modules:
        errors.append("asgi.py must not import Core_Engine.app at module load")

    app = host_asgi.app

    async def run() -> None:
        # GET / و /health قبل lifespan وقبل تحميل التطبيق الكامل
        for path in ("/", "/health"):
            status, body = await _get(app, path)
            if status != 200:
                errors.append(f"pre-load GET {path} status {status}")
            if path == "/health" and b'"status"' not in body:
                errors.append("pre-load /health body missing status")
            if path == "/" and (not body or b"<" not in body):
                errors.append("pre-load / body empty or not markup")
            if path == "/":
                if b"login" not in body.lower() and "تسجيل الدخول".encode("utf-8") not in body:
                    errors.append("pre-load / must serve login.html")
                if "إدارة الهوية البصرية".encode("utf-8") in body:
                    errors.append("pre-load / must not serve header-logo settings fragment")

        await _lifespan_startup(app)

        for path in ("/", "/health"):
            status, body = await _get(app, path)
            if status != 200:
                errors.append(f"post-lifespan GET {path} status {status}")
            if path == "/" and "إدارة الهوية البصرية".encode("utf-8") in body:
                errors.append("post-lifespan / must not serve header-logo settings fragment")

        # محاكاة فشل التطبيق الكامل: الجذر يبقى 200
        app._app = None
        app.block_full_load = True
        status, _body = await _get(app, "/")
        if status != 200:
            errors.append(f"GET / must stay 200 when full app load fails, got {status}")
        status, _body = await _get(app, "/health")
        if status != 200:
            errors.append(f"GET /health must stay 200 when full app load fails, got {status}")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"adapter run crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_asgi_host_adapter_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
