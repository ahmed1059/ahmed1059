# بوابات T1–T4 + أمان النشر: TRIAL_PASSWORD من البيئة فقط، بلا كلمة مضمّنة في الحزمة.
# تشغيل: python3 -m Core_Engine.publish_trial_waves_test
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAL_SECRET = "TrialPass99"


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


def main() -> int:
    errors: list[str] = []

    access_src = (ROOT / "Core_Engine" / "access.py").read_text(encoding="utf-8")
    if "TRIAL_BOOTSTRAP_PASSWORD" in access_src:
        errors.append("security: TRIAL_BOOTSTRAP_PASSWORD must not exist in access.py")
    if re.search(r'["\']1448["\']', access_src):
        errors.append("security: hardcoded 1448 must not ship in access.py")
    if "١٤٤٨" in access_src:
        errors.append("security: eastern 1448 must not ship in access.py")

    journey = (ROOT / "Print_Canvas" / "js" / "app-journey.js").read_text(encoding="utf-8")
    if "signatureModalRequired && signatureModalEl" not in journey:
        errors.append("T2: Escape must not dismiss required signature modal")

    owner_html = (ROOT / "Print_Canvas" / "portal-owner.html").read_text(encoding="utf-8")
    if "panel-trial" not in owner_html:
        errors.append("T3/T4: portal-owner trial panel missing")
    if "١٤٤٨" in owner_html:
        errors.append("security: portal-owner must not embed trial digits")

    owner_js = (ROOT / "Print_Canvas" / "js" / "portal-owner.js").read_text(encoding="utf-8")
    for leak in ("bootstrap_password_display", "initial_password_display"):
        if leak in owner_js:
            errors.append(f"security: portal-owner.js must not render {leak}")

    trial_admin_src = (ROOT / "Core_Engine" / "trial_admin_api.py").read_text(encoding="utf-8")
    for leak in ("bootstrap_password_display", "initial_password_display"):
        if leak in trial_admin_src:
            errors.append(f"security: trial roster must not return {leak}")

    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    bus_js = (ROOT / "Core_Engine" / "cores" / "event-bus.js").read_text(encoding="utf-8")
    if "ws/events?token=" in bus_js or "ws/events?token=" in app_src:
        errors.append("security: websocket must not expose session token in query string")
    for name in (
        "get_daily_tasks",
        "post_daily_task",
        "post_command_room_action",
        "save_operational_plan",
        "save_improvement_plan",
        "save_nafs_card",
        "save_school_program",
        "save_program_phrase",
    ):
        chunk = app_src[app_src.index(f"def {name}") : app_src.index(f"def {name}") + 280]
        if "_auth_user" not in chunk and "_require_principal" not in chunk:
            errors.append(f"security: {name} must require session auth in-handler")

    login_js = (ROOT / "Print_Canvas" / "js" / "login.js").read_text(encoding="utf-8")
    if "١٤٤٨" in login_js or "1448" in login_js:
        errors.append("security: login.js must not embed trial password")

    cfg = json.loads((ROOT / "config" / "trial_launch.json").read_text(encoding="utf-8"))
    if cfg.get("seed_accounts"):
        errors.append("security: trial_launch seed_accounts must be false (no auto-seed on public)")
    if "١٤٤٨" in json.dumps(cfg, ensure_ascii=False) or "1448" in json.dumps(cfg):
        errors.append("security: trial_launch.json must not mention 1448")

    tmp = tempfile.mkdtemp(prefix="trial-waves-")
    db_path = Path(tmp) / "school_1059.db"
    for key in list(sys.modules):
        if key in {"asgi", "Core_Engine"} or key.startswith("Core_Engine."):
            del sys.modules[key]

    for key in (
        "TRIAL_PASSWORD",
        "PORTAL_HMAC_SECRET",
        "PORTAL_ALLOW_LOCAL_SECRET",
        "DATABASE_PATH",
        "ASGI_LOAD_DIAG",
    ):
        os.environ.pop(key, None)

    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["INITIAL_ADMIN_PASSWORD"] = "OwnerPass99xx"
    os.environ["PORTAL_OWNER_NID"] = "1098765432"
    os.environ["PORTAL_OWNER_NAME"] = "مدير اختبار"
    os.environ["TRIAL_PASSWORD"] = TRIAL_SECRET

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    import asgi as host_asgi

    app = host_asgi.app
    app.block_full_load = False

    async def run() -> None:
        if app._try_load() is None:
            errors.append(f"load failed: {app._load_error}")
            return
        from Core_Engine.access import (
            change_own_password,
            login,
            normalize_national_id,
            seed_trial_accounts,
            trial_password_for_runtime,
            trial_password_from_env,
        )
        from Core_Engine.database import connect, init_db

        init_db()
        if trial_password_from_env() != TRIAL_SECRET:
            errors.append("T1: TRIAL_PASSWORD env not read")
        if trial_password_for_runtime() != TRIAL_SECRET:
            errors.append("T1: published runtime must accept strong TRIAL_PASSWORD")

        # ضعيف على المضيف العام → يُرفض
        os.environ["TRIAL_PASSWORD"] = "1448"
        if trial_password_for_runtime():
            errors.append("security: weak TRIAL_PASSWORD must be ignored on published host")
        os.environ["TRIAL_PASSWORD"] = TRIAL_SECRET

        conn = connect()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(noor_staff)")}
            if not conn.execute(
                "SELECT 1 FROM noor_staff WHERE national_id = ?", ("1088002002",)
            ).fetchone():
                fields = ["national_id", "name", "role"]
                vals: list = ["1088002002", "معلم تجربة", "معلم"]
                if "specialty" in cols:
                    fields.append("specialty")
                    vals.append("رياضيات")
                if "assignment_role" in cols:
                    fields.append("assignment_role")
                    vals.append("")
                conn.execute(
                    f"INSERT INTO noor_staff ({', '.join(fields)}) VALUES ({', '.join('?' * len(vals))})",
                    vals,
                )
            cols_s = {r[1] for r in conn.execute("PRAGMA table_info(noor_students)")}
            if not conn.execute(
                "SELECT 1 FROM noor_students WHERE national_id = ?", ("1077001001",)
            ).fetchone():
                fields = ["national_id", "name"]
                vals = ["1077001001", "طالب تجربة"]
                for col, val in (
                    ("grade", "الأول متوسط"),
                    ("classroom", "أ"),
                    ("guardian_phone", "0500000001"),
                ):
                    if col in cols_s:
                        fields.append(col)
                        vals.append(val)
                conn.execute(
                    f"INSERT INTO noor_students ({', '.join(fields)}) VALUES ({', '.join('?' * len(vals))})",
                    vals,
                )
            conn.commit()
        finally:
            conn.close()

        seed_trial_accounts(overwrite=True)
        user = login("1088002002", TRIAL_SECRET)
        if not user or not user.get("must_change_password"):
            errors.append("T1: login with TRIAL_PASSWORD must set must_change_password")
            return
        token = user["token"]

        status, body = await _http(
            app,
            "GET",
            "/api/users",
            headers=[(b"x-session-token", token.encode("ascii"))],
        )
        if status != 403:
            errors.append(f"T1: limited session must get 403 on work API, got {status}")

        try:
            change_own_password(
                "1088002002",
                TRIAL_SECRET,
                current_password=TRIAL_SECRET,
                session_token=token,
            )
            errors.append("T1: change_own_password must reject trial secret as new password")
        except ValueError:
            pass
        try:
            change_own_password(
                "1088002002",
                "TeacherPass99",
                current_password="wrong-current",
                session_token=token,
            )
            errors.append("T1: must reject wrong current_password")
        except ValueError:
            pass
        try:
            change_own_password("1088002002", "TeacherPass99", session_token=token)
            errors.append("T1: must require current_password")
        except ValueError:
            pass
        # رمز جلسة مسروق بلا كلمة حالية صحيحة لا يكفي
        status, body = await _http(
            app,
            "POST",
            "/api/session/password",
            body=json.dumps(
                {"password": "HackerPass99", "confirm": "HackerPass99"},
                ensure_ascii=False,
            ).encode("utf-8"),
            headers=[
                (b"content-type", b"application/json"),
                (b"x-session-token", token.encode("ascii")),
            ],
        )
        if status != 400:
            errors.append(f"T1: password change without current must be 400, got {status}")
        change_own_password(
            "1088002002",
            "TeacherPass99",
            current_password=TRIAL_SECRET,
            session_token=token,
        )

        payload = json.dumps(
            {"national_id": "1088002002", "password": "TeacherPass99"},
            ensure_ascii=False,
        ).encode("utf-8")
        status, body = await _http(
            app,
            "POST",
            "/api/login",
            body=payload,
            headers=[(b"content-type", b"application/json")],
        )
        if status != 200:
            errors.append(f"T1: post-change login expected 200 got {status}")
        else:
            data = json.loads(body.decode("utf-8"))
            if data.get("must_change_password"):
                errors.append("T1: must_change_password must clear after change")
            token = data.get("token") or token

        owner_payload = json.dumps(
            {"national_id": "1098765432", "password": "OwnerPass99xx"},
            ensure_ascii=False,
        ).encode("utf-8")
        status, body = await _http(
            app,
            "POST",
            "/api/login",
            body=owner_payload,
            headers=[(b"content-type", b"application/json")],
        )
        if status != 200:
            errors.append(f"owner login HTTP expected 200 got {status}")
            return
        owner_token = str(json.loads(body.decode("utf-8")).get("token") or "")

        status, body = await _http(
            app,
            "GET",
            "/api/admin/trial/roster",
            headers=[(b"x-session-token", owner_token.encode("ascii"))],
        )
        if status != 200:
            errors.append(f"T3: roster as principal expected 200 got {status} {body[:200]!r}")
        else:
            roster = json.loads(body.decode("utf-8"))
            if "bootstrap_password_display" in roster:
                errors.append("security: roster must not include bootstrap_password_display")
            if TRIAL_SECRET in body.decode("utf-8"):
                errors.append("security: roster body must not contain TRIAL_PASSWORD value")
            for row in roster.get("staff") or []:
                if "initial_password_display" in row or "bootstrap_password" in row:
                    errors.append("security: staff roster row must not include password fields")
                    break
            if not roster.get("trial_password_configured"):
                errors.append("T3: trial_password_configured should be true when secret set")
            if roster.get("student_count", 0) < 1:
                errors.append("T3: roster must include real student fixture")
            # المضيف العام (CURSOR_APP_URL): بلا هويات/جوالات كاملة
            if not roster.get("pii_redacted"):
                errors.append("security: published roster must set pii_redacted")
            raw = body.decode("utf-8")
            if "1077001001" in raw:
                errors.append("security: published roster must not include full student national_id")
            if "0555123401" in raw:
                errors.append("security: published roster must not include full guardian phone")
            for row in roster.get("students") or []:
                if row.get("national_id") or row.get("guardian_phone"):
                    errors.append("security: published student row must omit full national_id/phone")
                    break
                masked = str(row.get("national_id_masked") or "")
                if not masked.endswith("001"):
                    errors.append("T3: masked student nid should keep last-3 of fixture")
                    break
            for row in roster.get("staff") or []:
                if row.get("national_id"):
                    errors.append("security: published staff row must omit full national_id")
                    break
            # school-identity يبقى مفتوحاً لصفحة من نحن
            status, body = await _http(app, "GET", "/api/public/school-identity")
            if status != 200:
                errors.append(f"school-identity anon allowlist expected 200 got {status}")

        # منسوب غير مخوّل: منع إضافة/حذف سجلات المنسوبين
        teacher_tok = str(token or "")
        staff_body = json.dumps(
            {"national_id": "1099008111", "name": "يجب أن يُرفض"},
            ensure_ascii=False,
        ).encode("utf-8")
        for post_path, del_path in (
            ("/api/session/staff", "/api/session/staff/1099008111"),
            ("/api/noor/staff", "/api/noor/staff/1099008111"),
        ):
            status, _body = await _http(
                app,
                "POST",
                post_path,
                body=staff_body,
                headers=[
                    (b"content-type", b"application/json"),
                    (b"x-session-token", teacher_tok.encode("ascii")),
                ],
            )
            if status != 403:
                errors.append(f"security: teacher POST {post_path} expected 403 got {status}")
            status, _body = await _http(
                app,
                "DELETE",
                del_path,
                headers=[(b"x-session-token", teacher_tok.encode("ascii"))],
            )
            if status != 403:
                errors.append(f"security: teacher DELETE {del_path} expected 403 got {status}")

        status, body = await _http(
            app,
            "POST",
            "/api/admin/trial/reset",
            body=json.dumps({"confirm": "تصفير"}, ensure_ascii=False).encode("utf-8"),
            headers=[
                (b"content-type", b"application/json"),
                (b"x-session-token", owner_token.encode("ascii")),
            ],
        )
        if status != 200:
            errors.append(f"T4: reset expected 200 got {status} {body[:200]!r}")

        again = login("1088002002", TRIAL_SECRET)
        if not again or not again.get("must_change_password"):
            errors.append("T4: after reset teacher must login with TRIAL_PASSWORD and must_change")

        status, body = await _http(app, "GET", "/banks/approval_authorities.json")
        if status not in (401, 303, 302):
            errors.append(f"banks must stay gated, got {status}")

        # بلا سر: التجربة تُغلق على المضيف العام
        os.environ.pop("TRIAL_PASSWORD", None)
        status, body = await _http(app, "GET", "/api/trial-launch")
        if status == 200:
            launch = json.loads(body.decode("utf-8"))
            if launch.get("enabled"):
                errors.append("security: trial-launch must be disabled without TRIAL_PASSWORD")

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        errors.append(f"crashed: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_trial_waves_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
