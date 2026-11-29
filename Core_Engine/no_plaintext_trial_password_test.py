# يمنع شحن كلمة مرور تجربة ظاهرة في الوثائق والأصول المنشورة
# تشغيل: python3 -m Core_Engine.no_plaintext_trial_password_test
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SCAN_GLOBS = (
    "**/*.md",
    "**/*.txt",
    "**/*.html",
    "**/*.json",
    "**/*.example.json",
    "**/*.ps1",
    "**/*.sh",
)
SKIP_PARTS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "backups",
}

# أنماط تدل على كلمة مرور تجربة مكشوفة — لا تخلطها مع العام الدراسي 1448هـ
FORBIDDEN = (
    re.compile(r"كلمة المرور الموحدة"),
    re.compile(r"كلمة المرور\s*`?1448`?"),
    re.compile(r"###\s*`1448`"),
    re.compile(r"الموحدة\s*`1448`"),
    re.compile(r"TRIAL_PASSWORD\s*=\s*['\"]?1448['\"]?", re.I),
    re.compile(r"password\s*[:=]\s*['\"]1448['\"]", re.I),
    re.compile(r"الموحدة للتجربة"),
)


def _iter_files():
    for pattern in SCAN_GLOBS:
        for path in ROOT.glob(pattern):
            if not path.is_file():
                continue
            if any(part in SKIP_PARTS for part in path.parts):
                continue
            yield path


def main() -> int:
    errors: list[str] = []
    handout = ROOT / "School_Data" / "trial_launch_handout.md"
    if not handout.is_file():
        errors.append("trial_launch_handout.md missing")
    else:
        text = handout.read_text(encoding="utf-8")
        if "1448" in text and ("كلمة" in text or "مرور" in text):
            # أي 1448 بجانب سياق كلمة المرور مرفوض؛ العام الدراسي وحده غير متوقع هنا
            if re.search(r"مرور[\s\S]{0,40}1448|1448[\s\S]{0,40}مرور", text):
                errors.append("handout still embeds password-like 1448")
        if "فردية" not in text and "إدارة المدرسة" not in text:
            errors.append("handout must direct users to admin for individual credentials")

    trial_cfg = ROOT / "config" / "trial_launch.json"
    if trial_cfg.is_file():
        raw = trial_cfg.read_text(encoding="utf-8")
        if re.search(r'"password"\s*:', raw) or "1448" in raw:
            errors.append("trial_launch.json must not store password or 1448")

    for path in _iter_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for pattern in FORBIDDEN:
            if pattern.search(text):
                rel = path.relative_to(ROOT).as_posix()
                errors.append(f"plaintext trial credential pattern in {rel}: {pattern.pattern}")
                break

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK no_plaintext_trial_password_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
