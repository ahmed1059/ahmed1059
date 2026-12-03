"""دخول المدير، جلساته، ونسخ قاعدة المدرسة."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_MINUTES = 15
STAFF_PICK_TTL_MINUTES = 20
SESSION_TOKEN_HOURS = 12
_SESSION_TOKEN_PREFIX = "s1."

BACKUP_NAME = re.compile(r"^school_1059_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}(?:-\d{2})?\.db$")
# توحيد الأرقام الشرقية إلى ASCII: العربية ٠–٩ والممتدة ۰–۹ (لا تعتمد على str.isdigit وحدها).
_EASTERN_TO_ASCII = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩" + "۰۱۲۳۴۵۶۷۸۹",
    "0123456789" + "0123456789",
)
_ASCII_DIGITS = frozenset("0123456789")
_QUOTE_CHARS = frozenset({"'", '"', "`", "\u2018", "\u2019", "\u201c", "\u201d", "\u00ab", "\u00bb"})


def normalize_national_id(value: str) -> str:
    """يستخرج أرقام الهوية ASCII فقط بعد تحويل الأرقام الشرقية (عربي/ممتد)."""
    text = str(value or "").translate(_EASTERN_TO_ASCII)
    return "".join(ch for ch in text if ch in _ASCII_DIGITS)


def trial_password_from_env():
    """كلمة التجربة من أسرار التطبيق (SAAD_TRIAL_PASSWORD أو TRIAL_PASSWORD) — بلا قيمة في الحزمة."""
    from .app_secrets import TRIAL_PASSWORD_KEYS, read_secret

    return read_secret(*TRIAL_PASSWORD_KEYS)


def trial_password_for_runtime():
    """كلمة تجربة صالحة للاستخدام: على المضيف العام تُرفض إن نقصت أو ضعفت (<٨)."""
    secret = trial_password_from_env()
    if not secret:
        return ""
    from .runtime_env import published_or_remote_runtime

    if published_or_remote_runtime() and len(secret) < 8:
        return ""
    return secret


def is_trial_bootstrap_password(password: str) -> bool:
    """هل الكلمة تطابق TRIAL_PASSWORD الصالح على هذا المضيف؟"""
    secret = str(password or "")
    trial = trial_password_for_runtime()
    if not trial:
        return False
    return _secrets_equal(secret, trial)


def initial_admin_password():
    """كلمة المدير الأول من أسرار التطبيق، أو عشوائية تُحفظ محلياً مرة واحدة خارج الحزمة."""
    from .app_secrets import OWNER_PASSWORD_KEYS, read_secret

    configured = read_secret(*OWNER_PASSWORD_KEYS)
    if configured:
        return configured
    marker = _db_path().parent / ".initial_admin_password"
    if marker.is_file():
        saved = marker.read_text(encoding="utf-8").strip()
        if saved:
            return saved
    generated = secrets.token_urlsafe(16)
    try:
        marker.write_text(generated + "\n", encoding="utf-8")
        try:
            marker.chmod(0o600)
        except OSError:
            pass
    except OSError:
        pass
    return generated


def _connect():
    from .database import connect

    return connect()


def _db_path():
    from .database import DB_PATH

    return DB_PATH


def trial_config_path():
    return Path(__file__).resolve().parent.parent / "config" / "trial_launch.json"


def load_trial_config():
    path = trial_config_path()
    if not path.is_file():
        return {"enabled": False}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"enabled": False}
    if not isinstance(data, dict):
        return {"enabled": False}
    cleaned = dict(data)
    cleaned.pop("password", None)
    return cleaned


def seed_trial_accounts(connection=None, password=None, overwrite=False):
    """ينشئ حساب دخول لكل منسوب في noor_staff لمرحلة التجربة المدرسية."""
    own = connection is None
    if own:
        connection = _connect()
    created = 0
    updated = 0
    skipped = 0
    try:
        secret = str(password or trial_password_for_runtime() or "").strip()
        if not secret:
            raise ValueError(
                "عيّن TRIAL_PASSWORD في الأسرار (٨ أحرف على الأقل على المضيف العام) قبل بذر التجربة"
            )
        if len(secret) < 8:
            from .runtime_env import published_or_remote_runtime

            if published_or_remote_runtime():
                raise ValueError("على المضيف العام يجب أن تكون TRIAL_PASSWORD ٨ أحرف على الأقل")
        stored = hash_password(secret)
        owner_nid, _owner_password, _owner_name = env_owner_credentials()
        rows = connection.execute(
            """
            SELECT national_id, name, role, specialty
            FROM noor_staff
            WHERE national_id IS NOT NULL AND trim(national_id) != ''
            ORDER BY national_id
            """
        ).fetchall()
        for national_id, name, role, specialty in rows:
            identity = normalize_national_id(national_id)
            if not identity:
                skipped += 1
                continue
            # لا تُستبدل كلمة مالك المنظومة من أسرار النشر
            if owner_nid and identity == owner_nid:
                skipped += 1
                continue
            current = connection.execute(
                "SELECT id, password_hash FROM users WHERE national_id = ?",
                (identity,),
            ).fetchone()
            if current:
                has_secret = bool(str(current[1] or "").strip())
                if has_secret and not overwrite:
                    skipped += 1
                    continue
                connection.execute(
                    """
                    UPDATE users
                    SET password_hash = ?, name = ?, role = ?, specialty = ?,
                        failed_attempts = 0, locked_until = ''
                    WHERE national_id = ?
                    """,
                    (stored, name or "", role or "", specialty or "", identity),
                )
                updated += 1
            else:
                connection.execute(
                    """
                    INSERT INTO users (
                        national_id, name, role, specialty, password_hash, failed_attempts, is_active
                    ) VALUES (?, ?, ?, ?, ?, 0, 1)
                    """,
                    (identity, name or "", role or "", specialty or "", stored),
                )
                created += 1
        if own:
            connection.commit()
        return {
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "total": len(rows),
            "password_set": True,
            "from_env": True,
        }
    finally:
        if own:
            connection.close()


def backup_dir():
    folder = _db_path().parent.parent / "backups"
    folder.mkdir(exist_ok=True)
    return folder


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        str(password or "").encode("utf-8"),
        bytes.fromhex(salt),
        200_000,
    ).hex()
    return f"{salt}${digest}"


def verify_password(password, stored):
    text = str(stored or "")
    if "$" not in text:
        return False
    salt, digest = text.split("$", 1)
    try:
        check = hash_password(password, salt).split("$", 1)[1]
    except ValueError:
        return False
    return secrets.compare_digest(check, digest)


# رموز منظومة/مدرسة شائعة تُخلط خطأً مع رقم الهوية الوطني في أسرار التطبيق.
_REJECTED_OWNER_NIDS = frozenset({"1059", "40341", "040341", "059", "S40341"})


def owner_nid_valid(identity: str) -> bool:
    """هوية مالك صالحة: ≥١٠ أرقام ASCII وليست رمز منظومة (مثل ١٠٥٩ أو صفر-padded)."""
    nid = normalize_national_id(identity)
    if len(nid) < 10:
        return False
    if nid in _REJECTED_OWNER_NIDS:
        return False
    # ارفض حشواً مثل 0000001059 الذي يمرّ بطول ≥١٠ دون أن يكون هوية حقيقية
    stripped = nid.lstrip("0") or "0"
    if stripped in _REJECTED_OWNER_NIDS:
        return False
    return True


def _secret_nid(value: str) -> str:
    """هوية من سر محقون: تطبيع نص السر ثم استخراج أرقام ASCII فقط."""
    return normalize_national_id(_normalize_secret_text(value))


def _raw_env_owner_nid() -> str:
    """أفضل هوية مالك من الأسماء المدعومة (OWNER_NATIONAL_ID ثم PORTAL_OWNER_NID) بعد التطبيع."""
    from .app_secrets import OWNER_NID_KEYS, read_secret

    # فضّل أول قيمة صالحة؛ إن لم توجد أعد أول رقم خام (للتشخيص: رمز مدرسة).
    raw_candidates: list[str] = []
    for key in OWNER_NID_KEYS:
        raw = _secret_nid(read_secret(key))
        if not raw:
            continue
        raw_candidates.append(raw)
        if owner_nid_valid(raw):
            return raw
    return raw_candidates[0] if raw_candidates else ""


def owner_nid_looks_like_school_code(identity: str = "") -> bool:
    """هل أي قيمة هوية خام من الأسرار تبدو رمز مدرسة/منظومة؟"""
    if identity:
        nid = normalize_national_id(identity)
        if not nid:
            return False
        if nid in _REJECTED_OWNER_NIDS:
            return True
        return len(nid) < 10 and nid.endswith("059")
    from .app_secrets import OWNER_NID_KEYS, read_secret

    for key in OWNER_NID_KEYS:
        nid = _secret_nid(read_secret(key))
        if not nid:
            continue
        if nid in _REJECTED_OWNER_NIDS:
            return True
        stripped = nid.lstrip("0") or "0"
        if stripped in _REJECTED_OWNER_NIDS:
            return True
        if len(nid) < 10 and nid.endswith("059"):
            return True
    return False


def _normalize_secret_text(value: str) -> str:
    """يزيل BOM/CR/اقتباساً محيطاً (طبقات + ذكي)/محارف خفية ويحوّل الأرقام الشرقية→ASCII."""
    import unicodedata

    text = str(value or "").lstrip("\ufeff")
    text = text.replace("\r\n", "\n").replace("\r", "")
    text = unicodedata.normalize("NFKC", text).strip()
    # محارف خفية لا تظهر عند اللصق
    for ch in ("\u200b", "\u200c", "\u200d", "\ufeff", "\u00a0"):
        text = text.replace(ch, "")
    text = text.strip()
    # اقتباس محيط بطبقات (ASCII أو ذكي) شائع عند لصق السر في Apps Secrets
    while len(text) >= 2 and text[0] in _QUOTE_CHARS and text[-1] in _QUOTE_CHARS:
        text = text[1:-1].strip()
    return text.translate(_EASTERN_TO_ASCII)


def env_owner_credentials() -> tuple[str, str, str]:
    """هوية وكلمة واسم المالك من أسرار التطبيق فقط — بلا ملف PII في الحزمة.

    الأسماء الجديدة (OWNER_NATIONAL_ID / OWNER_ADMIN_PASSWORD) تُفضَّل لكسر القيم العالقة
    مثل PORTAL_OWNER_NID=1059 على بعض منصّات الحقن.
    """
    from .app_secrets import OWNER_NAME_KEYS, OWNER_PASSWORD_KEYS, read_secret

    env_nid = _raw_env_owner_nid()
    password = _normalize_secret_text(read_secret(*OWNER_PASSWORD_KEYS))
    display = read_secret(*OWNER_NAME_KEYS) or "مدير النظام"
    identity = env_nid if owner_nid_valid(env_nid) else ""
    return identity, password, display


def owner_nid_source() -> str:
    """مصدر الهوية الفعّالة: اسم المفتاح المستخدم أو none."""
    from .app_secrets import OWNER_NID_KEYS, read_secret

    for key in OWNER_NID_KEYS:
        raw = _secret_nid(read_secret(key))
        if owner_nid_valid(raw):
            return key
    return "none"


def owner_password_lengths() -> dict[str, int]:
    """أطوال كلمات المالك لكل مفتاح موجود — بلا كشف القيمة."""
    from .app_secrets import OWNER_PASSWORD_KEYS, read_secret, secret_key_present

    out: dict[str, int] = {}
    for key in OWNER_PASSWORD_KEYS:
        if not secret_key_present(key):
            continue
        out[key] = len(_normalize_secret_text(read_secret(key)))
    return out


def owner_password_aliases_agree() -> bool | None:
    """هل قيم كلمات المالك المتعدّدة متطابقة؟ None إن وُجدت واحدة فقط أو أقل."""
    from .app_secrets import OWNER_PASSWORD_KEYS, read_secret, secret_key_present

    values: list[str] = []
    for key in OWNER_PASSWORD_KEYS:
        if not secret_key_present(key):
            continue
        text = _normalize_secret_text(read_secret(key))
        if len(text) >= 8:
            values.append(text)
    if len(values) < 2:
        return None
    first = values[0]
    return all(_secrets_equal(first, item) for item in values[1:])


def owner_dedicated_password_ready() -> bool:
    """هل وُجد سر كلمة مالك مخصّص (≥٨) من OWNER_ADMIN_PASSWORD / INITIAL_ADMIN_PASSWORD؟"""
    from .app_secrets import OWNER_PASSWORD_KEYS, read_secret

    for key in OWNER_PASSWORD_KEYS:
        if len(_normalize_secret_text(read_secret(key))) >= 8:
            return True
    return False


def match_owner_env_login(national_id: str, password: str) -> dict | None:
    """يطابق الهوية وأي سر مالك (≥٨) — يتجاوز قيمة عالقة في المفتاح المفضّل إن طابق بديل.

    يشمل أيضاً مفاتيح تجربة المنسوبين كأسماء بديلة لنفس هوية المالك فقط (أخطاء ربط شائعة
    بعد إعادة النشر)، دون تفعيل must_change على مسار المالك.

    يعيد dict بمفاتيح: national_id, password, name, password_key — أو None.
    """
    from .app_secrets import (
        OWNER_NAME_KEYS,
        OWNER_NID_KEYS,
        OWNER_PASSWORD_KEYS,
        TRIAL_PASSWORD_KEYS,
        read_secret,
    )

    identity = normalize_national_id(national_id)
    if not identity:
        return None
    nid_ok = False
    for key in OWNER_NID_KEYS:
        raw = _secret_nid(read_secret(key))
        if owner_nid_valid(raw) and raw == identity:
            nid_ok = True
            break
    if not nid_ok:
        return None
    attempt = _normalize_secret_text(password)
    if not attempt:
        return None
    # محاولات خام إضافية إن غيّر التطبيع الشكل (نادر) — نفس المقارنة الآمنة
    attempt_variants = [attempt]
    raw_attempt = str(password or "").replace("\r\n", "\n").replace("\r", "").strip()
    if raw_attempt and raw_attempt not in attempt_variants:
        attempt_variants.append(raw_attempt)

    matched_password = ""
    matched_key = ""
    # مالك أولاً ثم أسماء التجربة كبدائل ربط بعد Republish
    for key in tuple(OWNER_PASSWORD_KEYS) + tuple(TRIAL_PASSWORD_KEYS):
        candidate = _normalize_secret_text(read_secret(key))
        if len(candidate) < 8:
            continue
        for variant in attempt_variants:
            if len(variant) != len(candidate):
                continue
            if _secrets_equal(variant, candidate):
                matched_password = candidate
                matched_key = key
                break
        if matched_key:
            break
    if not matched_password or not matched_key:
        return None
    display = read_secret(*OWNER_NAME_KEYS) or "مدير النظام"
    return {
        "national_id": identity,
        "password": matched_password,
        "name": display,
        "password_key": matched_key,
    }


def match_owner_bootstrap_login(national_id: str, password: str) -> dict | None:
    """إقلاع مؤقت: كلمة = الهوية فقط عند غياب سر مالك مخصّص ≥٨ وتطابق هوية الأسرار.

    مفاتيح التجربة لا تُفعّل هذا المسار ولا تُلغي شرط غياب كلمة المالك المخصّصة.
    على المضيف المنشور/العام: مُعطّل دائماً — رقم الهوية يظهر للمنسوبين عبر القوائم.
    """
    from .app_secrets import OWNER_NAME_KEYS, read_secret
    from .runtime_env import published_or_remote_runtime

    if published_or_remote_runtime():
        return None
    if owner_dedicated_password_ready():
        return None
    identity = normalize_national_id(national_id)
    if not owner_nid_valid(identity):
        return None
    env_nid = _raw_env_owner_nid()
    if not owner_nid_valid(env_nid) or env_nid != identity:
        return None
    attempt = _normalize_secret_text(password)
    if not attempt or not _secrets_equal(attempt, identity):
        return None
    display = read_secret(*OWNER_NAME_KEYS) or "مدير النظام"
    return {
        "national_id": identity,
        "password": identity,
        "name": display,
        "password_key": "bootstrap_nid",
        "bootstrap": True,
    }


def owner_env_ready() -> bool:
    """هل أسرار المالك كافية لإنشاء/مزامنة حساب الدخول؟"""
    identity, password, _display = env_owner_credentials()
    return owner_nid_valid(identity) and len(password) >= 8


def _session_hmac_status() -> dict:
    """تشخيص مادة توقيع الجلسة بلا كشف القيم: مصدر + جاهزية + سبب الفشل."""
    from .app_secrets import HMAC_SECRET_KEYS, read_secret, secret_key_present

    weak = {
        "",
        "change-me",
        "secret",
        "password",
        "portal",
        "local-dev-session-key",
        "hmac-secret",
        "test",
        "dev",
    }
    any_key_present = False
    source = "none"
    fail_reason = "missing"
    env_fail_reason = "missing"
    for key in HMAC_SECRET_KEYS:
        if secret_key_present(key):
            any_key_present = True
        raw = _normalize_secret_text(read_secret(key))
        if not raw:
            continue
        if raw in weak:
            fail_reason = "weak_default"
            env_fail_reason = "weak_default"
            continue
        if len(raw) < 8:
            fail_reason = "too_short"
            env_fail_reason = "too_short"
            continue
        source = key
        fail_reason = "ok"
        env_fail_reason = "ok"
        break
    if fail_reason != "ok":
        # اشتقاق آمن من أسرار المالك عند غياب HMAC المحقون (موافقة: safe derived secret)
        derived = _derived_owner_session_material()
        if derived:
            source = "derived_owner"
            fail_reason = "ok"
        elif not any_key_present and fail_reason == "missing":
            fail_reason = "missing"
            env_fail_reason = "missing"
    return {
        "session_hmac_configured": fail_reason == "ok",
        "session_hmac_source": source,
        "session_hmac_key_present": any_key_present,
        "session_hmac_fail_reason": fail_reason,
        "session_hmac_env_fail_reason": env_fail_reason,
    }


def owner_health_flags() -> dict:
    """إشارات جاهزية أسرار المالك لـ /health — بلا أرقام هوية ولا أطوال/ذيول تكشف الأسرار.

    على المضيف المنشور: حدّ أدنى عام فقط (جاهزية + HMAC مكوّن) بلا مصادر/أسباب/بصمات.
    محلياً: تفاصيل تشغيلية إضافية بلا قيم الأسرار.
    """
    from .app_secrets import (
        HMAC_SECRET_KEYS,
        OWNER_NID_KEYS,
        OWNER_PASSWORD_KEYS,
        TRIAL_PASSWORD_KEYS,
        secret_key_present,
        secret_keys_present,
    )
    from .runtime_env import published_or_remote_runtime

    identity, password, _display = env_owner_credentials()
    nid_ok = owner_nid_valid(identity)
    password_ok = len(password) >= 8
    published = published_or_remote_runtime()
    hmac_status = _session_hmac_status()
    if published:
        return {
            "owner_env_ready": bool(nid_ok and password_ok),
            "session_hmac_configured": bool(hmac_status["session_hmac_configured"]),
            "published_runtime": True,
            "owner_login_build": "owner-session-kick-fix-v1",
        }
    present = secret_keys_present(
        list(OWNER_NID_KEYS) + list(OWNER_PASSWORD_KEYS) + list(TRIAL_PASSWORD_KEYS) + list(HMAC_SECRET_KEYS)
    )
    return {
        "owner_env_ready": bool(nid_ok and password_ok),
        "owner_nid_configured": nid_ok,
        "owner_password_configured": password_ok,
        "owner_nid_looks_like_school_code": owner_nid_looks_like_school_code(),
        "owner_nid_source": owner_nid_source(),
        "owner_password_aliases_agree": owner_password_aliases_agree(),
        "owner_login_build": "owner-session-kick-fix-v1",
        "session_hmac_configured": hmac_status["session_hmac_configured"],
        "session_hmac_source": hmac_status["session_hmac_source"],
        "session_hmac_fail_reason": hmac_status["session_hmac_fail_reason"],
        "session_hmac_env_fail_reason": hmac_status["session_hmac_env_fail_reason"],
        "trial_password_configured": bool(trial_password_for_runtime()),
        "published_runtime": False,
        "session_hmac_key_present": hmac_status["session_hmac_key_present"],
        "secret_keys_present": present,
        "hmac_secret_present": any(secret_key_present(k) for k in HMAC_SECRET_KEYS),
    }


def _ensure_env_owner_admin(connection, *, password_override: str = "") -> None:
    """يضمن حساب المالك من أسرار البيئة (OWNER_* / PORTAL_*).

    متى وُجد السرّان بقوة كافية (≥١٠ للهوية، ≥٨ للكلمة) يُنشأ الحساب أو تُزامَن
    كلمة المرور من السر — محلياً وعلى المضيف المنشور — حتى لا يبقى هاش قديم بعد
    تحديث أسرار التطبيق.
    """
    from .runtime_env import published_or_remote_runtime

    identity, password, display = env_owner_credentials()
    override = _normalize_secret_text(password_override)
    if override and len(override) >= 8:
        password = override
    if not owner_nid_valid(identity) or len(password) < 8:
        return
    try:
        existing = connection.execute(
            "SELECT password_hash FROM users WHERE national_id = ?",
            (identity,),
        ).fetchone()
    except sqlite3.OperationalError:
        return
    if existing is None:
        try:
            count_row = connection.execute("SELECT COUNT(*) FROM users").fetchone()
        except sqlite3.OperationalError:
            return
        has_others = bool(count_row and int(count_row[0] or 0) > 0)
        # محلياً بلا سر نشر: لا تُفرض هوية مالك فوق حسابات موجودة إلا على المضيف المنشور
        # أو عند فراغ جدول المستخدمين.
        if has_others and not published_or_remote_runtime():
            # استثناء: إن طُلِب المالك صراحة بالأسرار ولم يوجد صفه — أنشئه حتى محلياً
            # عند وجود INITIAL_ADMIN_PASSWORD قوية (وضع التطوير مع أسرار).
            pass
        connection.execute(
            """
            INSERT INTO users (
                national_id, name, role, specialty, password_hash, failed_attempts, is_active
            ) VALUES (?, ?, ?, ?, ?, 0, 1)
            """,
            (
                identity,
                display,
                "مدير النظام",
                "",
                hash_password(password),
            ),
        )
        return
    if verify_password(password, existing[0]):
        # حدّث الاسم/الدور إن تغيّر السر الاسمي فقط
        connection.execute(
            """
            UPDATE users
            SET name = ?, role = 'مدير النظام', specialty = '',
                failed_attempts = 0, locked_until = '', is_active = 1
            WHERE national_id = ?
            """,
            (display, identity),
        )
        return
    connection.execute(
        """
        UPDATE users
        SET password_hash = ?, name = ?, role = ?, specialty = '',
            failed_attempts = 0, locked_until = '', is_active = 1
        WHERE national_id = ?
        """,
        (hash_password(password), display, "مدير النظام", identity),
    )


def _secrets_equal(left: str, right: str) -> bool:
    """compare_digest آمن حتى عند اختلاف الطول."""
    a = str(left or "")
    b = str(right or "")
    if len(a) != len(b):
        return False
    try:
        return secrets.compare_digest(a, b)
    except (TypeError, ValueError):
        return False


# مفاتيح ضعيفة/معروفة تُرفض كمادة توقيع جلسات — بلا مفتاح ثابت في المصدر.
_WEAK_SESSION_HMAC_DEFAULTS = frozenset(
    {
        "",
        "change-me",
        "secret",
        "password",
        "portal",
        "local-dev-session-key",
        "hmac-secret",
        "test",
        "dev",
    }
)
_local_ephemeral_session_hmac: bytes | None = None
_SESSION_KEY_CONTEXT = b"saad-staff-session-v1"


def _derived_owner_session_material() -> str:
    """اشتقاق آمن من هوية+كلمة المالك عندما لا يُحقن PORTAL_HMAC_SECRET في بيئة المضيف.

    ليس مفتاحاً ثابتاً في المصدر — مادة ٦٤ hex من HMAC-SHA256. يفعّل جلسات s1.*
    متى كان owner_env_ready دون الاعتماد على حقن HMAC المنفصل.
    """
    identity, password, _display = env_owner_credentials()
    if not owner_nid_valid(identity) or len(password) < 8:
        return ""
    return hmac.new(
        b"saad-session-hmac-derive-v1",
        f"{identity}\n{password}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _session_hmac_material() -> str:
    """أفضل مادة توقيع: مفاتيح HMAC المحقونة ثم اشتقاق من أسرار المالك — بلا ثابت في الحزمة."""
    from .app_secrets import HMAC_SECRET_KEYS, read_secret

    for key in HMAC_SECRET_KEYS:
        raw = _normalize_secret_text(read_secret(key))
        if raw and raw not in _WEAK_SESSION_HMAC_DEFAULTS and len(raw) >= 8:
            return raw
    return _derived_owner_session_material()


def _derive_session_signing_key(material: str) -> bytes:
    """اشتقاق آمن من سر الإنتاج — لا يُستخدم السر الخام مباشرة في التوقيع."""
    return hmac.new(
        _SESSION_KEY_CONTEXT,
        str(material).encode("utf-8"),
        hashlib.sha256,
    ).digest()


def _session_signing_key() -> bytes | None:
    """مفتاح توقيع الجلسة: HMAC محقون أو مشتق من المالك؛ يرفض الافتراضات الثابتة.

    على المضيف المنشور: بلا مادة صالحة → None (تُرفض رموز s1.*؛ الدخول يصدر رمزاً عشوائياً).
    محلياً فقط: مفتاح عشوائي لعملية التشغيل إن غابت المادة.
    """
    from .runtime_env import published_or_remote_runtime

    global _local_ephemeral_session_hmac
    material = _session_hmac_material()
    if material and material not in _WEAK_SESSION_HMAC_DEFAULTS and len(material) >= 8:
        return _derive_session_signing_key(material)
    if published_or_remote_runtime():
        return None
    if _local_ephemeral_session_hmac is None:
        _local_ephemeral_session_hmac = secrets.token_bytes(32)
    return _local_ephemeral_session_hmac


def mint_session_token(national_id: str, *, limited: int = 0) -> str:
    """يُصدر رمز جلسة موقّعاً عند توفر مفتاح إنتاج؛ وإلا رمزاً عشوائياً يعتمد على auth_sessions."""
    signing_key = _session_signing_key()
    if signing_key is None:
        # نشر بلا مادة توقيع (لا HMAC محقون ولا اشتقاق مالك): جلسة قاعدة فقط.
        return secrets.token_urlsafe(32)
    nid = normalize_national_id(national_id)
    created = _utc_now().isoformat()
    nonce = secrets.token_urlsafe(12)
    raw = f"{nid}|{created}|{int(bool(limited))}|{nonce}"
    payload = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(signing_key, payload.encode("ascii"), hashlib.sha256).hexdigest()[:40]
    return f"{_SESSION_TOKEN_PREFIX}{payload}.{sig}"


def parse_signed_session_token(token: str) -> dict | None:
    """يفك رمزاً موقّعاً ويتحقق من التوقيع والعمر — يرفض s1 إن غاب مفتاح الإنتاج."""
    key = str(token or "").strip()
    if not key.startswith(_SESSION_TOKEN_PREFIX):
        return None
    signing_key = _session_signing_key()
    if signing_key is None:
        return None
    body = key[len(_SESSION_TOKEN_PREFIX) :]
    if "." not in body:
        return None
    payload, sig = body.rsplit(".", 1)
    expect = hmac.new(signing_key, payload.encode("ascii"), hashlib.sha256).hexdigest()[:40]
    if not _secrets_equal(sig, expect):
        return None
    try:
        pad = "=" * (-len(payload) % 4)
        raw = base64.urlsafe_b64decode(payload + pad).decode("utf-8")
        nid, created, limited_s, _nonce = raw.split("|", 3)
    except (ValueError, UnicodeDecodeError):
        return None
    created_dt = _parse_lock(created)
    if not created_dt:
        return None
    if created_dt + timedelta(hours=SESSION_TOKEN_HOURS) < _utc_now():
        return None
    identity = normalize_national_id(nid)
    if not identity:
        return None
    try:
        limited = int(limited_s or 0)
    except (TypeError, ValueError):
        limited = 0
    return {"national_id": identity, "limited": 1 if limited else 0, "created_at": created}


def prepare_access(connection):
    """جدول الجلسة، ومستخدم المدير مرة واحدة، وإصلاحات البيانات المتفق عليها."""
    # مهم على المضيف المنشور: init_db يعمل في الخلفية — أول /api/login قد يسبق إنشاء users.
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            national_id TEXT,
            name TEXT,
            role TEXT,
            specialty TEXT,
            password_hash TEXT,
            school_id INTEGER,
            failed_attempts INTEGER DEFAULT 0,
            locked_until TEXT,
            is_active INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            token TEXT PRIMARY KEY,
            national_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS login_staff_picks (
            pick_token TEXT PRIMARY KEY,
            national_id TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )
        """
    )
    user_cols = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
    if "failed_attempts" not in user_cols:
        connection.execute("ALTER TABLE users ADD COLUMN failed_attempts INTEGER DEFAULT 0")
    if "locked_until" not in user_cols:
        connection.execute("ALTER TABLE users ADD COLUMN locked_until TEXT")
    if "is_active" not in user_cols:
        connection.execute("ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")
    columns = {row[1] for row in connection.execute("PRAGMA table_info(auth_sessions)")}
    if "limited" not in columns:
        connection.execute(
            "ALTER TABLE auth_sessions ADD COLUMN limited INTEGER NOT NULL DEFAULT 0"
        )
    if "chosen_role" not in columns:
        connection.execute(
            "ALTER TABLE auth_sessions ADD COLUMN chosen_role TEXT NOT NULL DEFAULT ''"
        )
    # جداول المنسوبين/البرامج قد لا تكون جاهزة إن سبق /api/login مهام init_db في الخلفية.
    try:
        principal = connection.execute(
            """
            SELECT national_id, name, role, specialty
            FROM noor_staff
            WHERE role LIKE 'مدير%'
            ORDER BY national_id
            LIMIT 1
            """
        ).fetchone()
    except sqlite3.OperationalError:
        principal = None
    if principal and not connection.execute(
        "SELECT id FROM users WHERE national_id = ?",
        (principal[0],),
    ).fetchone():
        connection.execute(
            """
            INSERT INTO users (
                national_id, name, role, specialty, password_hash, failed_attempts
            ) VALUES (?, ?, ?, ?, ?, 0)
            """,
            (
                principal[0],
                principal[1],
                principal[2],
                principal[3] or "",
                hash_password(initial_admin_password()),
            ),
        )
    # نشر بلا حسابات: مدير واحد من أسرار البيئة فقط (PORTAL_OWNER_* + INITIAL_ADMIN_PASSWORD)
    _ensure_env_owner_admin(connection)
    try:
        for (national_id,) in connection.execute("SELECT national_id FROM noor_students"):
            text = str(national_id or "").strip()
            if not text.isdigit() or len(text) >= 10:
                continue
            padded = text.zfill(10)
            if connection.execute(
                "SELECT 1 FROM noor_students WHERE national_id = ?",
                (padded,),
            ).fetchone():
                continue
            connection.execute(
                "UPDATE noor_students SET national_id = ? WHERE national_id = ?",
                (padded, text),
            )
    except sqlite3.OperationalError:
        pass
    try:
        first = connection.execute(
            "SELECT id FROM school_programs WHERE id = 2 AND program_name = ?",
            ("التوجيه المهني والتعليمي",),
        ).fetchone()
        second = connection.execute(
            "SELECT id FROM school_programs WHERE id = 3 AND program_name = ?",
            ("التوجيه المهني والتعليمي",),
        ).fetchone()
        if first and second:
            connection.execute(
                "UPDATE school_programs SET is_deleted = 1 WHERE id = 3 AND COALESCE(is_deleted, 0) = 0"
            )
    except sqlite3.OperationalError:
        pass
    cfg = load_trial_config()
    # على المضيف العام: لا بذر تلقائي — البذر عبر تصفير الإدارة فقط مع TRIAL_PASSWORD قوية
    if cfg.get("enabled") and cfg.get("seed_accounts") and trial_password_for_runtime():
        from .runtime_env import published_or_remote_runtime

        if not published_or_remote_runtime():
            try:
                seed_trial_accounts(
                    connection,
                    password=trial_password_for_runtime(),
                    overwrite=bool(cfg.get("overwrite_passwords")),
                )
            except (sqlite3.OperationalError, ValueError):
                pass


def _user_row(connection, national_id):
    return connection.execute(
        """
        SELECT national_id, name, role, password_hash
        FROM users
        WHERE national_id = ?
        """,
        (national_id,),
    ).fetchone()


def _session_role(account_role, staff_role):
    """دور الحساب يغلب سجل المنسوب إذا كان الحساب مدير النظام أو مدير المدرسة."""
    account = str(account_role or "").strip()
    staff = str(staff_role or "").strip()
    if account in {"visitor", "مشرف زائر"}:
        return "مشرف زائر"
    if account.startswith("مدير"):
        return account
    return staff or account


def entry_roles(account_role, staff_role):
    """خيار الدخول يظهر فقط إذا كان الحساب مديرًا وسجل المنسوب دورًا آخر."""
    account = str(account_role or "").strip()
    staff = str(staff_role or "").strip()
    primary = _session_role(account, staff)
    if account.startswith("مدير") and staff and staff != account and not staff.startswith("مدير"):
        return [account, staff]
    return [primary] if primary else []


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _parse_lock(value: str | None) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def resolve_login_identity(national_id: str = "", pick_token: str = "") -> str:
    """يحّل الهوية من رقم صريح أو رمز منتقي الدخول القصير العمر."""
    identity = normalize_national_id(national_id)
    if identity:
        return identity
    token = str(pick_token or "").strip()
    if not token:
        return ""
    connection = _connect()
    try:
        prepare_access(connection)
        connection.execute(
            "DELETE FROM login_staff_picks WHERE expires_at < ?",
            (_utc_now().isoformat(),),
        )
        row = connection.execute(
            "SELECT national_id FROM login_staff_picks WHERE pick_token = ?",
            (token,),
        ).fetchone()
        connection.commit()
        return normalize_national_id(str(row[0] or "") if row else "")
    finally:
        connection.close()


def issue_staff_picker(people: list[dict]) -> list[dict]:
    """قائمة دخول عامة: اسم + هوية مقنّعة + رمز مؤقت — بلا أرقام هوية كاملة."""
    connection = _connect()
    try:
        prepare_access(connection)
        connection.execute(
            "DELETE FROM login_staff_picks WHERE expires_at < ?",
            (_utc_now().isoformat(),),
        )
        expires = (_utc_now() + timedelta(minutes=STAFF_PICK_TTL_MINUTES)).isoformat()
        out = []
        for person in people:
            nid = normalize_national_id(str(person.get("id") or ""))
            name = str(person.get("name") or "").strip()
            if not nid or not name:
                continue
            pick = secrets.token_urlsafe(18)
            connection.execute(
                "INSERT INTO login_staff_picks(pick_token, national_id, expires_at) VALUES (?, ?, ?)",
                (pick, nid, expires),
            )
            out.append(
                {
                    "name": name,
                    "pick_token": pick,
                    "id_masked": ("*" * max(0, len(nid) - 3)) + nid[-3:],
                }
            )
        connection.commit()
        return out
    finally:
        connection.close()


def _record_login_failure(connection, identity: str) -> None:
    row = connection.execute(
        "SELECT COALESCE(failed_attempts, 0) FROM users WHERE national_id = ?",
        (identity,),
    ).fetchone()
    if not row:
        return
    fails = int(row[0] or 0) + 1
    locked = ""
    if fails >= LOGIN_MAX_FAILURES:
        locked = (_utc_now() + timedelta(minutes=LOGIN_LOCK_MINUTES)).isoformat()
        fails = 0
    connection.execute(
        "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE national_id = ?",
        (fails, locked, identity),
    )


def _staff_role_for(connection, identity: str) -> str:
    try:
        staff = connection.execute(
            "SELECT role FROM noor_staff WHERE national_id = ?",
            (identity,),
        ).fetchone()
    except sqlite3.OperationalError:
        return ""
    return str(staff[0] or "") if staff else ""


def _persist_session_row(connection, token: str, identity: str, limited: int = 0) -> None:
    """أفضل جهد لحفظ صف الجلسة — الرمز الموقّع يكفي إن فشل الملف المؤقت بين النسخ."""
    moment = _utc_now().isoformat()
    try:
        connection.execute(
            """
            INSERT OR REPLACE INTO auth_sessions (token, national_id, created_at, limited)
            VALUES (?, ?, ?, ?)
            """,
            (token, identity, moment, int(bool(limited))),
        )
    except sqlite3.OperationalError:
        try:
            connection.execute(
                """
                INSERT OR REPLACE INTO auth_sessions (token, national_id, created_at)
                VALUES (?, ?, ?)
                """,
                (token, identity, moment),
            )
        except sqlite3.OperationalError:
            pass


def _user_payload_from_row(connection, identity: str, row, *, limited: int = 0) -> dict:
    staff_role = _staff_role_for(connection, identity)
    account_role = row[2] if row else ""
    name = (row[1] if row else "") or ""
    roles = entry_roles(account_role, staff_role)
    role = roles[0] if roles else ""
    return {
        "id": identity,
        "name": name,
        "role": role,
        "roles": roles,
        "token": "",
        "must_change_password": bool(limited),
    }


def login(national_id, password, pick_token: str = ""):
    """دخول المنسوبين برقم الهوية فقط — رمز المنتقي مُهمل أمنياً إن وُجد."""
    identity = resolve_login_identity(national_id, pick_token="")
    # توحيد أرقام كلمة المرور الهندية→لاتينية حتى لا تفشل مطابقة سر البيئة بسبب شكل الرقم
    secret_attempt = _normalize_secret_text(password)
    connection = _connect()
    try:
        prepare_access(connection)
        if not identity:
            return None
        owner_hit = match_owner_env_login(identity, secret_attempt)
        # مسار المالك: أي سر مالك مطابق (OWNER_ADMIN_PASSWORD أو INITIAL_ADMIN_PASSWORD)
        # يتجاوز قيمة عالقة في المفتاح المفضّل؛ ثم مزامنة ونجاح فوري برمز موقّع.
        if owner_hit:
            owner_name = owner_hit["name"]
            try:
                _ensure_env_owner_admin(
                    connection, password_override=owner_hit["password"]
                )
                connection.execute(
                    "UPDATE users SET failed_attempts = 0, locked_until = '', is_active = 1 WHERE national_id = ?",
                    (identity,),
                )
            except sqlite3.Error:
                pass
            row = _user_row(connection, identity)
            token = mint_session_token(identity, limited=0)
            _persist_session_row(connection, token, identity, limited=0)
            try:
                connection.commit()
            except sqlite3.Error:
                pass
            if row:
                payload = _user_payload_from_row(connection, identity, row, limited=0)
            else:
                payload = {
                    "id": identity,
                    "name": owner_name or "مدير النظام",
                    "role": "مدير النظام",
                    "roles": ["مدير النظام"],
                    "token": "",
                    "must_change_password": False,
                }
            payload["token"] = token
            if not payload["name"]:
                payload["name"] = owner_name or "مدير النظام"
            if not payload["roles"]:
                payload["roles"] = ["مدير النظام"]
                payload["role"] = "مدير النظام"
            # مالك البيئة بسر مخصّص لا يُقيَّد — حتى لو طابقت كلمته كلمة التجربة.
            payload["must_change_password"] = False
            return payload

        bootstrap_hit = match_owner_bootstrap_login(identity, secret_attempt)
        if bootstrap_hit:
            owner_name = bootstrap_hit["name"]
            try:
                _ensure_env_owner_admin(
                    connection, password_override=bootstrap_hit["password"]
                )
                connection.execute(
                    "UPDATE users SET failed_attempts = 0, locked_until = '', is_active = 1 WHERE national_id = ?",
                    (identity,),
                )
            except sqlite3.Error:
                pass
            row = _user_row(connection, identity)
            token = mint_session_token(identity, limited=1)
            _persist_session_row(connection, token, identity, limited=1)
            try:
                connection.commit()
            except sqlite3.Error:
                pass
            if row:
                payload = _user_payload_from_row(connection, identity, row, limited=1)
            else:
                payload = {
                    "id": identity,
                    "name": owner_name or "مدير النظام",
                    "role": "مدير النظام",
                    "roles": ["مدير النظام"],
                    "token": "",
                    "must_change_password": True,
                }
            payload["token"] = token
            if not payload["name"]:
                payload["name"] = owner_name or "مدير النظام"
            if not payload["roles"]:
                payload["roles"] = ["مدير النظام"]
                payload["role"] = "مدير النظام"
            payload["must_change_password"] = True
            return payload

        lock_row = connection.execute(
            "SELECT locked_until FROM users WHERE national_id = ?",
            (identity,),
        ).fetchone()
        locked_until = _parse_lock(lock_row[0] if lock_row else None)
        if locked_until and locked_until > _utc_now():
            return {"error": "locked", "detail": "الحساب مقفل مؤقتاً بسبب محاولات متكررة. أعد المحاولة لاحقاً."}
        row = _user_row(connection, identity)
        password_ok = bool(row) and verify_password(secret_attempt, row[3])
        if not password_ok and row and secret_attempt != str(password or ""):
            if verify_password(str(password or ""), row[3]):
                password_ok = True
                secret_attempt = str(password or "")
        if not row or not password_ok:
            _record_login_failure(connection, identity)
            connection.commit()
            return None
        try:
            flag = connection.execute(
                "SELECT COALESCE(is_active, 1) FROM users WHERE national_id = ?",
                (identity,),
            ).fetchone()
        except sqlite3.OperationalError:
            flag = (1,)
        if flag and int(flag[0] or 0) != 1:
            return None
        connection.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = '' WHERE national_id = ?",
            (identity,),
        )
        cfg = load_trial_config()
        limited = 0
        if not cfg.get("open_all_windows") and is_trial_bootstrap_password(secret_attempt):
            limited = 1
        token = mint_session_token(identity, limited=limited)
        _persist_session_row(connection, token, identity, limited=limited)
        connection.commit()
        payload = _user_payload_from_row(connection, identity, row, limited=limited)
        payload["token"] = token
        return payload
    finally:
        connection.close()


def session_is_limited(token):
    if load_trial_config().get("open_all_windows"):
        return False
    key = str(token or "").strip()
    if not key:
        return False
    signed = parse_signed_session_token(key)
    # بعد تغيير كلمة المرور يُسقَط limited في صف الجلسة؛ احترم الصف حتى مع s1.* قديم.
    connection = _connect()
    try:
        row = connection.execute(
            "SELECT COALESCE(limited, 0), created_at FROM auth_sessions WHERE token = ?",
            (key,),
        ).fetchone()
    except sqlite3.OperationalError:
        row = None
    finally:
        connection.close()
    if row is not None:
        created_dt = _parse_lock(str(row[1] or "") if len(row) > 1 else "")
        if not created_dt or created_dt + timedelta(hours=SESSION_TOKEN_HOURS) < _utc_now():
            return False
        try:
            return int(row[0] or 0) == 1
        except (TypeError, ValueError):
            return bool(signed and signed.get("limited"))
    if signed is not None:
        return bool(signed.get("limited"))
    return False


def session_user(token):
    key = str(token or "").strip()
    if not key:
        return None
    signed = parse_signed_session_token(key)
    connection = _connect()
    try:
        prepare_access(connection)
        connection.commit()
        if signed is not None:
            identity = signed["national_id"]
            # أعِد مزامنة المالك إن كان الرمز لهوية السر — يغطي نسخة بلا صف users.
            owner_nid, _owner_password, owner_name = env_owner_credentials()
            if owner_nid_valid(owner_nid) and identity == owner_nid:
                _ensure_env_owner_admin(connection)
                connection.commit()
            row = _user_row(connection, identity)
            if not row:
                return None
            try:
                flag = connection.execute(
                    "SELECT COALESCE(is_active, 1) FROM users WHERE national_id = ?",
                    (identity,),
                ).fetchone()
            except sqlite3.OperationalError:
                flag = (1,)
            if flag and int(flag[0] or 0) != 1:
                return None
            limited = bool(signed.get("limited"))
            try:
                lim_row = connection.execute(
                    "SELECT COALESCE(limited, 0) FROM auth_sessions WHERE token = ?",
                    (key,),
                ).fetchone()
                if lim_row is not None and int(lim_row[0] or 0) == 0:
                    limited = False
            except (sqlite3.OperationalError, TypeError, ValueError, IndexError):
                pass
            if load_trial_config().get("open_all_windows"):
                limited = False
            # مالك بسر مخصّص وجلسة غير limited: لا must_change.
            # جلسات الإقلاع (limited=1 في الصف والتوقيع) تبقى مقيدة حتى تغيير الكلمة.
            if (
                owner_nid_valid(owner_nid)
                and identity == owner_nid
                and not limited
            ):
                limited = False
            chosen = ""
            try:
                chosen_row = connection.execute(
                    "SELECT COALESCE(chosen_role, '') FROM auth_sessions WHERE token = ?",
                    (key,),
                ).fetchone()
                chosen = str(chosen_row[0] or "").strip() if chosen_row else ""
            except sqlite3.OperationalError:
                chosen = ""
            staff_role = _staff_role_for(connection, identity)
            roles = entry_roles(row[2], staff_role)
            role = chosen if chosen in roles else (roles[0] if roles else "")
            name = row[1] or (owner_name if identity == owner_nid else "") or ""
            return {
                "id": identity,
                "name": name,
                "role": role,
                "roles": roles,
                "must_change_password": limited,
            }

        row = connection.execute(
            """
            SELECT users.national_id, users.name, users.role, noor_staff.role,
                   COALESCE(users.is_active, 1),
                   COALESCE(auth_sessions.limited, 0),
                   COALESCE(auth_sessions.chosen_role, ''),
                   auth_sessions.created_at
            FROM auth_sessions
            JOIN users ON users.national_id = auth_sessions.national_id
            LEFT JOIN noor_staff ON noor_staff.national_id = users.national_id
            WHERE auth_sessions.token = ?
            """,
            (key,),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    finally:
        connection.close()
    if not row:
        return None
    created_raw = str(row[7] or "") if len(row) > 7 else ""
    created_dt = _parse_lock(created_raw)
    if not created_dt or created_dt + timedelta(hours=SESSION_TOKEN_HOURS) < _utc_now():
        try:
            connection = _connect()
            try:
                connection.execute("DELETE FROM auth_sessions WHERE token = ?", (key,))
                connection.commit()
            finally:
                connection.close()
        except sqlite3.Error:
            pass
        return None
    try:
        if int(row[4] or 0) != 1:
            return None
    except (TypeError, ValueError, IndexError):
        pass
    roles = entry_roles(row[2], row[3])
    chosen = str(row[6] or "").strip() if len(row) > 6 else ""
    role = chosen if chosen in roles else (roles[0] if roles else "")
    try:
        limited = int(row[5] or 0) == 1
    except (TypeError, ValueError, IndexError):
        limited = False
    if load_trial_config().get("open_all_windows"):
        limited = False
    return {
        "id": row[0],
        "name": row[1] or "",
        "role": role,
        "roles": roles,
        "must_change_password": limited,
    }


def set_session_role(token, role):
    """يثبت دور هذه الجلسة فقط. لا يغيّر users.role ولا سجل المنسوبين."""
    key = str(token or "").strip()
    wanted = " ".join(str(role or "").split())
    if not key or not wanted:
        raise ValueError("الدور مطلوب")
    connection = _connect()
    try:
        prepare_access(connection)
        signed = parse_signed_session_token(key)
        identity = ""
        if signed is not None:
            identity = signed["national_id"]
            limited_flag = int(signed.get("limited") or 0)
            try:
                existing_lim = connection.execute(
                    "SELECT COALESCE(limited, 0) FROM auth_sessions WHERE token = ?",
                    (key,),
                ).fetchone()
                if existing_lim is not None:
                    limited_flag = int(existing_lim[0] or 0)
            except (sqlite3.OperationalError, TypeError, ValueError, IndexError):
                pass
            _persist_session_row(connection, key, identity, limited=limited_flag)
            connection.commit()
            account = connection.execute(
                "SELECT role FROM users WHERE national_id = ?",
                (identity,),
            ).fetchone()
            staff_role = _staff_role_for(connection, identity)
            if not account:
                raise PermissionError("لا جلسة")
            allowed = entry_roles(account[0], staff_role)
        else:
            row = connection.execute(
                """
                SELECT users.role, noor_staff.role, users.national_id
                FROM auth_sessions
                JOIN users ON users.national_id = auth_sessions.national_id
                LEFT JOIN noor_staff ON noor_staff.national_id = users.national_id
                WHERE auth_sessions.token = ?
                """,
                (key,),
            ).fetchone()
            if not row:
                raise PermissionError("لا جلسة")
            allowed = entry_roles(row[0], row[1])
            identity = str(row[2] or "")
        if wanted not in allowed:
            raise ValueError("هذا الدور غير متاح لهذا الحساب")
        try:
            connection.execute(
                "UPDATE auth_sessions SET chosen_role = ? WHERE token = ?",
                (wanted, key),
            )
        except sqlite3.OperationalError:
            pass
        connection.commit()
    finally:
        connection.close()
    return wanted


def require_user(token):
    user = session_user(token)
    if not user:
        raise PermissionError("لا جلسة")
    return user


def require_principal(token):
    user = require_user(token)
    if not str(user["role"]).startswith("مدير"):
        raise PermissionError("هذا الإجراء للمدير")
    return user


def change_own_password(
    national_id,
    password,
    *,
    current_password: str = "",
    session_token: str = "",
):
    """يبدّل كلمة الحساب بعد التحقق من الكلمة الحالية — ولا يمس الدور ولا سجل المنسوبين."""
    identity = normalize_national_id(national_id)
    secret = _normalize_secret_text(password)
    current_secret = _normalize_secret_text(current_password)
    if len(secret) < 8:
        raise ValueError("كلمة المرور لا تقل عن 8 أحرف")
    if is_trial_bootstrap_password(secret):
        raise ValueError("اختر كلمة غير كلمة التجربة")
    if _secrets_equal(secret, identity):
        raise ValueError("اختر كلمة مختلفة عن رقم الهوية")
    if not current_secret:
        raise ValueError("أدخل كلمة المرور الحالية للتأكيد")
    if _secrets_equal(secret, current_secret):
        raise ValueError("كلمة المرور الجديدة يجب أن تختلف عن الحالية")
    connection = _connect()
    try:
        row = connection.execute(
            "SELECT id, password_hash FROM users WHERE national_id = ?",
            (identity,),
        ).fetchone()
        if not row:
            raise ValueError("الحساب غير موجود")
        current_ok = verify_password(current_secret, row[1])
        if not current_ok and current_secret != str(current_password or ""):
            current_ok = verify_password(str(current_password or ""), row[1])
        if not current_ok:
            raise ValueError("كلمة المرور الحالية غير صحيحة")
        connection.execute(
            "UPDATE users SET password_hash = ? WHERE national_id = ?",
            (hash_password(secret), identity),
        )
        # أعد إصدار رمزاً غير محدود — لا تعتمد على s1.* القديم الذي يحمل limited=1 في التوقيع
        tok = str(session_token or "").strip()
        chosen = ""
        if tok:
            try:
                prev = connection.execute(
                    "SELECT COALESCE(chosen_role, '') FROM auth_sessions WHERE token = ?",
                    (tok,),
                ).fetchone()
                chosen = str(prev[0] or "").strip() if prev else ""
            except sqlite3.OperationalError:
                chosen = ""
            try:
                connection.execute("DELETE FROM auth_sessions WHERE token = ?", (tok,))
            except sqlite3.OperationalError:
                pass
        else:
            try:
                connection.execute(
                    "UPDATE auth_sessions SET limited = 0 WHERE national_id = ?",
                    (identity,),
                )
            except sqlite3.OperationalError:
                pass
        new_token = mint_session_token(identity, limited=0)
        _persist_session_row(connection, new_token, identity, limited=0)
        if chosen:
            try:
                connection.execute(
                    "UPDATE auth_sessions SET chosen_role = ? WHERE token = ?",
                    (chosen, new_token),
                )
            except sqlite3.OperationalError:
                pass
        connection.commit()
        return new_token
    finally:
        connection.close()


def set_password(national_id, password):
    identity = str(national_id or "").strip()
    secret = str(password or "")
    if len(secret) < 8:
        raise ValueError("كلمة المرور لا تقل عن 8 أحرف")
    connection = _connect()
    try:
        staff = connection.execute(
            "SELECT name, role, specialty FROM noor_staff WHERE national_id = ?",
            (identity,),
        ).fetchone()
        if not staff:
            raise ValueError("المنسوب غير موجود في السجل")
        stored = hash_password(secret)
        current = connection.execute(
            "SELECT id, role FROM users WHERE national_id = ?",
            (identity,),
        ).fetchone()
        role = staff[1] or ""
        if current and str(current[1] or "").startswith("مدير") and not role.startswith("مدير"):
            role = current[1]
        if current:
            connection.execute(
                "UPDATE users SET password_hash = ?, name = ?, role = ? WHERE national_id = ?",
                (stored, staff[0], role, identity),
            )
        else:
            connection.execute(
                """
                INSERT INTO users (
                    national_id, name, role, specialty, password_hash, failed_attempts
                ) VALUES (?, ?, ?, ?, ?, 0)
                """,
                (identity, staff[0], staff[1] or "", staff[2] or "", stored),
            )
        connection.commit()
    finally:
        connection.close()


def users_with_password():
    connection = _connect()
    try:
        rows = connection.execute(
            """
            SELECT national_id,
                   CASE WHEN password_hash IS NULL OR trim(password_hash) = '' THEN 0 ELSE 1 END
            FROM users
            """
        ).fetchall()
    finally:
        connection.close()
    return [{"national_id": row[0], "has_password": bool(row[1])} for row in rows]


def _backup_path(name):
    filename = Path_name(name)
    folder = backup_dir()
    path = (folder / filename).resolve()
    if path.parent != folder.resolve() or not BACKUP_NAME.match(filename):
        raise ValueError("اسم النسخة غير صالح")
    return path


def Path_name(name):
    return str(name or "").strip()


def list_backups():
    folder = backup_dir()
    rows = []
    for path in folder.glob("school_1059_*.db"):
        if not BACKUP_NAME.match(path.name):
            continue
        stamp = path.stat()
        rows.append({
            "name": path.name,
            "bytes": stamp.st_size,
            "modified": datetime.fromtimestamp(stamp.st_mtime).replace(microsecond=0).isoformat(sep=" "),
        })
    rows.sort(key=lambda item: item["name"], reverse=True)
    return rows


def create_backup():
    folder = backup_dir()
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    name = f"school_1059_{stamp}.db"
    path = folder / name
    if path.exists():
        name = datetime.now().strftime("school_1059_%Y-%m-%d_%H-%M-%S.db")
        path = folder / name
    source = sqlite3.connect(_db_path())
    target = sqlite3.connect(path)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    return {"name": path.name, "bytes": path.stat().st_size}


def restore_backup(name):
    path = _backup_path(name)
    if not path.is_file():
        raise ValueError("النسخة غير موجودة")
    source = sqlite3.connect(path)
    target = sqlite3.connect(_db_path())
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    return {"name": path.name}
