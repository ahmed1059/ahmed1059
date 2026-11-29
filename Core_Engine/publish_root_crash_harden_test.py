# تحصين GET / على مضيف النشر: بلا أسرار، بلا زائر، بلا قراءة HTML كاملة في الذاكرة
# تشغيل: python3 -m Core_Engine.publish_root_crash_harden_test
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _get_status(app, path: str) -> int | None:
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
    return start.get("status") if start else None


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    root_fn = app_src[app_src.index("def root_page") : app_src.index("def root_page") + 700]
    if "read_text" in root_fn:
        errors.append("root_page must not read_text HTML into memory")
    if "FileResponse" not in root_fn:
        errors.append("root_page must use FileResponse")
    if 'login.html' not in root_fn:
        errors.append("root_page must prefer login.html")
    if "index.html" in root_fn:
        errors.append("root_page must not prefer index.html")
    if "_ROOT_FALLBACK_HTML" not in app_src:
        errors.append("root fallback constant missing")
    asgi_src = (ROOT / "asgi.py").read_text(encoding="utf-8")
    payload_fn = asgi_src[asgi_src.index("def _root_payload") : asgi_src.index("def _root_payload") + 500]
    if '"login.html"' not in payload_fn and "'login.html'" not in payload_fn:
        errors.append("asgi _root_payload must prefer login.html")
    if '_CANVAS / "index.html"' in payload_fn or "_CANVAS / 'index.html'" in payload_fn:
        errors.append("asgi _root_payload must not load index.html")
    if '("index.html"' in payload_fn or "('index.html'" in payload_fn:
        errors.append("asgi _root_payload must not list index.html in preference")
    if (ROOT / "Print_Canvas" / "index.html").exists():
        errors.append("Print_Canvas/index.html must be renamed away from root index name")
    if not (ROOT / "Print_Canvas" / "header-logo-settings.html").is_file():
        errors.append("header-logo-settings.html missing after rename")
    # وسطاء: / يُمرَّر قبل أي قراءة كعكة/جلسة
    for name in ("require_api_identity", "protect_sensitive_static", "hold_shared_password"):
        block = app_src[app_src.index(f"async def {name}") : app_src.index(f"async def {name}") + 900]
        if 'path in ("/", "/health")' not in block and "path in ('/', '/health')" not in block:
            errors.append(f"{name} must short-circuit / and /health before session/cookie")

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

    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]

    try:
        from Core_Engine.app import app, lifespan
    except Exception as exc:  # noqa: BLE001
        print("FAIL")
        print(" - import failed:", exc)
        return 1

    async def run() -> None:
        async with lifespan(app):
            await asyncio.sleep(0)
            for path in ("/", "/health"):
                status = await _get_status(app, path)
                if status != 200:
                    errors.append(f"published-env anonymous GET {path} status {status}")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"lifespan/GET crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_root_crash_harden_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
