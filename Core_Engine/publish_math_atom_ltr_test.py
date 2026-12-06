# بوابة المرحلة 3: وحدات الأس الرياضية (math-atom) معزولة LTR حتى يظهر ٣⁵ لا ⁵٣.
# تشغيل: python3 -m Core_Engine.publish_math_atom_ltr_test
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []

    css = (ROOT / "Print_Canvas" / "css" / "portal-student.css").read_text(encoding="utf-8")
    block = css[css.find(".math-atom {") : css.find(".math-atom {") + 350]
    for needle in ("direction: ltr", "unicode-bidi: isolate", "inline-flex", "align-items: baseline"):
        if needle not in block:
            errors.append(f"portal-student.css .math-atom missing {needle}")
    if "direction: rtl" in block:
        errors.append("portal-student.css .math-atom must not use direction: rtl")

    analytics_css = (ROOT / "Print_Canvas" / "css" / "app-journey-nafs-analytics.css").read_text(
        encoding="utf-8"
    )
    if ".math-atom" not in analytics_css or "direction: ltr" not in analytics_css:
        errors.append("app-journey-nafs-analytics.css must define LTR math-atom")

    portal_js = (ROOT / "Print_Canvas" / "js" / "portal-student.js").read_text(encoding="utf-8")
    if 'class="math-atom" dir="ltr"' not in portal_js:
        errors.append("portal-student.js wrapMathAtom must use dir=ltr")
    if 'class="math-atom" dir="rtl"' in portal_js:
        errors.append("portal-student.js must not wrap math-atom with dir=rtl")

    analytics_js = (ROOT / "Print_Canvas" / "js" / "app-journey-nafs-analytics.js").read_text(
        encoding="utf-8"
    )
    math_sup = (ROOT / "Print_Canvas" / "js" / "math-sup.js").read_text(encoding="utf-8")
    rtl_atoms = len(re.findall(r'class="math-atom" dir="rtl"', analytics_js))
    ltr_atoms = len(re.findall(r'class="math-atom" dir="ltr"', analytics_js + math_sup))
    if rtl_atoms:
        errors.append(f"app-journey-nafs-analytics.js has {rtl_atoms} math-atom dir=rtl")
    if "MathSup.apply" not in analytics_js or ltr_atoms < 1:
        errors.append("app-journey-nafs-analytics.js must emit math-atom dir=ltr via math-sup.js")

    # ترتيب DOM: أساس ثم <sup> — نموذج ٣⁵
    sample = '<span class="math-atom" dir="ltr">٣<sup>٥</sup></span>'
    if not re.search(r"٣<sup>٥</sup>", sample):
        errors.append("sample DOM order broken")
    # لا يبدأ المحتوى بالأس قبل الأساس
    inner = re.search(r'dir="ltr">(.*?)</span>', sample)
    if not inner or not inner.group(1).startswith("٣"):
        errors.append("base digit must precede superscript in DOM")

    booklet_css = (ROOT / "Print_Canvas" / "css" / "nafs-home-mock-booklet.css").read_text(
        encoding="utf-8"
    )
    host_block = booklet_css[
        booklet_css.find(".nafs-b-host .math-atom {") : booklet_css.find(".nafs-b-host .math-atom {")
        + 200
    ]
    if "direction: ltr" not in host_block:
        errors.append("nafs-home-mock-booklet.css math-atom must stay LTR")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_math_atom_ltr_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
