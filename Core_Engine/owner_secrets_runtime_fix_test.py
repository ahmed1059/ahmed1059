# تشخيص أسرار المالك على النشر: رفض رمز ١٠٥٩ + تمييز مضيف apps.grok.bot بلا كشف أرقام هوية.
# تشغيل: python3 -m Core_Engine.owner_secrets_runtime_fix_test
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    errors: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="owner-secrets-runtime-"))
    db_path = tmp / "school_1059.db"
    os.environ["DATABASE_PATH"] = str(db_path)
    for key in (
        "CURSOR_APP_URL",
        "PORTAL_REQUIRE_SECRET",
        "PORTAL_ALLOW_LOCAL_SECRET",
        "PORTAL_OWNER_NID",
        "INITIAL_ADMIN_PASSWORD",
        "TRIAL_PASSWORD",
        "PORTAL_HMAC_SECRET",
    ):
        os.environ.pop(key, None)

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from Core_Engine.access import (
        owner_env_ready,
        owner_health_flags,
        owner_nid_looks_like_school_code,
        owner_nid_valid,
    )
    from Core_Engine.runtime_env import (
        clear_request_host_hint,
        note_request_host,
        published_or_remote_runtime,
    )

    from Core_Engine.access import env_owner_credentials, owner_nid_source

    # لا يُشحن ملف هوية مالك في الحزمة (منع تعرّض PII عند النشر العام)
    shipped = ROOT / "config" / "owner_identity.json"
    if shipped.is_file():
        errors.append("config/owner_identity.json must not ship in the package")

    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["INITIAL_ADMIN_PASSWORD"] = "StrongPass99"
    if owner_nid_valid("1059"):
        errors.append("1059 must not be a valid owner NID")
    if not owner_nid_looks_like_school_code("1059"):
        errors.append("1059 must flag as school code")
    # بلا ملف هوية: فساد السر يمنع الجاهزية حتى تُضبط PORTAL_OWNER_NID الصحيحة في Apps Secrets
    if owner_env_ready():
        errors.append("owner_env_ready must be false when env NID is school code and no shipped PII")
    recovered_nid, _pwd, _name = env_owner_credentials()
    if recovered_nid:
        errors.append("env_owner_credentials must not invent NID when env is school code")
    if owner_nid_source() != "none":
        errors.append("owner_nid_source must be none when env NID is rejected")
    flags = owner_health_flags()
    if flags.get("owner_nid_tail") is not None:
        errors.append("health flags must not expose owner_nid_tail")
    if not flags.get("owner_nid_looks_like_school_code"):
        errors.append("health must flag school-code NID in env")
    if flags.get("owner_nid_source") != "none":
        errors.append("health must report none nid source without shipped identity")
    if "059" in json.dumps(flags, ensure_ascii=False):
        errors.append("health payload must not echo NID digits/tail")

    os.environ["PORTAL_OWNER_NID"] = "1008379958"
    if not owner_nid_valid("1008379958"):
        errors.append("full owner NID must be valid")
    if not owner_env_ready():
        errors.append("owner_env_ready must be true with full NID + strong password")
    if owner_nid_source() != "PORTAL_OWNER_NID":
        errors.append("owner_nid_source must name PORTAL_OWNER_NID when that key is valid")

    # الاسم الجديد يتجاوز القيمة العالقة 1059
    os.environ["PORTAL_OWNER_NID"] = "1059"
    os.environ["OWNER_NATIONAL_ID"] = "1008379958"
    os.environ["OWNER_ADMIN_PASSWORD"] = "FreshAdminPass99"
    if not owner_env_ready():
        errors.append("OWNER_NATIONAL_ID must override stale PORTAL_OWNER_NID=1059")
    if owner_nid_source() != "OWNER_NATIONAL_ID":
        errors.append("owner_nid_source must prefer OWNER_NATIONAL_ID")
    flags = owner_health_flags()
    if not flags.get("secret_keys_present", {}).get("OWNER_NATIONAL_ID"):
        errors.append("secret_keys_present must flag OWNER_NATIONAL_ID")
    os.environ.pop("OWNER_NATIONAL_ID", None)
    os.environ.pop("OWNER_ADMIN_PASSWORD", None)

    clear_request_host_hint()
    if published_or_remote_runtime():
        errors.append("local runtime must not be published without markers")
    note_request_host("saad-school-trial.apps.grok.bot")
    if not published_or_remote_runtime():
        errors.append("apps.grok.bot host must count as published runtime")
    clear_request_host_hint()

    # محاكاة مسار asgi /health مع رأس Host
    os.environ["TRIAL_PASSWORD"] = "TrialSecret99"
    os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-hmac-secret-32chars"
    import asgi as host_asgi

    payload = json.loads(
        host_asgi._health_payload(
            host_asgi.app,
            request_host="saad-school-trial.apps.grok.bot",
        ).decode("utf-8")
    )
    if payload.get("owner_nid_tail"):
        errors.append("asgi health must not include owner_nid_tail")
    if payload.get("published_runtime") is not True:
        # core may not be loaded in this isolated call — force load
        host_asgi.app.block_full_load = False
        host_asgi.app._try_load()
        payload = json.loads(
            host_asgi._health_payload(
                host_asgi.app,
                request_host="saad-school-trial.apps.grok.bot",
            ).decode("utf-8")
        )
    if host_asgi.app._app is not None and payload.get("published_runtime") is not True:
        errors.append("asgi health with apps.grok.bot host must set published_runtime")
    if "owner_nid_tail" in payload:
        errors.append("asgi health keys must omit owner_nid_tail")

    for key in (
        "DATABASE_PATH",
        "PORTAL_OWNER_NID",
        "INITIAL_ADMIN_PASSWORD",
        "TRIAL_PASSWORD",
        "PORTAL_HMAC_SECRET",
    ):
        os.environ.pop(key, None)
    clear_request_host_hint()

    if errors:
        print("FAIL owner_secrets_runtime_fix_test")
        for item in errors:
            print(" -", item)
        return 1
    print("OK owner_secrets_runtime_fix_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
