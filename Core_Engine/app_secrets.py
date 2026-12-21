"""قراءة أسرار التطبيق المنشور من البيئة وملفات الحقن — بلا طباعة قيم."""

from __future__ import annotations

import os
from pathlib import Path

# أسماء أساسية + بدائل جديدة (تتجاوز قيماً قديمة عالقة مثل PORTAL_OWNER_NID=1059).
OWNER_NID_KEYS = ("OWNER_NATIONAL_ID", "PORTAL_OWNER_NID")
OWNER_PASSWORD_KEYS = ("OWNER_ADMIN_PASSWORD", "INITIAL_ADMIN_PASSWORD")
OWNER_NAME_KEYS = ("OWNER_DISPLAY_NAME", "PORTAL_OWNER_NAME")
# بريد مدرستي المربوط لحساب المدير — اختياري، لا يُخترع إن غاب.
OWNER_EMAIL_KEYS = ("OWNER_OFFICIAL_EMAIL", "PORTAL_OWNER_EMAIL")
TRIAL_PASSWORD_KEYS = ("SAAD_TRIAL_PASSWORD", "TRIAL_PASSWORD")
# أسماء HMAC: الأساسي + بدائل إن علق/لم يُحقن PORTAL_HMAC_SECRET في بيئة المضيف.
HMAC_SECRET_KEYS = (
    "PORTAL_HMAC_SECRET",
    "SESSION_HMAC_SECRET",
    "SAAD_HMAC_SECRET",
    "APP_HMAC_SECRET",
    "HMAC_SECRET",
)
# بوابة الأسرة على المضيف العام عند تفعيل PORTAL_LOGIN_ENABLED
FAMILY_PIN_KEYS = ("PORTAL_FAMILY_PIN",)

_SECRET_FILE_DIRS = (
    Path("/run/secrets"),
    Path("/var/run/secrets"),
    Path("/secrets"),
)


def _read_secret_file(name: str) -> str:
    """يقرأ سراً من ملف إن وُجد (Docker/K8s *_FILE أو /run/secrets/<name>)."""
    file_hint = str(os.environ.get(f"{name}_FILE") or "").strip()
    candidates: list[Path] = []
    if file_hint:
        candidates.append(Path(file_hint))
    for base in _SECRET_FILE_DIRS:
        candidates.append(base / name)
    for path in candidates:
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return ""


def read_secret(*names: str) -> str:
    """أول قيمة غير فارغة من الأسماء المعطاة (بيئة ثم ملف). لا يُسجَّل المحتوى."""
    for name in names:
        if not name:
            continue
        env_val = str(os.environ.get(name) or "").strip()
        if env_val:
            return env_val
        file_val = _read_secret_file(name)
        if file_val:
            return file_val
    return ""


def secret_key_present(name: str) -> bool:
    """هل الاسم موجود بقيمة غير فارغة في البيئة أو كملف؟ بلا كشف المحتوى."""
    if str(os.environ.get(name) or "").strip():
        return True
    return bool(_read_secret_file(name))


def secret_keys_present(names: tuple[str, ...] | list[str]) -> dict[str, bool]:
    return {name: secret_key_present(name) for name in names}
