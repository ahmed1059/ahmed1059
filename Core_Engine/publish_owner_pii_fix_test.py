# إزالة هوية المالك والمدير من الحزمة العامة + تشديد النسخ وكلمة المرور
# تشغيل: python3 -m Core_Engine.publish_owner_pii_fix_test
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BANNED_NIDS = ("1008379958", "1036307674", "1046940365")
BANNED_NAMES = (
    "أحمد علي هيازع",
    "احمد علي هيازع",
    "نايف بن سمير حجيف",
    "عبدالمجيد محمد رميزان",
)


def main() -> int:
    errors: list[str] = []
    targets = [
        ROOT / "Core_Engine" / "portal_owner_api.py",
        ROOT / "Core_Engine" / "database.py",
        ROOT / "Core_Engine" / "job_performance_api.py",
        ROOT / "Core_Engine" / "portal_identity_api.py",
        ROOT / "Core_Engine" / "app.py",
        ROOT / "Core_Engine" / "access.py",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for nid in BANNED_NIDS:
            if f'"{nid}"' in text or f"'{nid}'" in text:
                errors.append(f"{path.name} embeds national id {nid}")
        for name in BANNED_NAMES:
            if name in text:
                errors.append(f"{path.name} embeds personal name: {name}")

    owner_src = (ROOT / "Core_Engine" / "portal_owner_api.py").read_text(encoding="utf-8")
    if "def _owner_identity" not in owner_src:
        errors.append("portal_owner_api must load owner from env/overlay")
    if "env_owner_credentials" not in owner_src and "OWNER_NATIONAL_ID" not in owner_src:
        errors.append("portal_owner_api must resolve owner via env_owner_credentials/app secrets")
    if "owner_nid TEXT NOT NULL DEFAULT ''" not in owner_src:
        errors.append("schema default owner_nid must be empty")
    secrets_src = (ROOT / "Core_Engine" / "app_secrets.py").read_text(encoding="utf-8")
    if "OWNER_NATIONAL_ID" not in secrets_src or "PORTAL_OWNER_NID" not in secrets_src:
        errors.append("app_secrets must list OWNER_NATIONAL_ID and PORTAL_OWNER_NID")

    db_src = (ROOT / "Core_Engine" / "database.py").read_text(encoding="utf-8")
    if 'OFFICIAL_PRINCIPAL_NAME = ""' not in db_src and "OFFICIAL_PRINCIPAL_NAME = ''" not in db_src:
        errors.append("database OFFICIAL_PRINCIPAL_NAME must be empty")

    access_src = (ROOT / "Core_Engine" / "access.py").read_text(encoding="utf-8")
    if "len(secret) < 8" not in access_src:
        errors.append("password minimum must be 8")
    if "owner_identity.json" in access_src:
        errors.append("access.py must not load a shipped owner_identity.json")

    identity_path = ROOT / "config" / "owner_identity.json"
    if identity_path.is_file():
        errors.append("config/owner_identity.json must not ship (owner PII is env-only)")

    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    backups = app_src[app_src.index("def backups_api") : app_src.index("def backups_api") + 350]
    if "_require_principal" not in backups:
        errors.append("backups_api must require principal")
    if '"/api/registers-lookup"' in app_src.split("_PASSWORD_OPEN")[1].split("}")[0]:
        errors.append("registers-lookup must not stay in _PASSWORD_OPEN")
    if '"/api/regions"' in app_src.split("_PASSWORD_OPEN")[1].split("}")[0]:
        errors.append("regions must not stay in _PASSWORD_OPEN")

    for name in ("registers_lookup", "regions", "roles"):
        chunk = app_src[app_src.index(f"def {name}") : app_src.index(f"def {name}") + 280]
        if "_auth_user" not in chunk:
            errors.append(f"{name} must require session")

    # سلوك: بلا هوية مالك في بيئة النشر
    os.environ["PORTAL_REQUIRE_SECRET"] = "1"
    os.environ.pop("PORTAL_OWNER_NID", None)
    os.environ.pop("PORTAL_OWNER_NAME", None)
    os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
    try:
        from importlib import reload
        import Core_Engine.portal_owner_api as owner_mod

        reload(owner_mod)
        nid, name = owner_mod._owner_identity()
        if nid or name:
            errors.append("published owner identity must be empty without secrets")
        if owner_mod.OWNER_NID or owner_mod.OWNER_NAME:
            errors.append("module OWNER_* must be empty in published mode")
    finally:
        os.environ.pop("PORTAL_REQUIRE_SECRET", None)

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_owner_pii_fix_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
