# قالب إطلاق مقيّد للمملكة — قراءة وتحقق فقط. بلا نشر وبلا تفعيل.
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_JSON = ROOT / "config" / "restricted_saudi_launch.example.json"
TEMPLATE_ENV = ROOT / "config" / "restricted_saudi_launch.example.env"
FORBIDDEN_DB_NAME = "school_1059.db"
FORBIDDEN_PORT = "8060"
DIAG_ON = {"1", "true", "yes", "on"}


def load_template() -> dict[str, Any]:
    return json.loads(TEMPLATE_JSON.read_text(encoding="utf-8"))


def evidence_store_empty() -> bool:
    return not (os.environ.get("PORTAL_EVIDENCE_STORE") or "").strip()


def visitor_diag_disabled() -> bool:
    flag = (os.environ.get("ASGI_LOAD_DIAG") or "").strip().lower()
    return flag not in DIAG_ON


def isolated_paths_ok() -> bool:
    db_values = [
        (os.environ.get("DATABASE_PATH") or "").strip(),
        (os.environ.get("PORTAL_REGISTRATION_DB") or "").strip(),
        (os.environ.get("PORTAL_EVIDENCE_DB") or "").strip(),
    ]
    if any(FORBIDDEN_DB_NAME in value.replace("\\", "/") for value in db_values if value):
        return False
    port = (os.environ.get("PORT") or "").strip()
    return port != FORBIDDEN_PORT


def readiness() -> dict[str, Any]:
    template = load_template()
    return {
        "https_required": bool(template.get("https_required")),
        "isolated_env": bool(template.get("isolated_env")) and isolated_paths_ok(),
        "asgi_load_diag_for_visitors": not visitor_diag_disabled(),
        "portal_evidence_store_empty": evidence_store_empty()
        and str(template.get("portal_evidence_store") or "") == "",
        "privacy_notice_visible": bool(template.get("privacy_notice_visible")),
        "enabled": bool(template.get("enabled")),
        "deploy": bool(template.get("deploy")),
        "template_path": str(TEMPLATE_JSON),
        "env_template_path": str(TEMPLATE_ENV),
    }


def assert_restricted_template() -> list[str]:
    errors: list[str] = []
    if not TEMPLATE_JSON.is_file():
        return ["launch json template missing"]
    if not TEMPLATE_ENV.is_file():
        errors.append("launch env template missing")
    template = load_template()
    if template.get("enabled"):
        errors.append("template is enabled")
    if template.get("deploy"):
        errors.append("template deploys")
    if template.get("https_required") is not True:
        errors.append("https is not required")
    if template.get("isolated_env") is not True:
        errors.append("isolated env missing")
    if template.get("asgi_load_diag"):
        errors.append("visitor diag enabled in template")
    if str(template.get("portal_evidence_store") or "").strip():
        errors.append("evidence store is not empty in template")
    if template.get("privacy_notice_visible") is not True:
        errors.append("privacy notice not required")
    env_text = TEMPLATE_ENV.read_text(encoding="utf-8") if TEMPLATE_ENV.is_file() else ""
    if "HTTPS_REQUIRED=1" not in env_text:
        errors.append("env template missing HTTPS")
    if "ASGI_LOAD_DIAG=" not in env_text:
        errors.append("env template missing diag flag")
    if "PORTAL_EVIDENCE_STORE=" not in env_text:
        errors.append("env template missing evidence store")
    if "ASGI_LOAD_DIAG=1" in env_text:
        errors.append("env template turns diag on")
    if "PORTAL_EVIDENCE_STORE=" in env_text:
        for line in env_text.splitlines():
            if line.startswith("PORTAL_EVIDENCE_STORE=") and line.strip() != "PORTAL_EVIDENCE_STORE=":
                errors.append("env template sets an evidence store")
    if not evidence_store_empty():
        errors.append("process evidence store is not empty")
    if not visitor_diag_disabled():
        errors.append("process visitor diag is on")
    return errors
