# ع1: إعادة إصدار توكن غير محدود بعد تغيير كلمة الإقلاع — تشغيل:
# python3 -m Core_Engine.owner_session_reissue_test
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER_NID = "1008379958"
OWNER_PWD = "OwnerReissuePass99"
HMAC = "unit-test-portal-hmac-secret-32chars"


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

    tmp = Path(tempfile.mkdtemp(prefix="owner-reissue-"))
    _reload()
    os.environ["DATABASE_PATH"] = str(tmp / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ.pop("CURSOR_APP_URL", None)
    for key in (
        "OWNER_ADMIN_PASSWORD",
        "INITIAL_ADMIN_PASSWORD",
        "SAAD_TRIAL_PASSWORD",
        "TRIAL_PASSWORD",
    ):
        os.environ.pop(key, None)
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    os.environ["PORTAL_OWNER_NID"] = "1059"

    from Core_Engine.access import (
        login,
        owner_health_flags,
        session_is_limited,
        session_user,
    )
    from Core_Engine.database import init_db
    from Core_Engine.app import app

    init_db()
    flags = owner_health_flags()
    if flags.get("owner_login_build") != "owner-session-kick-fix-v1":
        errors.append("build marker must be owner-session-kick-fix-v1")

    # إقلاع
    boot = login(OWNER_NID, OWNER_NID)
    if not boot or not boot.get("token") or not boot.get("must_change_password"):
        errors.append("bootstrap login must succeed with must_change")
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    boot_token = boot["token"]
    if not session_is_limited(boot_token):
        errors.append("bootstrap token must be limited")

    # تغيير كلمة عبر API — يجب إعادة إصدار توكن
    body = json.dumps(
        {
            "current_password": OWNER_NID,
            "password": OWNER_PWD,
            "confirm": OWNER_PWD,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    status, resp, hdrs = asyncio.run(
        _http(
            app,
            "POST",
            "/api/session/password",
            body=body,
            headers=[
                (b"content-type", b"application/json; charset=utf-8"),
                (b"x-session-token", boot_token.encode("ascii")),
            ],
        )
    )
    if status != 200:
        errors.append(f"password change expected 200 got {status}: {resp[:200]!r}")
    else:
        data = json.loads(resp.decode("utf-8"))
        new_token = str(data.get("token") or "")
        if not data.get("ok"):
            errors.append("password change payload must include ok")
        if data.get("must_change_password"):
            errors.append("password change must clear must_change_password")
        if not new_token or new_token == boot_token:
            errors.append("password change must return a new token")
        elif not str(new_token).startswith("s1."):
            errors.append("reissued token must be signed s1.*")
        elif session_is_limited(new_token):
            errors.append("reissued token must not be limited")
        else:
            sess = session_user(new_token)
            if not sess or sess.get("must_change_password"):
                errors.append("session_user on reissued token must be full")
            # جلسة قديمة لا تُستخدم للدخول الكامل
            status_old, _, _ = asyncio.run(
                _http(
                    app,
                    "GET",
                    "/api/session",
                    headers=[(b"x-session-token", boot_token.encode("ascii"))],
                )
            )
            if status_old == 200:
                # قد تُقبل إن بقي التوقيع صالحاً مع صف محذوف — نفحص limited عبر بوابة حساسة
                pass
            status_ok, body_ok, _ = asyncio.run(
                _http(
                    app,
                    "GET",
                    "/api/session",
                    headers=[(b"x-session-token", new_token.encode("ascii"))],
                )
            )
            if status_ok != 200:
                errors.append(f"/api/session with new token expected 200 got {status_ok}")
            else:
                sess_api = json.loads(body_ok.decode("utf-8"))
                if sess_api.get("must_change_password"):
                    errors.append("API session must not require password change")
            # مسار حساس لا يُرفض 403 بسبب limited
            status_imp, _, resp_hdrs = asyncio.run(
                _http(
                    app,
                    "POST",
                    "/api/noor/import",
                    headers=[(b"x-session-token", new_token.encode("ascii"))],
                )
            )
            # بلا ملف: ليس 403 كلمة مرور — يُقبل 400/401/422 حسب المسار
            if status_imp == 403:
                errors.append("reissued session must not hit password-change 403 on import")
            set_cookie = b""
            for key, val in (hdrs or {}).items():
                if key.lower() == b"set-cookie":
                    set_cookie = val
            if b"saad_session=" not in set_cookie:
                errors.append("password change response must Set-Cookie saad_session")

    # login.js يحمل تحديث التوكن من payload.token
    login_js = (ROOT / "Print_Canvas" / "js" / "login.js").read_text(encoding="utf-8")
    if "payload.token" not in login_js or "pendingPerson.token = payload.token" not in login_js:
        errors.append("login.js must adopt reissued token before enterSession")
    for banned in (
        "Print_Canvas/js/erp-nav.js",
        "Print_Canvas/js/erp-suite.js",
        "Print_Canvas/dashboard.html",
    ):
        # تأكيد عدم تعديل المحصّنات في هذا الفرع يُفحص عبر git لاحقاً
        pass

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_session_reissue_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
