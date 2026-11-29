# بوابة المرحلة 2: بعد تحميل Core_Engine، دخول تجريبي من أسرار البيئة ينشئ جلسة ويوجّه لـ app-journey.
# تشغيل: python3 -m Core_Engine.publish_login_session_gate_test
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


async def _http(
    app,
    method: str,
    path: str,
    *,
    body: bytes = b"",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> tuple[int | None, bytes, list[tuple[bytes, bytes]]]:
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
    resp_headers = list((start.get("headers") or []) if start else [])
    return (start.get("status") if start else None), resp_body, resp_headers


def main() -> int:
    errors: list[str] = []

    # واجهة الدخول تشير إلى app-journey بعد النجاح
    login_js = (ROOT / "Print_Canvas" / "js" / "login.js").read_text(encoding="utf-8")
    if "app-journey.html" not in login_js:
        errors.append("login.js must navigate to app-journey.html on success")

    # قاعدة مؤقتة تحاكي مضيفاً منشوراً بلا منسوبين
    tmp = tempfile.mkdtemp(prefix="login-gate-")
    db_path = Path(tmp) / "school_1059.db"

    for key in list(sys.modules):
        if key in {"asgi", "Core_Engine"} or key.startswith("Core_Engine."):
            del sys.modules[key]

    for key in (
        "TRIAL_PASSWORD",
        "PORTAL_HMAC_SECRET",
        "PORTAL_ALLOW_LOCAL_SECRET",
        "ASGI_LOAD_DIAG",
        "DATABASE_PATH",
    ):
        os.environ.pop(key, None)

    # هويات وهمية للاختبار فقط — ليست بيانات حقيقية ولا تُرفع
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["INITIAL_ADMIN_PASSWORD"] = "Gate2TestPass99"
    os.environ["PORTAL_OWNER_NID"] = "1098765432"
    os.environ["PORTAL_OWNER_NAME"] = "مدير اختبار"

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    import asgi as host_asgi

    app = host_asgi.app
    app.block_full_load = False

    async def run() -> None:
        loaded = app._try_load()
        if loaded is None:
            errors.append(f"Core_Engine load failed: {app._load_error}")
            return

        # تهيئة القاعدة كما يفعل lifespan
        from Core_Engine.database import init_db

        init_db()

        # بدون أسرار المالك لا يُختلق مستخدم
        # (التحقق الثابت في الكود: _ensure_env_owner_admin)

        bad = json.dumps(
            {"national_id": "1098765432", "password": "wrong-password-xx"},
            ensure_ascii=False,
        ).encode("utf-8")
        status, body, _hdrs = await _http(
            app,
            "POST",
            "/api/login",
            body=bad,
            headers=[(b"content-type", b"application/json")],
        )
        if status == 503:
            errors.append("POST /api/login must reach auth (not 503)")
        if status not in (401, 403, 429):
            errors.append(f"wrong password expected 401/403 got {status} {body[:120]!r}")

        good = json.dumps(
            {"national_id": "1098765432", "password": "Gate2TestPass99"},
            ensure_ascii=False,
        ).encode("utf-8")
        status, body, hdrs = await _http(
            app,
            "POST",
            "/api/login",
            body=good,
            headers=[(b"content-type", b"application/json")],
        )
        if status != 200:
            errors.append(f"valid login expected 200 got {status} {body[:200]!r}")
            return
        try:
            data = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            errors.append("login response not json")
            return
        token = str(data.get("token") or "").strip()
        if not token:
            errors.append("login must return session token")
            return
        set_cookie = b""
        for key, value in hdrs:
            if key.lower() == b"set-cookie" and b"saad_session=" in value:
                set_cookie = value
                break
        if not set_cookie:
            errors.append("login must set saad_session cookie")

        status, body, _hdrs = await _http(
            app,
            "GET",
            "/api/session",
            headers=[(b"x-session-token", token.encode("ascii"))],
        )
        if status != 200:
            errors.append(f"GET /api/session with token expected 200 got {status}")
        else:
            try:
                session = json.loads(body.decode("utf-8"))
            except json.JSONDecodeError:
                errors.append("session not json")
                session = {}
            if str(session.get("id") or "") != "1098765432" and str(session.get("national_id") or "") != "1098765432":
                # بعض الردود تستخدم id = national_id
                if "1098765432" not in body.decode("utf-8", errors="ignore"):
                    errors.append("session payload missing owner identity")

        # البنوك تبقى محجوبة بلا جلسة
        status, _body, _hdrs = await _http(app, "GET", "/banks/approval_authorities.json")
        if status not in (401, 303, 302):
            errors.append(f"banks without session must be gated, got {status}")

        # أرقام هندية في حقل الهوية تُطابق الحساب المحفوظ ASCII
        eastern = json.dumps(
            {"national_id": "١٠٩٨٧٦٥٤٣٢", "password": "Gate2TestPass99"},
            ensure_ascii=False,
        ).encode("utf-8")
        status, body, _hdrs = await _http(
            app,
            "POST",
            "/api/login",
            body=eastern,
            headers=[(b"content-type", b"application/json")],
        )
        if status != 200:
            errors.append(f"eastern-digit national_id login expected 200 got {status} {body[:160]!r}")

        # نشر مع مستخدمين سابقين بلا المالك: يُضاف المالك ويُزامَن السر
        from Core_Engine.access import hash_password
        from Core_Engine.database import connect as db_connect

        conn = db_connect()
        try:
            conn.execute(
                """
                INSERT OR IGNORE INTO users (
                    national_id, name, role, specialty, password_hash, failed_attempts, is_active
                ) VALUES (?, ?, ?, ?, ?, 0, 1)
                """,
                ("1555555555", "منسوب قديم", "معلم", "", hash_password("OldStaffPass99")),
            )
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE national_id = ?",
                (hash_password("StaleOwnerPass99"), "1098765432"),
            )
            conn.commit()
        finally:
            conn.close()

        stale = json.dumps(
            {"national_id": "1098765432", "password": "Gate2TestPass99"},
            ensure_ascii=False,
        ).encode("utf-8")
        status, body, _hdrs = await _http(
            app,
            "POST",
            "/api/login",
            body=stale,
            headers=[(b"content-type", b"application/json")],
        )
        if status != 200:
            errors.append(f"published owner password sync expected 200 got {status} {body[:160]!r}")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"gate2 crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_login_session_gate_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
