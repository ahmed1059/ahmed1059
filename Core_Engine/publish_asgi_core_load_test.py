# مرحلة 2 تحميل Core_Engine عبر asgi: جذر/أصول عند الفشل، وPOST /api/login يصل للمصادقة عند النجاح.
# تشغيل: python3 -m Core_Engine.publish_asgi_core_load_test
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _http(
    app,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int | None, bytes]:
    hdrs = list(headers or [])
    if body and not any(k.lower() == b"content-length" for k, _ in hdrs):
        hdrs.append((b"content-length", str(len(body)).encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": hdrs,
        "client": ("127.0.0.1", 123),
        "server": ("test", 443),
    }
    messages: list[dict] = []
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next((m for m in messages if m.get("type") == "http.response.start"), None)
    resp_body = b"".join(m.get("body", b"") for m in messages if m.get("type") == "http.response.body")
    return (start.get("status") if start else None), resp_body


def _reset_asgi_modules() -> None:
    for key in list(sys.modules):
        if key in {"asgi", "Core_Engine"} or key.startswith("Core_Engine."):
            del sys.modules[key]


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
        "ASGI_LOAD_DIAG",
    ):
        os.environ.pop(key, None)
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    _reset_asgi_modules()
    import asgi as host_asgi

    # --- sanitize: لا مسارات مطلقة ولا أسرار في نص التشخيص ---
    class FakeErr(Exception):
        pass

    raw = FakeErr("fail at /home/ubuntu/secret/proj and password=hunter2 token=abc")
    cleaned = host_asgi._sanitize_load_error(raw)
    if "/home/" in cleaned or "ubuntu" in cleaned:
        errors.append("sanitize must strip absolute paths")
    if "hunter2" in cleaned or "token=abc" in cleaned:
        errors.append("sanitize must redact secrets")
    if "FakeErr" not in cleaned:
        errors.append("sanitize must keep exception type")

    app = host_asgi.app

    async def run_fail_path() -> None:
        # محاكاة فشل التحميل: الجذر والأصول تبقى
        app._app = None
        app.block_full_load = True
        app._load_error = "ModuleNotFoundError: No module named 'X'"
        app._load_attempted = True

        status, body = await _http(app, "GET", "/")
        if status != 200:
            errors.append(f"fail-path GET / status {status}")
        if "تسجيل الدخول".encode("utf-8") not in body:
            errors.append("fail-path GET / must be login.html")

        for path in (
            "/css/login-opening.css",
            "/js/login.js",
            "/assets/ministry_logo.png",
            "/fonts/Tajawal-Regular.ttf",
        ):
            status, _body = await _http(app, "GET", path)
            # fonts file may vary; 200 أو 404 إن غاب الملف — لا 503
            if status == 503:
                errors.append(f"fail-path asset {path} must not be 503")
            if path.endswith((".css", ".js", ".png")) and status != 200:
                errors.append(f"fail-path asset {path} status {status}")

        status, body = await _http(app, "GET", "/health")
        if status != 200:
            errors.append(f"fail-path /health status {status}")
        try:
            health = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            errors.append("fail-path /health not json")
            health = {}
        if health.get("status") != "ok":
            errors.append("fail-path /health status field")
        if health.get("core_loaded") is not False:
            errors.append("fail-path /health core_loaded must be false")
        # عند الفشل يُعرض سبب مُعقَّم للمضيف (بلا مسارات/أسرار)
        if health.get("load_error") != "ModuleNotFoundError: No module named 'X'":
            errors.append(f"fail-path /health must expose sanitized load_error, got {health.get('load_error')!r}")
        if "/home/" in str(health.get("load_error") or ""):
            errors.append("load_error must not leak absolute paths")

        status, body = await _http(app, "POST", "/api/login", body=b"{}")
        if status != 503:
            errors.append(f"fail-path POST /api/login expected 503 got {status}")
        if b"service unavailable" not in body:
            errors.append("fail-path 503 body mismatch")

    try:
        asyncio.run(run_fail_path())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"fail-path crashed: {exc}")

    # --- مسار النجاح: تحميل حقيقي وPOST يصل لطبقة auth ---
    _reset_asgi_modules()
    os.environ.pop("ASGI_LOAD_DIAG", None)
    import asgi as host_asgi2

    app2 = host_asgi2.app
    app2.block_full_load = False

    async def run_success_path() -> None:
        loaded = app2._try_load()
        if loaded is None:
            errors.append(f"_try_load failed: {app2._load_error}")
            return
        if app2._load_error is not None:
            errors.append("load_error must clear on success")

        status, body = await _http(app2, "GET", "/health")
        if status != 200:
            errors.append(f"success /health status {status}")
        health = json.loads(body.decode("utf-8"))
        if health.get("core_loaded") is not True:
            errors.append("success /health core_loaded must be true")
        if health.get("load_error"):
            errors.append("success /health must not keep a load_error string")
        # بدون ASGI_LOAD_DIAG لا يُعرض مفتاح load_error بعد النجاح
        if "load_error" in health and not os.environ.get("ASGI_LOAD_DIAG"):
            errors.append("success visitor /health must omit load_error key when loaded")

        status, body = await _http(app2, "GET", "/")
        if status != 200:
            errors.append(f"success GET / status {status}")

        payload = json.dumps(
            {"national_id": "0000000000", "password": "not-a-real-password"},
            ensure_ascii=False,
        ).encode("utf-8")
        status, body = await _http(
            app2,
            "POST",
            "/api/login",
            body=payload,
            headers=[(b"content-type", b"application/json")],
        )
        if status == 503:
            errors.append("success POST /api/login must not be 503 (auth layer unreachable)")
        if status not in (200, 400, 401, 403, 422):
            errors.append(f"success POST /api/login unexpected status {status} body={body[:200]!r}")
        # هوية خاطئة: لا جلسة ناجحة متوقعة
        if status == 200:
            try:
                data = json.loads(body.decode("utf-8"))
            except json.JSONDecodeError:
                data = {}
            if data.get("ok") is True or data.get("token") or data.get("session_token"):
                errors.append("wrong credentials must not create a session")

        # soft-include helper موجود في التطبيق
        from Core_Engine import app as core_app_mod

        if not hasattr(core_app_mod, "_include_optional_router"):
            errors.append("Core_Engine.app missing _include_optional_router soft helper")
        if not (ROOT / "Core_Engine" / "__init__.py").is_file():
            errors.append("Core_Engine/__init__.py missing")

    try:
        asyncio.run(run_success_path())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"success-path crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_asgi_core_load_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
