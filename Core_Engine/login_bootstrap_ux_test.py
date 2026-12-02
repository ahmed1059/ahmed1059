# تنبيهات إقلاع/تطابق كلمة المرور في شاشة الدخول — تشغيل:
# python3 -m Core_Engine.login_bootstrap_ux_test
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    login_js = (ROOT / "Print_Canvas" / "js" / "login.js").read_text(encoding="utf-8")
    login_html = (ROOT / "Print_Canvas" / "login.html").read_text(encoding="utf-8")

    if "للإقلاع المؤقت" not in login_js:
        errors.append("banner must explain temporary NID=password bootstrap")
    if "أسرار المالك غير جاهزة على المضيف. عيّن OWNER_NATIONAL_ID" in login_js:
        errors.append("old misleading owner_env_ready banner must be removed")
    if "updatePasswordMatchHint" not in login_js:
        errors.append("live password match hint helper missing")
    if "passwordChangeIsReady" not in login_js or "setPasswordSaveEnabled" not in login_js:
        errors.append("save gate helpers missing (ready check + disable button)")
    if "button.disabled = !enabled" not in login_js:
        errors.append("save button must be disabled until passwords are valid")
    if "الكلمتان متطابقتان" not in login_js or "الكلمتان غير متطابقتين" not in login_js:
        errors.append("match/mismatch Arabic hints missing")
    if "لا يجوز أن تساوي رقم الهوية" not in login_js:
        errors.append("must reject new password equal to national id in UI")
    if "تم حفظ الكلمة الجديدة" not in login_js:
        errors.append("post-save notice about using new password missing")
    if "password-match-hint" not in login_html:
        errors.append("login.html must include password-match-hint")
    if "وليس رقم الهوية" not in login_html and "وليس برقم الهوية" not in login_js:
        errors.append("help text must warn against using NID after change")
    if "للإقلاع المؤقت" not in login_html and "للإقلاع المؤقت" not in login_js:
        errors.append("bootstrap banner/help must remain")
    if "is-password-change" not in login_js:
        errors.append("password-change mode must toggle body.is-password-change")
    if 'gate.hidden = true' not in login_js and 'gate.hidden=true' not in login_js:
        errors.append("showPasswordChange must hide .portal-gate to avoid cramped stack")
    if "password-change-card" not in login_html:
        errors.append("login.html must use password-change-card layout")
    if "password-change-fields" not in login_html:
        errors.append("login.html must group password fields")

    for banned in ("erp-nav.js", "erp-suite.js", "dashboard.html"):
        # sanity: this test file does not instruct editing fortified paths
        if banned in login_js and "erp-nav" in banned:
            pass

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK login_bootstrap_ux_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
