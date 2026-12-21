# اختبار توافق الجوّال وقالب الإطلاق المقيّد — بلا 8060 وبلا school_1059.db وبلا نشر.
from __future__ import annotations

import hashlib
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIVE = ROOT / "School_Data" / "school_1059.db"
TEMP_DB = Path(tempfile.mkdtemp(prefix="pmob-unit-")) / "isolated.db"
os.environ["DATABASE_PATH"] = str(TEMP_DB)
os.environ["PORTAL_REGISTRATION_DB"] = str(TEMP_DB)
os.environ["PORTAL_EVIDENCE_DB"] = str(TEMP_DB)
os.environ["PORTAL_EVIDENCE_STORE"] = ""
os.environ.pop("ASGI_LOAD_DIAG", None)
os.environ.pop("PORT", None)

from Core_Engine.restricted_saudi_launch import assert_restricted_template, readiness

FORBIDDEN_FILES = (
    "Print_Canvas/js/erp-nav.js",
    "Print_Canvas/js/erp-suite.js",
    "Print_Canvas/dashboard.html",
    "Print_Canvas/js/dashboard.js",
    "Print_Canvas/js/official-frame-core.js",
    "Core_Engine/app.py",
    "School_Data/school_1059.db",
)
SECRET_NAMES = (
    "APP_HMAC_SECRET",
    "HMAC_SECRET",
    "SAAD_HMAC_SECRET",
    "SESSION_HMAC_SECRET",
)
IDENTITY = (
    "المملكة العربية السعودية",
    "وزارة التعليم",
    "الإدارة العامة للتعليم بمنطقة المدينة المنورة",
    "متوسطة سعد بن الربيع الأنصاري",
)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _assert(errors: list[str], cond: bool, message: str) -> None:
    if not cond:
        errors.append(message)


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def main() -> int:
    errors: list[str] = []
    before = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    live_before = _sha(LIVE) if LIVE.is_file() else ""

    launch_errors = assert_restricted_template()
    errors.extend(launch_errors)
    report = readiness()
    _assert(errors, report["https_required"] is True, "https not required")
    _assert(errors, report["asgi_load_diag_for_visitors"] is False, "visitor diag on")
    _assert(errors, report["portal_evidence_store_empty"] is True, "evidence store on")
    _assert(errors, report["privacy_notice_visible"] is True, "privacy missing in template")
    _assert(errors, report["enabled"] is False, "launch template enabled")
    _assert(errors, report["deploy"] is False, "launch template deploys")

    pages = {
        "register": _read("Print_Canvas/portal-register.html"),
        "admin": _read("Print_Canvas/portal-register-admin.html"),
        "evidence": _read("Print_Canvas/portal-evidence.html"),
    }
    css = {
        "register": _read("Print_Canvas/css/portal-register.css"),
        "evidence": _read("Print_Canvas/css/portal-evidence.css"),
        "nafs": _read("Print_Canvas/css/app-journey-nafs-analytics.css"),
        "student": _read("Print_Canvas/css/portal-student.css"),
        "remedial": _read("Print_Canvas/css/app-journey-nafs-remedial-plan.css"),
    }
    js = {
        "register": _read("Print_Canvas/js/portal-register.js"),
        "admin": _read("Print_Canvas/js/portal-register-admin.js"),
        "evidence": _read("Print_Canvas/js/portal-evidence.js"),
    }

    for label, blob in {**pages, **css, **js}.items():
        _assert(errors, "localStorage" not in blob, f"{label} persists in the browser store")
        _assert(errors, 'class="doc-official-header"' not in blob, f"{label} uses official header")
        _assert(errors, ".doc-official-header {" not in blob, f"{label} restyles official header")
        _assert(errors, "8060" not in blob, f"{label} uses live port")
        for secret in SECRET_NAMES:
            _assert(errors, secret not in blob, f"{label} names host secret")

    for name, html in pages.items():
        _assert(errors, 'dir="rtl"' in html, f"{name} rtl missing")
        _assert(errors, "wash-board" in html, f"{name} missing wash-board")
        _assert(errors, "العودة" in html, f"{name} return missing")
        _assert(errors, "viewport-fit=cover" in html, f"{name} viewport-fit missing")
        for line in IDENTITY:
            _assert(errors, line in html, f"{name} missing identity {line}")
        _assert(errors, "ملاحظة خصوصية" in html, f"{name} privacy missing")

    _assert(errors, "toEastern" in js["register"] and "٠١٢٣٤٥٦٧٨٩" in js["register"], "eastern missing")
    _assert(errors, "toEastern" in js["admin"] and "٠١٢٣٤٥٦٧٨٩" in js["admin"], "admin eastern missing")
    _assert(errors, "toEastern" in js["evidence"] and "٠١٢٣٤٥٦٧٨٩" in js["evidence"], "evidence eastern missing")
    _assert(errors, "white-space: nowrap" in css["register"], "date nowrap missing")
    _assert(errors, ".reg-checks .reg-check" in css["register"], "short checkbox labels not pinned")
    _assert(errors, 'login-card .reg-check input[type="checkbox"]' in css["register"], "checkbox size override missing")
    _assert(errors, "width: max-content" in css["register"] and "min-width: max-content" in css["register"], "date box not max-content")
    _assert(errors, "white-space: nowrap" in css["evidence"], "evidence date nowrap missing")
    _assert(errors, "max-width: 820px" in css["register"], "register phone breakpoint missing")
    _assert(errors, "max-width: 820px" in css["evidence"], "evidence phone breakpoint missing")
    _assert(errors, "overflow-wrap: anywhere" in css["register"], "register wrap missing")
    _assert(errors, "overflow-wrap: anywhere" in css["evidence"], "evidence wrap missing")
    _assert(errors, "overflow: hidden" not in css["register"], "register hides with overflow")
    _assert(errors, "overflow: hidden" not in css["evidence"], "evidence hides with overflow")
    _assert(errors, "font-size: 16px" in css["register"], "register input size missing")
    _assert(errors, "font-size: 16px" in css["evidence"], "evidence input size missing")
    _assert(errors, "login-actions-triple" in css["evidence"] and "1fr" in css["evidence"], "evidence actions stack missing")
    _assert(errors, re.search(r"\.math-atom[\s\S]{0,80}overflow:\s*visible", css["nafs"]) or "overflow: visible" in css["nafs"], "nafs exponent clip")
    _assert(errors, "overflow-x: auto" in css["nafs"], "nafs table scroll missing")
    _assert(errors, "overflow: visible" in css["student"], "student exponent clip")
    _assert(errors, "overflow: visible" in css["remedial"], "remedial exponent clip")
    _assert(errors, "حفظ" in pages["evidence"] and "إلغاء" in pages["evidence"], "evidence save/cancel missing")

    app_py = _read("Core_Engine/app.py")
    _assert(errors, '"portal_registration_api"' in app_py, "register router missing")
    _assert(errors, '"portal_evidence_api"' in app_py, "evidence router missing")
    this_src = Path(__file__).read_text(encoding="utf-8")
    host = "Core_Engine" + ".app"
    _assert(errors, ("from " + host) not in this_src, "test imported the host app")
    _assert(errors, ("import " + host) not in this_src, "test imported the host app module")

    after = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    for path, digest in before.items():
        _assert(errors, after.get(path) == digest, f"forbidden file changed {path}")
    if live_before and LIVE.is_file() and _sha(LIVE) != live_before:
        errors.append("live school_1059.db was written")
    if TEMP_DB.resolve() == LIVE.resolve():
        errors.append("test used live db path")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
