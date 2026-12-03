# ثبات الجلسة: كعكة صالحة رغم ترويسة عالقة + عدم قناع أخطاء المسار كـ 401
# تشغيل: python3 -m Core_Engine.session_cookie_fallback_test
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER_NID = "1008379958"
OWNER_PWD = "OwnerCookieFallback99"
HMAC = "unit-test-cookie-fallback-hmac-32chars"


async def _http(app, method, path, *, body=b"", headers=None):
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
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next((m for m in messages if m.get("type") == "http.response.start"), None)
    resp = b"".join(m.get("body", b"") for m in messages if m.get("type") == "http.response.body")
    headers_out = dict(start.get("headers") or []) if start else {}
    return (start.get("status") if start else None), resp, headers_out


def _reload() -> None:
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]


def main() -> int:
    errors: list[str] = []
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    tmp = Path(tempfile.mkdtemp(prefix="session-cookie-fb-"))
    _reload()
    os.environ["DATABASE_PATH"] = str(tmp / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    os.environ["OWNER_ADMIN_PASSWORD"] = OWNER_PWD
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.apps.grok.bot"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"

    from Core_Engine.access import login, owner_health_flags, session_user
    from Core_Engine.app import app

    flags = owner_health_flags()
    if flags.get("owner_login_build") != "owner-session-kick-fix-v1":
        errors.append("build marker must be owner-session-kick-fix-v1")

    user = login(OWNER_NID, OWNER_PWD)
    if not user or not user.get("token"):
        print("FAIL")
        print(" - owner login must succeed")
        return 1
    good = str(user["token"])
    stale = "s1.stale-token-not-valid.deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"

    if session_user(stale):
        errors.append("stale token must not validate alone")

    status, body, _hdrs = asyncio.run(
        _http(
            app,
            "GET",
            "/api/session",
            headers=[
                (b"host", b"saad-school-trial.apps.grok.bot"),
                (b"x-session-token", stale.encode("ascii")),
                (b"cookie", f"saad_session={good}".encode("ascii")),
            ],
        )
    )
    if status != 200:
        errors.append(f"/api/session stale-header+cookie expected 200 got {status}")
    else:
        try:
            payload = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            payload = {}
            errors.append("/api/session body not JSON")
        if str(payload.get("id") or "") != OWNER_NID:
            errors.append("/api/session must return owner id via cookie fallback")

    status2 = None
    body2 = b""
    try:
        status2, body2, _ = asyncio.run(
            _http(
                app,
                "GET",
                "/api/settings",
                headers=[
                    (b"host", b"saad-school-trial.apps.grok.bot"),
                    (b"x-session-token", good.encode("ascii")),
                ],
            )
        )
    except Exception as exc:
        # خطأ جداول ناقصة مسموح كاستثناء/5xx — الممنوع قناعه كـ 401
        status2 = -1
        body2 = str(exc).encode("utf-8", errors="ignore")
    if status2 == 401:
        errors.append(
            "api identity/hold must not mask endpoint errors as 401 "
            f"(got 401 body={body2[:180]!r})"
        )

    from Core_Engine.database import init_db

    init_db()
    status3, body3, _ = asyncio.run(
        _http(
            app,
            "GET",
            "/api/settings",
            headers=[
                (b"host", b"saad-school-trial.apps.grok.bot"),
                (b"x-session-token", stale.encode("ascii")),
                (b"cookie", f"saad_session={good}".encode("ascii")),
            ],
        )
    )
    if status3 != 200:
        errors.append(
            f"/api/settings after init_db stale-header+cookie expected 200 got {status3} "
            f"body={body3[:200]!r}"
        )

    journey = (ROOT / "Print_Canvas" / "js" / "app-journey.js").read_text(encoding="utf-8")
    if "sign_in_required" not in journey:
        errors.append("app-journey must ignore apps-gate sign_in_required")
    if "reason=expired" not in journey:
        errors.append("expired redirect path must remain for real 401")

    hold_block = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    hold_block = hold_block.split("async def hold_shared_password", 1)[-1].split(
        '@app.get("/health")', 1
    )[0]
    if "return await call_next(request)\n    except Exception:" in hold_block:
        errors.append("hold_shared_password must not wrap call_next in except→401")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK session_cookie_fallback_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
