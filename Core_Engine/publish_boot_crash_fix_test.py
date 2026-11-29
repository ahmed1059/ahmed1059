# إقلاع النشر: GET / يجب أن ينجح فوراً بلا أسرار وبلا lifespan ثقيل وبلا 1.py المعطوب
# تشغيل: python3 -m Core_Engine.publish_boot_crash_fix_test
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
    if "_boot_background" not in app_src:
        errors.append("lifespan must boot database in background")
    gate = app_src[app_src.index("async def require_api_identity") : app_src.index("async def protect_sensitive_static")]
    if "portal_token_active" not in gate:
        errors.append("require_api_identity must validate portal tokens")
    # fail-closed: آخر except يجب ألا يمرّر الطلب
    tail = gate[gate.rfind("except Exception") :]
    if "call_next" in tail:
        errors.append("require_api_identity must fail closed on exception")
    if (ROOT / "Core_Engine" / "1.py").exists():
        errors.append("Core_Engine/1.py is invalid Python and must not ship")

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
        # بدون انتظار إكمال تهيئة القاعدة — يجب أن يجيب / فوراً
        async with lifespan(app):
            await asyncio.sleep(0)
            for path in ("/", "/health"):
                status = await _get_status(app, path)
                if status != 200:
                    errors.append(f"GET {path} status {status} without secrets/viewer")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"lifespan/GET crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_boot_crash_fix_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
