"""دخول المدير، جلساته، ونسخ قاعدة المدرسة."""

import hashlib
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

BACKUP_NAME = re.compile(r"^school_1059_\d{4}-\d{2}-\d{2}_\d{2}-\d{2}(?:-\d{2})?\.db$")
# توحيد الأرقام الهندية ٠–٩ إلى ASCII للتخزين والمطابقة (الدخول لا يفشل بسبب شكل الرقم)
_EASTERN_TO_ASCII = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalize_national_id(value: str) -> str:
    """يستخرج أرقام الهوية فقط ويحوّل الهندية إلى لاتينية."""
    text = str(value or "").translate(_EASTERN_TO_ASCII)
    return "".join(ch for ch in text if ch.isdigit())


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
    return secrets.compare_digest(secret, trial)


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
    """هوية مالك صالحة: ≥١٠ أرقام وليست رمز منظومة (مثل ١٠٥٩)."""
    nid = normalize_national_id(identity)
    if len(nid) < 10:
        return False
    if nid in _REJECTED_OWNER_NIDS:
        return False
    return True


def _raw_env_owner_nid() -> str:
    """أفضل هوية مالك من الأسماء المدعومة (OWNER_NATIONAL_ID ثم PORTAL_OWNER_NID) بعد التطبيع."""
    from .app_secrets import OWNER_NID_KEYS, read_secret

    # فضّل أول قيمة صالحة؛ إن لم توجد أعد أول رقم خام (للتشخيص: رمز مدرسة).
    raw_candidates: list[str] = []
    for key in OWNER_NID_KEYS:
        raw = normalize_national_id(read_secret(key))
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
        nid = normalize_national_id(read_secret(key))
        if not nid:
            continue
        if nid in _REJECTED_OWNER_NIDS:
            return True
        if len(nid) < 10 and nid.endswith("059"):
            return True
    return False


def env_owner_credentials() -> tuple[str, str, str]:
    """هوية وكلمة واسم المالك من أسرار التطبيق فقط — بلا ملف PII في الحزمة.

    الأسماء الجديدة (OWNER_NATIONAL_ID / OWNER_ADMIN_PASSWORD) تُفضَّل لكسر القيم العالقة
    مثل PORTAL_OWNER_NID=1059 على بعض منصّات الحقن.
    """
    from .app_secrets import OWNER_NAME_KEYS, OWNER_PASSWORD_KEYS, read_secret

    env_nid = _raw_env_owner_nid()
    password = read_secret(*OWNER_PASSWORD_KEYS)
    display = read_secret(*OWNER_NAME_KEYS) or "مدير النظام"
    identity = env_nid if owner_nid_valid(env_nid) else ""
    return identity, password, display


def owner_nid_source() -> str:
    """مصدر الهوية الفعّالة: اسم المفتاح المستخدم أو none."""
    from .app_secrets import OWNER_NID_KEYS, read_secret

    for key in OWNER_NID_KEYS:
        raw = normalize_national_id(read_secret(key))
        if owner_nid_valid(raw):
            return key
    return "none"


def owner_env_ready() -> bool:
    """هل أسرار المالك كافية لإنشاء/مزامنة حساب الدخول؟"""
    identity, password, _display = env_owner_credentials()
    return owner_nid_valid(identity) and len(password) >= 8


def owner_health_flags() -> dict:
    """إشارات جاهزية أسرار المالك لـ /health — بلا أرقام هوية ولا قيم أسرار."""
    from .app_secrets import (
        OWNER_NID_KEYS,
        OWNER_PASSWORD_KEYS,
        TRIAL_PASSWORD_KEYS,
        secret_keys_present,
    )
    from .runtime_env import published_or_remote_runtime

    identity, password, _display = env_owner_credentials()
    nid_ok = owner_nid_valid(identity)
    password_ok = len(password) >= 8
    present = secret_keys_present(
        list(OWNER_NID_KEYS) + list(OWNER_PASSWORD_KEYS) + list(TRIAL_PASSWORD_KEYS)
    )
    return {
        "owner_env_ready": bool(nid_ok and password_ok),
        "owner_nid_configured": nid_ok,
        "owner_password_configured": password_ok,
        "owner_nid_looks_like_school_code": owner_nid_looks_like_school_code(),
        "owner_nid_source": owner_nid_source(),
        "trial_password_configured": bool(trial_password_for_runtime()),
        "published_runtime": bool(published_or_remote_runtime()),
        "secret_keys_present": present,
    }


def _ensure_env_owner_admin(connection) -> None:
    """يضمن حساب المالك من PORTAL_OWNER_NID + INITIAL_ADMIN_PASSWORD.

    متى وُجد السرّان بقوة كافية (≥١٠ للهوية، ≥٨ للكلمة) يُنشأ الحساب أو تُزامَن
    كلمة المرور من السر — محلياً وعلى المضيف المنشور — حتى لا يبقى هاش قديم بعد
    تحديث أسرار التطبيق.
    """
    from .runtime_env import published_or_remote_runtime

    identity, password, display = env_owner_credentials()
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


def prepare_access(connection):
    """جدول الجلسة، ومستخدم المدير مرة واحدة، وإصلاحات البيانات المتفق عليها."""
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
    principal = connection.execute(
        """
        SELECT national_id, name, role, specialty
        FROM noor_staff
        WHERE role LIKE 'مدير%'
        ORDER BY national_id
        LIMIT 1
        """
    ).fetchone()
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
    cfg = load_trial_config()
    # على المضيف العام: لا بذر تلقائي — البذر عبر تصفير الإدارة فقط مع TRIAL_PASSWORD قوية
    if cfg.get("enabled") and cfg.get("seed_accounts") and trial_password_for_runtime():
        from .runtime_env import published_or_remote_runtime

        if not published_or_remote_runtime():
            seed_trial_accounts(
                connection,
                password=trial_password_for_runtime(),
                overwrite=bool(cfg.get("overwrite_passwords")),
            )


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


def login(national_id, password, pick_token: str = ""):
    """دخول المنسوبين برقم الهوية فقط — رمز المنتقي مُهمل أمنياً إن وُجد."""
    identity = resolve_login_identity(national_id, pick_token="")
    # توحيد أرقام كلمة المرور الهندية→لاتينية حتى لا تفشل مطابقة سر البيئة بسبب شكل الرقم
    secret_attempt = str(password or "").translate(_EASTERN_TO_ASCII)
    connection = _connect()
    try:
        prepare_access(connection)
        if not identity:
            return None
        # مصدر موثوق: إن طابقت الهوية PORTAL_OWNER_NID والكلمة INITIAL_ADMIN_PASSWORD
        # أعد المزامنة فوراً ثم أكمل الدخول (يعالج هاشاً قديماً أو سراً حُدّث بعد البذر).
        owner_nid, owner_password, _owner_name = env_owner_credentials()
        if (
            owner_nid_valid(owner_nid)
            and identity == owner_nid
            and len(owner_password) >= 8
            and secrets.compare_digest(secret_attempt, owner_password)
        ):
            _ensure_env_owner_admin(connection)
            connection.commit()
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
        token = secrets.token_urlsafe(32)
        moment = datetime.now().replace(microsecond=0).isoformat(sep=" ")
        cfg = load_trial_config()
        limited = 0
        if not cfg.get("open_all_windows") and is_trial_bootstrap_password(secret_attempt):
            limited = 1
        connection.execute(
            """
            INSERT INTO auth_sessions (token, national_id, created_at, limited)
            VALUES (?, ?, ?, ?)
            """,
            (token, identity, moment, limited),
        )
        connection.commit()
        staff = connection.execute(
            "SELECT role FROM noor_staff WHERE national_id = ?",
            (identity,),
        ).fetchone()
        staff_role = staff[0] if staff else ""
        roles = entry_roles(row[2], staff_role)
        role = roles[0] if roles else ""
        return {
            "id": row[0],
            "name": row[1] or "",
            "role": role,
            "roles": roles,
            "token": token,
            "must_change_password": bool(limited),
        }
    finally:
        connection.close()


def session_is_limited(token):
    if load_trial_config().get("open_all_windows"):
        return False
    key = str(token or "").strip()
    if not key:
        return False
    connection = _connect()
    try:
        row = connection.execute(
            "SELECT COALESCE(limited, 0) FROM auth_sessions WHERE token = ?",
            (key,),
        ).fetchone()
    except sqlite3.OperationalError:
        return False
    finally:
        connection.close()
    if not row:
        return False
    try:
        return int(row[0] or 0) == 1
    except (TypeError, ValueError):
        return False


def session_user(token):
    key = str(token or "").strip()
    if not key:
        return None
    connection = _connect()
    try:
        prepare_access(connection)
        connection.commit()
        row = connection.execute(
            """
            SELECT users.national_id, users.name, users.role, noor_staff.role,
                   COALESCE(users.is_active, 1),
                   COALESCE(auth_sessions.limited, 0),
                   COALESCE(auth_sessions.chosen_role, '')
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
        row = connection.execute(
            """
            SELECT users.role, noor_staff.role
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
        if wanted not in allowed:
            raise ValueError("هذا الدور غير متاح لهذا الحساب")
        connection.execute(
            "UPDATE auth_sessions SET chosen_role = ? WHERE token = ?",
            (wanted, key),
        )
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
    secret = str(password or "")
    current_secret = str(current_password or "")
    if len(secret) < 8:
        raise ValueError("كلمة المرور لا تقل عن 8 أحرف")
    if is_trial_bootstrap_password(secret):
        raise ValueError("اختر كلمة غير كلمة التجربة")
    if not current_secret:
        raise ValueError("أدخل كلمة المرور الحالية للتأكيد")
    connection = _connect()
    try:
        row = connection.execute(
            "SELECT id, password_hash FROM users WHERE national_id = ?",
            (identity,),
        ).fetchone()
        if not row:
            raise ValueError("الحساب غير موجود")
        if not verify_password(current_secret, row[1]):
            raise ValueError("كلمة المرور الحالية غير صحيحة")
        connection.execute(
            "UPDATE users SET password_hash = ? WHERE national_id = ?",
            (hash_password(secret), identity),
        )
        # ارفع القيد عن جلسة الطلب فقط — لا تُفتح كل جلسات الهوية دفعة واحدة
        tok = str(session_token or "").strip()
        if tok:
            connection.execute(
                "UPDATE auth_sessions SET limited = 0 WHERE token = ?",
                (tok,),
            )
        else:
            connection.execute(
                "UPDATE auth_sessions SET limited = 0 WHERE national_id = ?",
                (identity,),
            )
        connection.commit()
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
