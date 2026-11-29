# بنوك الواجهة العامة بلا أسماء شخصية وروابط Google Script
# تشغيل: python3 -m Core_Engine.publish_banks_pii_redact_test
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANKS = ROOT / "Print_Canvas" / "banks"

BANNED = (
    "نايف بن سمير",
    "هيازع",
    "محمد بن فايز",
    "خالد بن علي",
    "script.google.com",
    "sig_{national_id}",
)
NID_RE = re.compile(r"sig_1\d{9}\.png")


def main() -> int:
    errors: list[str] = []
    if not BANKS.is_dir():
        errors.append("banks directory missing")
    else:
        for path in sorted(BANKS.glob("*.json")):
            text = path.read_text(encoding="utf-8")
            for banned in BANNED:
                if banned in text:
                    errors.append(f"{path.name} still contains {banned}")
            if NID_RE.search(text):
                errors.append(f"{path.name} still embeds national-id signature path")

    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    if "trial_password_from_env" not in app_src[app_src.index("def trial_launch_api") : app_src.index("def trial_launch_api") + 700]:
        errors.append("trial_launch_api must require TRIAL_PASSWORD for enabled state")
    if "published_or_remote_runtime" not in app_src[app_src.index("def trial_launch_api") : app_src.index("def trial_launch_api") + 700]:
        errors.append("trial_launch_api must check published runtime")

    identity = ROOT / "Print_Canvas" / "components" / "_shared" / "identity.json"
    if identity.is_file():
        text = identity.read_text(encoding="utf-8")
        for banned in ("نايف بن سمير", "هيازع"):
            if banned in text:
                errors.append(f"identity.json still contains {banned}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_banks_pii_redact_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
