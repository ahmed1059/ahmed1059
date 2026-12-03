# إقلاع كلمة مرور المالك (كلمة=الهوية عند غياب السر المخصّص) — تشغيل:
# python3 -m Core_Engine.owner_bootstrap_password_test
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER_NID = "1008379958"
OWNER_PWD = "OwnerBootPass99"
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
    return (start.get("status") if start else None), resp


def _reload_modules() -> None:
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]


def _clear_owner_passwords() -> None:
    for key in (
        "OWNER_ADMIN_PASSWORD",
        "INITIAL_ADMIN_PASSWORD",
        "SAAD_TRIAL_PASSWORD",
        "TRIAL_PASSWORD",
    ):
        os.environ.pop(key, None)


def _arm_bootstrap_env(tmp: Path, *, eastern_nid: bool = False) -> None:
    os.environ["DATABASE_PATH"] = str(tmp / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ.pop("CURSOR_APP_URL", None)
    _clear_owner_passwords()
    if eastern_nid:
        os.environ["OWNER_NATIONAL_ID"] = "١٠٠٨٣٧٩٩٥٨"
    else:
        os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    os.environ["PORTAL_OWNER_NID"] = "1059"


def main() -> int:
    errors: list[str] = []
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    # —— أ) إقلاع بلا سر مالك ≥٨ ——
    tmp_a = Path(tempfile.mkdtemp(prefix="owner-boot-a-"))
    _reload_modules()
    _arm_bootstrap_env(tmp_a)
    from Core_Engine.access import (
        login,
        match_owner_bootstrap_login,
        owner_dedicated_password_ready,
        owner_health_flags,
        session_is_limited,
        session_user,
    )
    from Core_Engine.database import init_db

    init_db()
    if owner_dedicated_password_ready():
        errors.append("أ: dedicated password must be absent for bootstrap")
    hit = match_owner_bootstrap_login(OWNER_NID, OWNER_NID)
    if not hit or not hit.get("bootstrap"):
        errors.append("أ: match_owner_bootstrap_login must succeed with NID=password")
    user = login(OWNER_NID, OWNER_NID)
    if not user or not user.get("token"):
        errors.append("أ: bootstrap login must succeed")
    elif not user.get("must_change_password"):
        errors.append("أ: must_change_password must be true")
    elif not str(user["token"]).startswith("s1."):
        errors.append("أ: token must be signed s1.* when HMAC ready")
    boot_token = (user or {}).get("token") or ""
    if boot_token and not session_is_limited(boot_token):
        errors.append("أ: bootstrap session must be limited")
    sess = session_user(boot_token) if boot_token else None
    if not sess or not sess.get("must_change_password"):
        errors.append("أ: session_user must keep must_change_password")

    # —— ب) مسار حساس يُرفض 403 قبل تغيير الكلمة ——
    _reload_modules()
    os.environ["DATABASE_PATH"] = str(tmp_a / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    _clear_owner_passwords()
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    from Core_Engine.app import app as fastapi_app

    status_b, body_b = asyncio.run(
        _http(
            fastapi_app,
            "POST",
            "/api/noor/import",
            headers=[(b"x-session-token", boot_token.encode("ascii"))],
        )
    )
    if status_b != 403:
        errors.append(f"ب: limited bootstrap must 403 on /api/noor/import, got {status_b}")
    else:
        # ترويسة X-Password-Change اختيارية عبر ASGI start headers
        pass

    # —— ج) تغيير كلمة ≥٨ ≠ الهوية ثم دخول كامل ——
    _reload_modules()
    os.environ["DATABASE_PATH"] = str(tmp_a / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    _clear_owner_passwords()
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    from Core_Engine.access import (
        change_own_password,
        login as login_c,
        session_is_limited as limited_c,
        session_user as session_c,
    )

    try:
        change_own_password(
            OWNER_NID,
            OWNER_NID,
            current_password=OWNER_NID,
            session_token=boot_token,
        )
        errors.append("ج: must reject new password equal to NID")
    except ValueError:
        pass
    new_tok = change_own_password(
        OWNER_NID,
        OWNER_PWD,
        current_password=OWNER_NID,
        session_token=boot_token,
    )
    if not new_tok or new_tok == boot_token:
        errors.append("ج: password change must reissue a distinct unlimited token")
    if limited_c(new_tok):
        errors.append("ج: reissued token must not be limited")
    if limited_c(boot_token):
        # الرمز القديم يحمل limited في التوقيع ويُحذف من الصف — يُرفض أو يبقى محدوداً
        pass
    after = session_c(new_tok)
    if not after:
        errors.append("ج: reissued token must resolve session_user")
    elif after.get("must_change_password"):
        errors.append("ج: must_change_password must clear on reissued session")
    again = login_c(OWNER_NID, OWNER_PWD)
    if not again or not again.get("token"):
        errors.append("ج: login with new password must succeed")
    elif again.get("must_change_password"):
        errors.append("ج: new-password login must not require must_change")
    elif limited_c(again["token"]):
        errors.append("ج: new login token must not be limited")
    # بوابة مفتوحة بعد الدخول الكامل
    status_ok, _ = asyncio.run(
        _http(
            fastapi_app,
            "GET",
            "/api/session",
            headers=[(b"x-session-token", (again or {}).get("token", "").encode("ascii"))],
        )
    )
    if status_ok != 200:
        errors.append(f"ج: /api/session after full login expected 200 got {status_ok}")

    # —— د) مع OWNER_ADMIN_PASSWORD ≥٨ يُرفض مسار الهوية=كلمة ——
    tmp_d = Path(tempfile.mkdtemp(prefix="owner-boot-d-"))
    _reload_modules()
    os.environ["DATABASE_PATH"] = str(tmp_d / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["OWNER_ADMIN_PASSWORD"] = OWNER_PWD
    os.environ["INITIAL_ADMIN_PASSWORD"] = OWNER_PWD
    from Core_Engine.access import (
        login as login_d,
        match_owner_bootstrap_login as match_d,
        owner_dedicated_password_ready as ready_d,
    )
    from Core_Engine.database import init_db as init_d

    init_d()
    if not ready_d():
        errors.append("د: dedicated password must be ready")
    if match_d(OWNER_NID, OWNER_NID) is not None:
        errors.append("د: bootstrap match must refuse when dedicated password exists")
    denied = login_d(OWNER_NID, OWNER_NID)
    if denied and denied.get("token"):
        errors.append("د: NID=password login must fail when OWNER_ADMIN_PASSWORD set")
    ok_d = login_d(OWNER_NID, OWNER_PWD)
    if not ok_d or not ok_d.get("token"):
        errors.append("د: login must succeed only with dedicated secret")
    elif ok_d.get("must_change_password"):
        errors.append("د: dedicated-secret owner must not be limited")

    # —— هـ) أرقام هندية في الهوية/كلمة الإقلاع ——
    tmp_e = Path(tempfile.mkdtemp(prefix="owner-boot-e-"))
    _reload_modules()
    _arm_bootstrap_env(tmp_e, eastern_nid=True)
    from Core_Engine.access import login as login_e, match_owner_bootstrap_login as match_e
    from Core_Engine.database import init_db as init_e

    init_e()
    if not match_e("١٠٠٨٣٧٩٩٥٨", "١٠٠٨٣٧٩٩٥٨"):
        errors.append("هـ: eastern NID=password must match bootstrap")
    east = login_e("١٠٠٨٣٧٩٩٥٨", "١٠٠٨٣٧٩٩٥٨")
    if not east or not east.get("token") or not east.get("must_change_password"):
        errors.append("هـ: eastern bootstrap login must succeed with must_change")
    elif east.get("id") != OWNER_NID:
        errors.append("هـ: payload id must be ASCII NID")

    # —— و) نشر عام: إقلاع الهوية=كلمة معطّل + /health بلا حقول أسرار ——
    _reload_modules()
    os.environ["DATABASE_PATH"] = str(tmp_e / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    _clear_owner_passwords()
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.apps.grok.bot"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    from Core_Engine.access import (
        match_owner_bootstrap_login as match_w,
        owner_health_flags as flags_w,
    )
    from Core_Engine.app import app as app_w

    if match_w(OWNER_NID, OWNER_NID) is not None:
        errors.append("و: published runtime must refuse NID=password bootstrap")
    flags = flags_w()
    if flags.get("owner_login_build") != "owner-session-kick-fix-v1":
        errors.append("و: owner_login_build must be owner-session-kick-fix-v1")
    for banned in (
        "owner_nid_fingerprint",
        "owner_nid_fp_match",
        "session_hmac_source",
        "owner_nid_source",
        "owner_nid_tail",
        "owner_password_lens",
        "secret_keys_present",
    ):
        if banned in flags:
            errors.append(f"و: published health must omit {banned}")
    status_h, body_h = asyncio.run(_http(app_w, "GET", "/health"))
    if status_h != 200:
        errors.append(f"و: /health expected 200 got {status_h}")
    else:
        health = json.loads(body_h.decode("utf-8"))
        if health.get("owner_login_build") != "owner-session-kick-fix-v1":
            errors.append("و: /health marker must be owner-session-kick-fix-v1")
        for banned in (
            "owner_nid_fingerprint",
            "owner_nid_fp_match",
            "session_hmac_source",
            "owner_nid_tail",
        ):
            if banned in health:
                errors.append(f"و: /health body must omit {banned}")
    access_src = (ROOT / "Core_Engine" / "access.py").read_text(encoding="utf-8")
    if "_OWNER_NID_FP_EXPECTED" in access_src or "b89972e05a95" in access_src:
        errors.append("و: fingerprint recovery must stay removed")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_bootstrap_password_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
