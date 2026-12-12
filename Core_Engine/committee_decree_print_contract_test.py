# عقد طباعة قرارات اللجان: قرار عام بأسماء فقط، قرار مستقل، توقيع مدير منفرد.
# تشغيل: python3 -m Core_Engine.committee_decree_print_contract_test
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMITTEES_JS = ROOT / "Print_Canvas" / "js" / "app-journey-committees.js"
MASTER_JS = ROOT / "Core_Engine" / "cores" / "print-master-core.js"
SHELL_CSS = ROOT / "Print_Canvas" / "css" / "print-shell.css"
MASTER_CSS = ROOT / "Print_Canvas" / "css" / "print-master.css"
BANK = ROOT / "Print_Canvas" / "data" / "committees-bank.json"
LOCKED = (
    ROOT / "Print_Canvas" / "js" / "erp-nav.js",
    ROOT / "Print_Canvas" / "js" / "erp-suite.js",
    ROOT / "Print_Canvas" / "dashboard.html",
    ROOT / "Print_Canvas" / "js" / "official-frame-core.js",
    ROOT / "School_Data" / "school_1059.db",
)


def main() -> int:
    errors: list[str] = []
    js = COMMITTEES_JS.read_text(encoding="utf-8")
    master_js = MASTER_JS.read_text(encoding="utf-8")
    shell = SHELL_CSS.read_text(encoding="utf-8")
    master_css = MASTER_CSS.read_text(encoding="utf-8")
    bank = json.loads(BANK.read_text(encoding="utf-8"))

    if "مرجع التشكيل" in js:
        errors.append("print JS still emits formation stamp")
    if "numberedNamesHtml" not in js or "aj-committee-name-list" not in js:
        errors.append("general decree missing numbered names list")
    if "independentTitle" not in js or "اللجان المدرسية" not in js:
        errors.append("independent title must reject generic school-committees label")
    if 'roleTitle: "مدير المدرسة"' not in js or "maxColumns: 1" not in js:
        errors.append("principal-only signoff missing")
    if "resolveMaxColumns" not in master_js:
        errors.append("print-master-core must size signoff from filled columns")
    if '[data-cols="1"]' not in shell or '[data-cols="1"]' not in master_css:
        errors.append("preview/print CSS missing single-column signoff")
    if "aj-committee-decree-pack > .pm-document + .pm-document" not in shell:
        errors.append("print CSS missing page break between committee decrees")
    if "page-break-inside: avoid" not in shell or ".aj-committee-print-table tr" not in shell:
        errors.append("print CSS must keep table rows intact")

    decree = bank.get("decree") or {}
    if "الدليل التنظيمي" not in str(decree.get("basis") or ""):
        errors.append("bank basis must cite the organizational guide")
    if str((bank.get("meta") or {}).get("academic_year") or "") != "1448":
        errors.append("bank year must stay 1448")

    for path in LOCKED:
        if path.name == "school_1059.db":
            continue
        if not path.exists():
            errors.append("missing locked file " + path.name)

    if errors:
        print("FAIL")
        for item in errors:
            print("-", item)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
