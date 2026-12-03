# python3 -m Core_Engine.security_publish_review_test
"""مراجعة أمنية للنشر: إقلاع معطّل، انتهاء جلسة القاعدة، بلا CDN/QR."""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _reload() -> None:
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]


def main() -> int:
    errors: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="sec-pub-rev-"))
    os.environ["DATABASE_PATH"] = str(tmp / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99xx"
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ.pop("CURSOR_APP_URL", None)

    _reload()
    from Core_Engine.access import SESSION_TOKEN_HOURS, login, session_user
    from Core_Engine.database import connect, init_db

    init_db()
    user = login("1008379958", "OwnerSecret99xx")
    if not user or not user.get("token"):
        errors.append("owner dedicated-password login must succeed")
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    token = str(user["token"])

    # انتهاء عمر صف الجلسة في القاعدة (حتى مع رمز موقّع ساري إن وُجد صف منتهٍ؟)
    # نزرع رمزاً معتماً قديماً ونتحقق من الرفض.
    old_token = "opaque-expired-session-token-for-test"
    stale = (datetime.now(timezone.utc) - timedelta(hours=SESSION_TOKEN_HOURS + 1)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO auth_sessions (token, national_id, created_at, limited, chosen_role)
            VALUES (?, ?, ?, 0, '')
            """,
            (old_token, "1008379958", stale),
        )
        conn.commit()
    finally:
        conn.close()
    if session_user(old_token) is not None:
        errors.append("expired auth_sessions row must be rejected by session_user")

    fresh_token = "opaque-fresh-session-token-for-test"
    fresh = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = connect()
    try:
        conn.execute(
            """
            INSERT INTO auth_sessions (token, national_id, created_at, limited, chosen_role)
            VALUES (?, ?, ?, 0, '')
            """,
            (fresh_token, "1008379958", fresh),
        )
        conn.commit()
    finally:
        conn.close()
    # بلا مفتاح توقيع على الرمز المعتم — يعتمد على صف القاعدة فقط
    if session_user(fresh_token) is None:
        errors.append("fresh auth_sessions opaque token must resolve")

    # إقلاع الهوية=كلمة مرفوض على النشر العام
    _reload()
    os.environ["DATABASE_PATH"] = str(tmp / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    for key in (
        "OWNER_ADMIN_PASSWORD",
        "OWNER_ADMIN",
        "OWNER_PASSWORD",
        "ADMIN_PASSWORD",
    ):
        os.environ.pop(key, None)
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.apps.grok.bot"
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    from Core_Engine.access import match_owner_bootstrap_login

    if match_owner_bootstrap_login("1008379958", "1008379958") is not None:
        errors.append("published must refuse NID=password bootstrap")

    # سطح الواجهة: بلا CDN طرف ثالث + lucide محلي + QR خارج التتبع
    journey = (ROOT / "Print_Canvas" / "js" / "app-journey.js").read_text(encoding="utf-8")
    for banned in (
        "cdn.jsdelivr.net",
        "unpkg.com",
        "sign-extract",
        "SIGNATURE_EXTRACT_CDN",
    ):
        if banned in journey:
            errors.append(f"app-journey must not reference {banned}")

    lucide = ROOT / "Print_Canvas" / "js" / "lucide.min.js"
    if not lucide.is_file() or lucide.stat().st_size < 1000:
        errors.append("Print_Canvas/js/lucide.min.js must be vendored locally")

    for name in ("settings.html", "plans.html", "setup.html", "registers.html"):
        html = (ROOT / "Print_Canvas" / name).read_text(encoding="utf-8")
        if "unpkg.com" in html or "jsdelivr.net" in html:
            errors.append(f"{name} must not load third-party CDN scripts")
        if 'src="js/lucide.min.js"' not in html:
            errors.append(f"{name} must load local lucide.min.js")

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    if "School_Data/trial_login_qr.png" not in gitignore:
        errors.append(".gitignore must exclude trial_login_qr.png")
    if "apps_script_cloud/" not in gitignore:
        errors.append(".gitignore must exclude apps_script_cloud from publish pack")
    import subprocess

    qr = ROOT / "School_Data" / "trial_login_qr.png"
    if qr.is_file():
        # الملف قد يبقى محلياً؛ المهم ألا يُتتبّع في git
        tracked = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "School_Data/trial_login_qr.png"],
            capture_output=True,
            text=True,
        )
        if tracked.returncode == 0:
            errors.append("trial_login_qr.png must not remain a tracked publish surface file")

    # حزمة Apps Script القديمة تبقى على القرص للتطوير المحلي، ولا تُشحَن مع النشر.
    gas_tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "apps_script_cloud"],
        capture_output=True,
        text=True,
    )
    if (gas_tracked.stdout or "").strip():
        errors.append("apps_script_cloud must not remain tracked for publish packing")

    login_html = (ROOT / "Print_Canvas" / "login.html").read_text(encoding="utf-8")
    login_js = (ROOT / "Print_Canvas" / "js" / "login.js").read_text(encoding="utf-8")
    for banned in ("staffList", "staffJson", "allRecords", "getStaffList", "staff-search"):
        if banned in login_html or banned in login_js:
            errors.append(f"public login must not embed {banned}")

    # الرمز الحيّ للمالك ما زال صالحاً بعد الاختبارات السابقة على القاعدة نفسها
    _reload()
    os.environ["DATABASE_PATH"] = str(tmp / "school_1059.db")
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "OwnerSecret99xx"
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ.pop("CURSOR_APP_URL", None)
    from Core_Engine.access import session_user as session_user_live

    if session_user_live(token) is None:
        errors.append("live signed owner token must still resolve")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK security_publish_review_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
