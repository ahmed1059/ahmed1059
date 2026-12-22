# اختبار معزول للحسابات الطوعية — قاعدة مؤقتة، بلا 8060 وبلا school_1059.db.
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIVE = ROOT / "School_Data" / "school_1059.db"
TEMP_DIR = Path(tempfile.mkdtemp(prefix="acc-life-"))
TEMP_DB = TEMP_DIR / "isolated.db"
os.environ["DATABASE_PATH"] = str(TEMP_DB)
os.environ.pop("PORT", None)
os.environ.pop("PORTAL_EVIDENCE_STORE", None)

from fastapi import HTTPException
from starlette.requests import Request

from Core_Engine import account_lifecycle_api as acc
from Core_Engine.session_signature_api import get_user_signature_path, save_user_signature

FORBIDDEN_FILES = (
    "Print_Canvas/js/erp-nav.js",
    "Print_Canvas/js/erp-suite.js",
    "Print_Canvas/dashboard.html",
    "Print_Canvas/js/dashboard.js",
    "Print_Canvas/js/official-frame-core.js",
    "Core_Engine/app.py",
    "School_Data/school_1059.db",
)
ADMIN_TOKEN = "acc-admin-token"
STAFF_TOKEN = "acc-staff-token"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _request(path: str = "/api/accounts/register") -> Request:
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 9),
            "server": ("isolated", 0),
        }
    )


def _assert(errors: list[str], cond: bool, message: str) -> None:
    if not cond:
        errors.append(message)


def _seed() -> None:
    connection = acc.connect()
    try:
        created = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS noor_staff (
                national_id TEXT,
                name TEXT,
                role TEXT
            )
            """
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000001', '', 'مدير المدرسة', '', 1)"
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000001', ?, 0)",
            (ADMIN_TOKEN, created),
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000002', '', 'معلم', '', 1)"
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000002', ?, 0)",
            (STAFF_TOKEN, created),
        )
        connection.execute(
            "INSERT INTO noor_staff(national_id, name, role) VALUES ('1008379958', 'مدير محفوظ', 'مدير المدرسة')"
        )
        connection.execute(
            "INSERT INTO noor_staff(national_id, name, role) VALUES ('1008379958', 'مدير محفوظ', 'مدير المدرسة')"
        )
        connection.execute(
            "INSERT INTO users(id, national_id, name, role, password_hash, is_active) VALUES (101, '1008379958', '', 'مدير المدرسة', '', 1)"
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('id-101', '', 'مدير المدرسة', '', 1)"
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('id-202', '', 'معلم', '', 1)"
        )
        connection.commit()
    finally:
        connection.close()


def _detail(error: HTTPException) -> str:
    return str(error.detail)


def main() -> int:
    errors: list[str] = []
    before = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    _assert(errors, not LIVE.samefile(TEMP_DB) if LIVE.is_file() else True, "temp db is live db")
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerStable99x"
    os.environ["OWNER_OFFICIAL_EMAIL"] = "principal.bound@moe.gov.sa"
    os.environ["PORTAL_HMAC_SECRET"] = "hmac-isolated-principal-login-32x"
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("PORTAL_EVIDENCE_STORE", None)
    _seed()

    denied = None
    try:
        acc.register_account(_request(), {"official_email": "staff.one@moe.gov.sa"})
    except HTTPException as error:
        denied = error
    _assert(errors, denied is not None and denied.status_code == 400, "consent missing not 400")
    if denied is not None:
        _assert(errors, acc.CONSENT_REQUIRED in _detail(denied), "consent message missing")

    nid_body = None
    try:
        acc.register_account(
            _request(),
            {
                "official_email": "staff.one@moe.gov.sa",
                "consent": True,
                "national_id": "1000000003",
            },
        )
    except HTTPException as error:
        nid_body = error
    _assert(errors, nid_body is not None and nid_body.status_code == 400, "nid register not rejected")

    created = acc.register_account(
        _request(),
        {"official_email": "staff.one@moe.gov.sa", "consent": True, "role": "معلم"},
    )
    _assert(errors, created.get("status") == "pending", "register not pending")
    _assert(errors, acc.public_payload_is_clean(created), "public register leaked identity")
    receipt = str(created.get("receipt") or "")
    _assert(errors, receipt.startswith("acc_"), "receipt missing")

    pending_login = None
    try:
        acc.login_account(_request("/api/accounts/login"), {"login_id": "staff.one@moe.gov.sa", "password": "TempPass99"})
    except HTTPException as error:
        pending_login = error
    _assert(errors, pending_login is not None and pending_login.status_code == 403, "pending login not 403")

    staff_approve = None
    try:
        acc.admin_approve({"receipt": receipt}, x_session_token=STAFF_TOKEN)
    except HTTPException as error:
        staff_approve = error
    _assert(errors, staff_approve is not None and staff_approve.status_code == 403, "staff approve not 403")

    anon_approve = None
    try:
        acc.admin_approve({"receipt": receipt}, x_session_token="")
    except HTTPException as error:
        anon_approve = error
    _assert(errors, anon_approve is not None and anon_approve.status_code == 401, "anon approve not 401")

    approved = acc.admin_approve({"receipt": receipt}, x_session_token=ADMIN_TOKEN)
    code = str(approved.get("activation_code") or "")
    _assert(errors, len(code) == 8, "activation code missing")
    _assert(errors, approved.get("activation_delivery") == "local_code", "local delivery missing")
    _assert(errors, "email_otp" in (approved.get("send_channel_missing") or []), "email otp gap missing")
    _assert(errors, "telegram" in (approved.get("send_channel_missing") or []), "telegram gap missing")
    _assert(errors, "staff.one@moe.gov.sa" not in json.dumps(approved, ensure_ascii=False), "approve leaked email")

    pwd_before = None
    try:
        acc.login_account(
            _request("/api/accounts/login"),
            {"login_id": "staff.one@moe.gov.sa", "password": "OwnPass99"},
        )
    except HTTPException as error:
        pwd_before = error
    _assert(errors, pwd_before is not None and pwd_before.status_code == 403, "password before activate not blocked")

    first = acc.activate_account(
        _request("/api/accounts/activate"),
        {"login_id": "staff.one@moe.gov.sa", "activation_code": code},
    )
    _assert(errors, first.get("must_set_password") is True, "first login must set password")
    token = str(first.get("token") or "")
    _assert(errors, bool(token), "activation token missing")

    eq_email = None
    try:
        acc.set_own_password(
            _request("/api/accounts/password"),
            {
                "password": "staff.one@moe.gov.sa",
                "confirm": "staff.one@moe.gov.sa",
                "activation_code": code,
            },
            x_session_token=token,
        )
    except HTTPException as error:
        eq_email = error
    _assert(errors, eq_email is not None and eq_email.status_code == 400, "password=email not rejected")

    set_ok = acc.set_own_password(
        _request("/api/accounts/password"),
        {"password": "OwnPass99x", "confirm": "OwnPass99x", "activation_code": code},
        x_session_token=token,
    )
    _assert(errors, set_ok.get("ok") is True, "set password failed")
    later = acc.login_account(
        _request("/api/accounts/login"),
        {"login_id": "staff.one@moe.gov.sa", "password": "OwnPass99x"},
    )
    _assert(errors, later.get("ok") is True and later.get("must_set_password") is False, "email login after set failed")

    from Core_Engine.access import login as access_login, session_user

    owner_nid_login = acc.login_account(
        _request("/api/accounts/login"),
        {"login_id": "١٠٠٨٣٧٩٩٥٨", "password": "OwnerStable99x"},
    )
    _assert(errors, bool(owner_nid_login.get("token")), "principal transitional nid login failed")
    _assert(errors, str(owner_nid_login.get("role") or "").startswith("مدير"), "principal role missing after nid login")
    _assert(errors, "OwnerStable99x" not in json.dumps(owner_nid_login, ensure_ascii=False), "password leaked in nid login")
    _assert(errors, "principal.bound@moe.gov.sa" not in json.dumps(owner_nid_login, ensure_ascii=False), "email leaked in nid login")
    refreshed = session_user(str(owner_nid_login.get("token") or ""))
    _assert(errors, bool(refreshed) and str(refreshed.get("id") or "") == "1008379958", "session did not survive token reuse")

    owner_email_login = acc.login_account(
        _request("/api/accounts/login"),
        {"login_id": "principal.bound@moe.gov.sa", "password": "OwnerStable99x"},
    )
    _assert(errors, bool(owner_email_login.get("token")), "principal bound-email login failed")
    _assert(errors, str(owner_email_login.get("role") or "").startswith("مدير"), "principal role missing after email login")
    _assert(errors, acc.owner_email_is_bound() is True, "bound official email flag false")
    _assert(errors, "principal.bound@moe.gov.sa" not in json.dumps(owner_email_login, ensure_ascii=False), "email leaked in email login")

    direct = access_login("1008379958", "OwnerStable99x")
    _assert(errors, bool(direct and direct.get("token")), "direct /api/login path failed")
    relogin = access_login("1008379958", "OwnerStable99x")
    _assert(errors, bool(relogin and relogin.get("token")), "logout/login reuse failed")

    dup = None
    try:
        acc.register_account(
            _request(),
            {"official_email": "staff.one@moe.gov.sa", "consent": True},
        )
    except HTTPException as error:
        dup = error
    _assert(errors, dup is not None and dup.status_code == 409, "duplicate email not unique")

    manual = acc.admin_manual_add({"handle": "وسم-بلا-بريد", "role": "منسوب"}, x_session_token=ADMIN_TOKEN)
    handle_code = str(manual.get("activation_code") or "")
    _assert(errors, len(handle_code) == 8, "manual code missing")
    _assert(errors, "وسم-بلا-بريد" not in json.dumps(acc.account_status(receipt="missing"), ensure_ascii=False), "status leaked handle")
    handle_first = acc.activate_account(
        _request("/api/accounts/activate"),
        {"login_id": "وسم-بلا-بريد", "activation_code": handle_code},
    )
    acc.set_own_password(
        _request("/api/accounts/password"),
        {"password": "HandlePass9", "confirm": "HandlePass9", "activation_code": handle_code},
        x_session_token=str(handle_first.get("token") or ""),
    )

    connection = acc.connect()
    try:
        items = acc.list_account_items(connection)
    finally:
        connection.close()
    nids = [item.get("account_key") for item in items]
    displays = [item.get("display") for item in items]
    _assert(errors, nids.count("id-101") == 0, "synthetic id-101 card remains")
    _assert(errors, nids.count("1008379958") == 1, "owner 1008379958 not a single card")
    _assert(errors, nids.count("id-202") == 1, "unrelated saved card must stay")
    _assert(errors, displays.count("staff.one@moe.gov.sa") == 1, "email card missing or duplicated")
    _assert(errors, "1000000003" not in nids, "invented person appeared")

    index_row = sqlite3.connect(str(TEMP_DB)).execute(
        "SELECT sql FROM sqlite_master WHERE name = 'ux_users_official_email'"
    ).fetchone()
    _assert(errors, bool(index_row and "UNIQUE" in str(index_row[0]).upper()), "unique email index missing")

    status = acc.account_status(receipt=receipt)
    _assert(errors, acc.public_payload_is_clean(status) or status.get("status") in acc.STATUSES, "status payload")
    _assert(errors, "staff.one" not in json.dumps(status, ensure_ascii=False), "status leaked email")
    _assert(errors, "مدير محفوظ" not in json.dumps(status, ensure_ascii=False), "status leaked name")

    html = (ROOT / "Print_Canvas" / "portal-register.html").read_text(encoding="utf-8")
    js = (ROOT / "Print_Canvas" / "js" / "portal-register.js").read_text(encoding="utf-8")
    login_html = (ROOT / "Print_Canvas" / "login.html").read_text(encoding="utf-8")
    aj_html = (ROOT / "Print_Canvas" / "app-journey.html").read_text(encoding="utf-8")
    aj_js = (ROOT / "Print_Canvas" / "js" / "app-journey-planning.js").read_text(encoding="utf-8")
    aj_sig = (ROOT / "Print_Canvas" / "js" / "app-journey.js").read_text(encoding="utf-8")
    for blob, label in ((html, "html"), (js, "js"), (login_html, "login"), (aj_html, "aj-html"), (aj_js, "aj-js")):
        _assert(errors, "localStorage." not in blob and "localStorage[" not in blob, f"{label} persists in the browser store")
        _assert(errors, "doc-official-header" not in blob, f"{label} uses official header")
    _assert(errors, 'id="account-form"' in html and "consent" in html, "account form/consent missing")
    _assert(errors, "national_id" not in html.split("account-form")[1].split("</form>")[0] if "account-form" in html else False, "account form asks nid")
    _assert(errors, 'id="national-id"' not in html, "register page mixed national-id")
    _assert(errors, 'id="account-email"' not in login_html, "login page mixed account-email")
    _assert(errors, "OWNER_ADMIN_PASSWORD" not in html and "OWNER_ADMIN_PASSWORD" not in login_html, "secret name in public html")
    _assert(errors, "/api/accounts/register" in js, "register endpoint missing in js")
    _assert(errors, "/api/accounts/status" in js, "staff follow-up status path missing")
    _assert(errors, "/api/portal/register/status" in js, "student follow-up status path missing")
    _assert(errors, "account-login-form" in login_html and "account-login-id" in login_html, "email login missing on login page")
    _assert(errors, login_html.find("account-login-form") < login_html.find("national-id"), "Madrasati email is not the primary login")
    _assert(errors, login_html.find("account-login-form") < login_html.find("account-register-form"), "register is before Madrasati login")
    _assert(errors, "بريد مدرستي الرسمي" in login_html, "Madrasati email label missing")
    _assert(errors, "login-legacy" in login_html and "national-id" in login_html, "transitional nid login missing")
    _assert(errors, "account-register-form" in login_html and "account-register-consent" in login_html, "voluntary register missing on login")
    _assert(errors, "ليست البريد" in login_html or "لا تُستخدم البريد" in login_html, "email-as-password warning missing")
    _assert(errors, "بريد مدرستي الرسمي" in html, "register Madrasati label missing")
    login_js = (ROOT / "Print_Canvas" / "js" / "account-login.js").read_text(encoding="utf-8")
    _assert(errors, "/api/accounts/register" in login_js, "login register post missing")
    _assert(errors, "password" in login_js and "loginId" in login_js, "login client missing password check")
    _assert(errors, 'getElementById("national-id")' not in login_js, "staff login reads national-id")
    _assert(errors, 'getElementById("account-email")' not in login_js, "staff login reads account-email")
    _assert(errors, '"/api/login"' in login_js, "transitional nid path missing in staff form")
    mask_js = (ROOT / "Print_Canvas" / "js" / "national-id-mask.js").read_text(encoding="utf-8")
    _assert(errors, "account-email" in mask_js, "mask does not skip account-email")
    _assert(errors, "aj-account-manual" in aj_html and "وسم" in aj_html, "manual add form missing")
    _assert(errors, "/api/accounts/admin/manual" in aj_js, "manual add api missing")
    _assert(errors, "login_id" in aj_js and "status_ar" in aj_js, "account cards not using login id")
    _assert(errors, "fetchSessionSignatureDataUrl" in aj_sig, "signature fetch missing")
    _assert(errors, "has_signature" in aj_sig, "signature has_signature gate missing")

    # ثبات التوقيع: الحفظ يُبقي المسار، والقراءة تجده بعد التفريغ.
    connection = acc.connect()
    try:
        connection.execute(
            "INSERT OR IGNORE INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000099', '', 'معلم', '', 1)"
        )
        connection.commit()
    finally:
        connection.close()
    ink = (
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    try:
        from PIL import Image
        import base64
        import io

        image = Image.new("RGBA", (240, 90), (255, 255, 255, 255))
        for x in range(30, 210):
            for y in range(38, 46):
                image.putpixel((x, y), (10, 10, 10, 255))
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        saved = save_user_signature("1000000099", data_url)
        _assert(errors, bool(saved.get("signature_path")), "signature save path missing")
        _assert(errors, bool(get_user_signature_path("1000000099")), "signature path empty after save")
        connection = acc.connect()
        try:
            connection.execute("UPDATE users SET signature_path = '' WHERE national_id = '1000000099'")
            connection.commit()
        finally:
            connection.close()
        recovered = get_user_signature_path("1000000099")
        _assert(errors, bool(recovered), "signature path not recovered from disk")
    except Exception as error:  # noqa: BLE001
        errors.append(f"signature persist check: {type(error).__name__}: {error}")

    app_py = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    _assert(errors, '"planning_session_api"' in app_py, "planning router missing")
    this_src = Path(__file__).read_text(encoding="utf-8")
    host = "Core_Engine" + ".app"
    _assert(errors, ("from " + host) not in this_src, "test imported the host app")
    planning = (ROOT / "Core_Engine" / "planning_session_api.py").read_text(encoding="utf-8")
    _assert(errors, "include_router(account_lifecycle.router)" in planning, "lifecycle router not mounted")
    accounts_fn = planning.split("def list_accounts", 1)[-1].split("def set_account_active", 1)[0]
    _assert(errors, "except (sqlite3.Error, IndexError, KeyError, TypeError)" in accounts_fn, "accounts list still fails closed on optional read")
    life_src = (ROOT / "Core_Engine" / "account_lifecycle_api.py").read_text(encoding="utf-8")
    _assert(errors, "AS has_password" in life_src, "accounts fallback missing has_password alias")
    _assert(errors, ("from " + host) not in life_src, "lifecycle imported host app")
    _assert(errors, "from Core_Engine import app" not in life_src, "lifecycle imported app module")
    _assert(errors, "attach_host_gates" in life_src, "host gate attach missing")
    _assert(errors, "_with_host_session_cookie" in life_src, "session cookie attach missing")
    _assert(errors, "_attach_session_cookie" in life_src, "host cookie helper not referenced")
    _assert(errors, 'href="login.html">العودة</a>' in html.split('id="status-form"', 1)[-1].split("</form>", 1)[0], "follow-up tab missing return")

    dummy = type("Host", (), {})()
    dummy._API_ANON_OPEN = {"/api/login"}
    dummy._PASSWORD_OPEN = {"/api/login"}
    dummy._PUBLIC_STATIC_EXACT = {"/login.html"}

    def fake_attach(response, request, token):
        tok = str(token or "")
        if tok:
            response.set_cookie(key="saad_session", value=tok, httponly=True, samesite="lax", path="/")
        return response

    dummy._attach_session_cookie = fake_attach
    previous = sys.modules.get(host)
    sys.modules[host] = dummy
    try:
        acc.attach_host_gates()
        _assert(errors, "/api/accounts/register" in dummy._API_ANON_OPEN, "anon register not attached")
        _assert(errors, "/api/accounts/login" in dummy._API_ANON_OPEN, "anon login not attached")
        _assert(errors, "/api/accounts/activate" in dummy._API_ANON_OPEN, "anon activate not attached")
        _assert(errors, "/api/portal/register/options" in dummy._API_ANON_OPEN, "portal register options not attached")
        _assert(errors, "/api/accounts/password" in dummy._PASSWORD_OPEN, "limited password path not attached")
        _assert(errors, "/portal-register.html" in dummy._PUBLIC_STATIC_EXACT, "register html not public")
        from fastapi import FastAPI

        mini = FastAPI()
        mini.include_router(acc.router)
        body = json.dumps(
            {"login_id": "principal.bound@moe.gov.sa", "password": "OwnerStable99x"}
        ).encode("utf-8")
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

        import asyncio

        asyncio.run(
            mini(
                {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "http",
                    "path": "/api/accounts/login",
                    "raw_path": b"/api/accounts/login",
                    "query_string": b"",
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                    "client": ("127.0.0.1", 9),
                    "server": ("isolated", 0),
                },
                receive,
                send,
            )
        )
        start = next((item for item in messages if item.get("type") == "http.response.start"), None)
        raw = b"".join(item.get("body", b"") for item in messages if item.get("type") == "http.response.body")
        status = start.get("status") if start else None
        header_map = {
            key.decode("latin1").lower(): value.decode("latin1")
            for key, value in (start.get("headers") or [])
        } if start else {}
        cookie_header = header_map.get("set-cookie") or ""
        text = raw.decode("utf-8", errors="ignore")
        _assert(errors, status == 200, "http email login not 200")
        _assert(errors, "saad_session=" in cookie_header, "http email login missing session cookie")
        _assert(errors, "principal.bound@moe.gov.sa" not in text, "http email login leaked email")
    finally:
        if previous is None:
            sys.modules.pop(host, None)
        else:
            sys.modules[host] = previous

    staffless = acc.connect()
    try:
        staffless.execute("DROP TABLE IF EXISTS noor_staff")
        staffless.commit()
        items = acc.list_account_items(staffless)
        _assert(errors, isinstance(items, list) and len(items) > 0, "accounts list without staff table failed")
    except Exception as error:  # noqa: BLE001
        errors.append("accounts optional staff read: " + type(error).__name__)
    finally:
        staffless.close()

    after = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    for path, digest in before.items():
        _assert(errors, after.get(path) == digest, f"forbidden file changed {path}")

    if errors:
        print("FAIL")
        for item in errors:
            print("-", item)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
