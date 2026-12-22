# حسابات طوعية للمنسوبين: بريد رسمي فريد، اعتماد يدوي، ورمز تفعيل محلي لمرة واحدة.
# تُحمَّل عبر planning_session_api دون تعديل app.py.
# لا تفتح School_Data/school_1059.db من الاختبار؛ المسار يُضبط بـ DATABASE_PATH.
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

router = APIRouter(tags=["account-lifecycle"])

EASTERN = "٠١٢٣٤٥٦٧٨٩"
WESTERN = "0123456789"
_DIGIT_TRANS = str.maketrans(EASTERN + "۰۱۲۳۴۵۶۷۸۹", WESTERN + WESTERN)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PACKAGED_DB = (_PROJECT_ROOT / "School_Data" / "school_1059.db").resolve()

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
NID_RE = re.compile(r"(?<!\d)\d{10}(?!\d)")
SYNTHETIC_ID_RE = re.compile(r"^id-(\d+)$", re.IGNORECASE)
HANDLE_MAX = 40
CODE_TTL_HOURS = 48
MAX_ATTEMPTS = 5
LOCK_MINUTES = 15
RECEIPT_PREFIX = "acc_"
ACT_PREFIX = "act-v1|"
THROTTLE_PREFIX = "athr-v1|"
ACCOUNT_KEY_PREFIX = "acc_"

STATUSES = ("pending", "approved", "active", "rejected", "revoked")
STATUS_AR = {
    "pending": "بانتظار اعتماد المدير",
    "approved": "معتمد بانتظار التفعيل",
    "active": "نشط",
    "rejected": "مرفوض",
    "revoked": "مُبطَل",
}
CLOSED_ROLES = ("منسوب", "معلم", "وكيل", "مشرف زائر")
FORBIDDEN_PUBLIC_KEYS = frozenset(
    {
        "name",
        "display_name",
        "full_name",
        "first_name",
        "last_name",
        "الاسم",
        "national_id",
        "nid",
        "identity",
        "الهوية",
        "رقم_الهوية",
        "السجل_المدني",
        "mobile",
        "phone",
        "الجوال",
    }
)
PII_REJECT = "رُفضت الحمولة لأنها تحتوي هوية أو اسماً شخصياً."
PENDING_BLOCK = "الحساب بانتظار اعتماد المدير ولا يمكن الدخول."
BAD_LOGIN = "معرّف الدخول أو الرمز غير صحيح."
PASSWORD_EQ_LOGIN = "كلمة المرور لا تطابق البريد أو وسم الدخول."
CONSENT_REQUIRED = "يلزم الموافقة الصريحة على إنشاء الحساب."
EMAIL_REQUIRED = "البريد الرسمي المدرسي مطلوب."
EMAIL_TAKEN = "هذا المعرّف مسجّل مسبقاً."
LOCKED = "محاولات كثيرة. انتظر ثم أعد المحاولة."
MISSING_SEND = {
    "activation_delivery": "local_code",
    "send_channel_missing": ["email_otp", "telegram"],
}

USER_EXTRAS = {
    "official_email": "TEXT",
    "login_handle": "TEXT",
    "account_status": "TEXT NOT NULL DEFAULT 'active'",
    "consent_at": "TEXT NOT NULL DEFAULT ''",
    "must_set_password": "INTEGER NOT NULL DEFAULT 0",
    "activation_hash": "TEXT NOT NULL DEFAULT ''",
    "activation_expires_at": "TEXT NOT NULL DEFAULT ''",
}

REQUEST_SCHEMA = """
CREATE TABLE IF NOT EXISTS account_registration_requests (
    receipt TEXT PRIMARY KEY,
    account_key TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_account_reg_key ON account_registration_requests(account_key);

CREATE TABLE IF NOT EXISTS account_auth_throttle (
    throttle_key TEXT PRIMARY KEY,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""


def western_digits(value: Any) -> str:
    return str("" if value is None else value).translate(_DIGIT_TRANS)


def to_eastern(value: Any) -> str:
    text = str("" if value is None else value)
    return "".join(EASTERN[int(ch)] if ch.isdigit() else ch for ch in text)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(moment: datetime | None = None) -> str:
    return (moment or _now()).isoformat()


def _parse_iso(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def normalize_email(value: Any) -> str:
    return str(value or "").strip().lower()


def _hash_text(prefix: str, value: str) -> str:
    raw = prefix + western_digits(value).strip()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_activation(code: str) -> str:
    return _hash_text(ACT_PREFIX, str(code or "").strip().upper())


def _new_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


def _new_receipt() -> str:
    return RECEIPT_PREFIX + secrets.token_urlsafe(18)


def _new_account_key() -> str:
    return ACCOUNT_KEY_PREFIX + secrets.token_hex(12)


def _client_key(request: Request | None) -> str:
    host = ""
    if request is not None and request.client is not None:
        host = str(request.client.host or "")
    return _hash_text(THROTTLE_PREFIX, host or "unknown")


def _norm_key(key: Any) -> str:
    return str(key or "").strip().lower().replace("-", "_").replace(" ", "_")


def reject_public_identity(payload: Any) -> None:
    stack: list[Any] = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if _norm_key(key) in FORBIDDEN_PUBLIC_KEYS:
                    raise HTTPException(status_code=400, detail=PII_REJECT)
                stack.append(value)
        elif isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, str):
            compact = re.sub(r"[\s\-()]", "", western_digits(node))
            if NID_RE.search(compact):
                raise HTTPException(status_code=400, detail=PII_REJECT)


def _clean_handle(value: Any, *, required: bool) -> str:
    handle = " ".join(str(value or "").strip().split())
    if not handle:
        if required:
            raise HTTPException(status_code=400, detail="وسم الدخول مطلوب.")
        return ""
    if len(handle) > HANDLE_MAX:
        raise HTTPException(status_code=400, detail="وسم الدخول أطول من المسموح.")
    compact = re.sub(r"\D", "", western_digits(handle))
    if len(compact) >= 10:
        raise HTTPException(status_code=400, detail=PII_REJECT)
    if "@" in handle:
        raise HTTPException(status_code=400, detail="وسم الدخول ليس بريداً.")
    return handle


def _clean_email(value: Any, *, required: bool) -> str:
    email = normalize_email(value)
    if not email:
        if required:
            raise HTTPException(status_code=400, detail=EMAIL_REQUIRED)
        return ""
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(status_code=400, detail="البريد الرسمي غير صالح.")
    return email


def _clean_role(value: Any) -> str:
    role = str(value or "").strip() or "منسوب"
    if role not in CLOSED_ROLES:
        raise HTTPException(status_code=400, detail="الدور غير ضمن القائمة المغلقة.")
    return role


def _truthy(value: Any) -> bool:
    if value is True or value == 1:
        return True
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _password_equals_login(password: str, email: str, handle: str) -> bool:
    secret = str(password or "")
    if not secret:
        return False
    lowered = secret.strip().lower()
    if email and lowered == email.strip().lower():
        return True
    if handle and secret.strip() == handle.strip():
        return True
    return False


def connect() -> sqlite3.Connection:
    from .database import connect as db_connect

    raw = (os.environ.get("DATABASE_PATH") or "").strip()
    if raw:
        path = Path(raw)
        if not path.is_absolute():
            path = _PROJECT_ROOT / path
        try:
            resolved = path.resolve()
        except OSError as error:
            raise RuntimeError("مسار قاعدة الحسابات غير صالح") from error
        if resolved == _PACKAGED_DB:
            raise RuntimeError("وحدة الحسابات ترفض School_Data/school_1059.db")
    connection = db_connect()
    connection.row_factory = sqlite3.Row
    ensure_account_schema(connection)
    return connection


def ensure_account_schema(connection: sqlite3.Connection) -> None:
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
    user_cols = {str(row[1]) for row in connection.execute("PRAGMA table_info(users)")}
    for name, definition in USER_EXTRAS.items():
        if name not in user_cols:
            connection.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
    session_cols = {str(row[1]) for row in connection.execute("PRAGMA table_info(auth_sessions)")}
    if "limited" not in session_cols:
        connection.execute(
            "ALTER TABLE auth_sessions ADD COLUMN limited INTEGER NOT NULL DEFAULT 0"
        )
    if "is_active" not in user_cols:
        try:
            connection.execute(
                "ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1"
            )
        except sqlite3.OperationalError:
            pass
    connection.executescript(REQUEST_SCHEMA)
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_users_official_email
        ON users(official_email)
        WHERE official_email IS NOT NULL AND trim(official_email) != ''
        """
    )
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_users_login_handle
        ON users(login_handle)
        WHERE login_handle IS NOT NULL AND trim(login_handle) != ''
        """
    )
    bind_owner_official_email(connection)


def _throttle_row(connection: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT throttle_key, failed_attempts, locked_until FROM account_auth_throttle WHERE throttle_key = ?",
        (key,),
    ).fetchone()


def _guard_throttle(connection: sqlite3.Connection, key: str) -> None:
    row = _throttle_row(connection, key)
    if not row:
        return
    locked_until = _parse_iso(str(row["locked_until"] or ""))
    if locked_until and locked_until > _now():
        raise HTTPException(status_code=429, detail=LOCKED)


def _fail_throttle(connection: sqlite3.Connection, key: str) -> None:
    now = _now()
    row = _throttle_row(connection, key)
    attempts = int(row["failed_attempts"] if row else 0) + 1
    locked = ""
    if attempts >= MAX_ATTEMPTS:
        locked = _iso(now + timedelta(minutes=LOCK_MINUTES))
        attempts = 0
    connection.execute(
        """
        INSERT INTO account_auth_throttle(throttle_key, failed_attempts, locked_until, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(throttle_key) DO UPDATE SET
            failed_attempts = excluded.failed_attempts,
            locked_until = excluded.locked_until,
            updated_at = excluded.updated_at
        """,
        (key, attempts, locked, _iso(now)),
    )


def _clear_throttle(connection: sqlite3.Connection, key: str) -> None:
    connection.execute("DELETE FROM account_auth_throttle WHERE throttle_key = ?", (key,))


def _require_principal(x_session_token: str) -> dict[str, Any]:
    from .access import require_principal

    token = str(x_session_token or "").strip()
    try:
        return require_principal(token)
    except PermissionError as error:
        message = str(error)
        status = 401 if message == "لا جلسة" else 403
        raise HTTPException(status_code=status, detail=message) from error


def _require_user(x_session_token: str) -> dict[str, Any]:
    from .access import require_user

    token = str(x_session_token or "").strip()
    try:
        return require_user(token)
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


def _mint_opaque_session(connection: sqlite3.Connection, identity: str, *, limited: int) -> str:
    token = secrets.token_urlsafe(32)
    moment = _iso()
    try:
        connection.execute(
            """
            INSERT OR REPLACE INTO auth_sessions (token, national_id, created_at, limited)
            VALUES (?, ?, ?, ?)
            """,
            (token, identity, moment, int(bool(limited))),
        )
    except sqlite3.OperationalError:
        connection.execute(
            """
            INSERT OR REPLACE INTO auth_sessions (token, national_id, created_at)
            VALUES (?, ?, ?)
            """,
            (token, identity, moment),
        )
    return token


def _issue_activation(connection: sqlite3.Connection, account_key: str) -> str:
    from .access import hash_password

    code = _new_code()
    expires = _iso(_now() + timedelta(hours=CODE_TTL_HOURS))
    connection.execute(
        """
        UPDATE users
        SET activation_hash = ?, activation_expires_at = ?, must_set_password = 1,
            password_hash = COALESCE(password_hash, '')
        WHERE national_id = ?
        """,
        (hash_activation(code), expires, account_key),
    )
    # لا تُحفظ الكلمة من الرمز كنص؛ الهاش للرمز فقط حتى يعيّن المستخدم كلمة خاصة.
    _ = hash_password
    return code


def bound_owner_official_email() -> str:
    """بريد مدرستي المربوط لحساب المدير من الأسرار فقط — بلا اختراع قيمة."""
    from .app_secrets import OWNER_EMAIL_KEYS, read_secret

    email = normalize_email(read_secret(*OWNER_EMAIL_KEYS))
    if email and EMAIL_RE.fullmatch(email):
        return email
    return ""


def owner_email_is_bound() -> bool:
    """هل وُجد بريد مدير مربوط؟ بلا إعادة القيمة."""
    return bool(bound_owner_official_email())


def bind_owner_official_email(connection: sqlite3.Connection) -> None:
    """يربط البريد الرسمي بحساب المدير إن وُجد السر ولم يُستخدم لشخص آخر."""
    from .access import env_owner_credentials, owner_nid_valid

    email = bound_owner_official_email()
    if not email:
        return
    identity, _password, _display = env_owner_credentials()
    if not owner_nid_valid(identity):
        return
    try:
        taken = connection.execute(
            "SELECT national_id FROM users WHERE lower(trim(COALESCE(official_email,''))) = ? LIMIT 1",
            (email,),
        ).fetchone()
    except sqlite3.OperationalError:
        return
    if taken is not None and str(taken[0] or "") != identity:
        return
    try:
        connection.execute(
            """
            UPDATE users
            SET official_email = ?
            WHERE national_id = ?
              AND (
                    official_email IS NULL
                    OR trim(official_email) = ''
                    OR lower(trim(official_email)) = ?
                  )
            """,
            (email, identity, email),
        )
    except sqlite3.OperationalError:
        return


def _login_scan_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """يحذف معرّف الدخول وكلمة المرور من فحص الهوية حتى لا يُرفض المسار الانتقالي."""
    scan = dict(payload or {})
    for key in (
        "login_id",
        "official_email",
        "email",
        "handle",
        "password",
        "activation_code",
        "code",
    ):
        scan.pop(key, None)
    return scan


def _transitional_or_bound_login(login_id: str, password: str) -> dict[str, Any] | None:
    """دخول المدير من السجل الانتقالي أو البريد المربوط عبر access.login — بلا كشف أسرار."""
    from .access import env_owner_credentials, login as access_login, owner_nid_valid, normalize_national_id

    identity = ""
    nid = normalize_national_id(login_id)
    if owner_nid_valid(nid) and re.fullmatch(r"\d{10}", nid):
        identity = nid
    else:
        email = normalize_email(login_id)
        bound = bound_owner_official_email()
        env_nid, _password, _display = env_owner_credentials()
        if email and bound and email == bound and owner_nid_valid(env_nid):
            identity = env_nid
    if not identity or not password:
        return None
    result = access_login(identity, password)
    if not result:
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    if result.get("error") == "locked":
        raise HTTPException(status_code=403, detail=str(result.get("detail") or LOCKED))
    role = str(result.get("role") or "منسوب")
    roles = result.get("roles") if isinstance(result.get("roles"), list) else [role]
    return {
        "ok": True,
        "token": str(result.get("token") or ""),
        "must_change_password": bool(result.get("must_change_password")),
        "must_set_password": False,
        "id": str(result.get("id") or identity),
        "role": role,
        "roles": [str(item) for item in roles if item] or [role],
        "name": str(result.get("name") or ""),
    }


def _user_by_login(connection: sqlite3.Connection, login_id: str) -> sqlite3.Row | None:
    email = normalize_email(login_id)
    handle = " ".join(str(login_id or "").strip().split())
    row = None
    if email and "@" in email:
        row = connection.execute(
            "SELECT * FROM users WHERE lower(trim(COALESCE(official_email,''))) = ? LIMIT 1",
            (email,),
        ).fetchone()
    if row is None and handle:
        row = connection.execute(
            "SELECT * FROM users WHERE trim(COALESCE(login_handle,'')) = ? LIMIT 1",
            (handle,),
        ).fetchone()
    return row


def _status_of(row: sqlite3.Row | dict[str, Any]) -> str:
    getter = row.keys if hasattr(row, "keys") else None
    if getter:
        status = str(row["account_status"] if "account_status" in row.keys() else "") or ""
    else:
        status = str(row.get("account_status") or "")
    status = status.strip()
    if status in STATUSES:
        return status
    active = int((row["is_active"] if "is_active" in row.keys() else 1) or 0)
    return "active" if active else "pending"


def _public_status_payload(status: str) -> dict[str, Any]:
    key = status if status in STATUSES else "pending"
    return {
        "ok": True,
        "status": key,
        "status_ar": STATUS_AR[key],
        "send_channel": dict(MISSING_SEND),
    }


def _login_id_of(row: sqlite3.Row | dict[str, Any]) -> tuple[str, str]:
    keys = set(row.keys()) if hasattr(row, "keys") else set(row)
    email = normalize_email(row["official_email"] if "official_email" in keys else "")
    handle = str(row["login_handle"] if "login_handle" in keys else "" or "").strip()
    if email:
        return email, "email"
    if handle:
        return handle, "handle"
    return "", "legacy"


def list_account_items(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    """بطاقة واحدة لكل شخص محفوظ. يطوي id-101 مع الهوية العشرية دون اختراع صفوف."""
    connection.row_factory = sqlite3.Row
    ensure_account_schema(connection)
    try:
        rows = connection.execute(
            """
            SELECT u.id,
                   u.national_id,
                   COALESCE(u.official_email, '') AS official_email,
                   COALESCE(u.login_handle, '') AS login_handle,
                   COALESCE(u.account_status, 'active') AS account_status,
                   COALESCE(u.name, '') AS user_name,
                   CASE WHEN u.role IN ('visitor', 'مشرف زائر') THEN 'مشرف زائر'
                        ELSE COALESCE(s.role, u.role) END AS role,
                   CASE WHEN u.password_hash IS NULL OR trim(u.password_hash) = '' THEN 0 ELSE 1 END AS has_password,
                   COALESCE(u.is_active, 1) AS is_active,
                   COALESCE(s.name, '') AS staff_name,
                   COALESCE(u.must_set_password, 0) AS must_set_password
            FROM users u
            LEFT JOIN (
                SELECT national_id, MIN(name) AS name, MIN(role) AS role
                FROM noor_staff
                GROUP BY national_id
            ) s ON s.national_id = u.national_id
            ORDER BY u.id
            """
        ).fetchall()
    except sqlite3.OperationalError:
        try:
            rows = connection.execute(
                """
                SELECT u.id, u.national_id, '' AS official_email, '' AS login_handle,
                       'active' AS account_status, COALESCE(u.name, '') AS user_name,
                       COALESCE(u.role, '') AS role,
                       CASE WHEN u.password_hash IS NULL OR trim(u.password_hash) = '' THEN 0 ELSE 1 END AS has_password,
                       COALESCE(u.is_active, 1) AS is_active, '' AS staff_name, 0 AS must_set_password
                FROM users u
                ORDER BY u.id
                """
            ).fetchall()
        except sqlite3.Error:
            return []
    by_pk: dict[int, sqlite3.Row] = {}
    by_nid: dict[str, list[sqlite3.Row]] = {}
    by_email: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        pk = int(row["id"])
        by_pk[pk] = row
        nid = str(row["national_id"] or "").strip()
        if nid:
            by_nid.setdefault(nid, []).append(row)
        email = normalize_email(row["official_email"])
        if email:
            by_email.setdefault(email, []).append(row)

    hidden: set[int] = set()

    def hide_extras(group: list[sqlite3.Row]) -> None:
        if len(group) < 2:
            return
        keep = min(int(item["id"]) for item in group)
        for item in group:
            if int(item["id"]) != keep:
                hidden.add(int(item["id"]))

    for group in by_nid.values():
        hide_extras(group)
    for group in by_email.values():
        hide_extras(group)
    # بطاقة id-101 المكررة لنفس حساب 1008379958 — بلا اختراع أشخاص.
    if "id-101" in by_nid and "1008379958" in by_nid:
        for item in by_nid["id-101"]:
            hidden.add(int(item["id"]))

    for row in rows:
        pk = int(row["id"])
        if pk in hidden:
            continue
        match = SYNTHETIC_ID_RE.fullmatch(str(row["national_id"] or "").strip())
        if not match:
            continue
        target_pk = int(match.group(1))
        target = by_pk.get(target_pk)
        if target is not None and int(target["id"]) != pk:
            hidden.add(pk)
            continue
        # id-101 مع 1008379958 لنفس الشخص المحفوظ: نفس الاسم غير الفارغ، أو الهدف يحمل هوية عشرية.
        name = str(row["staff_name"] or row["user_name"] or "").strip()
        for other in rows:
            other_nid = str(other["national_id"] or "").strip()
            if not re.fullmatch(r"\d{10}", other_nid):
                continue
            other_name = str(other["staff_name"] or other["user_name"] or "").strip()
            same_name = bool(name) and name == other_name
            points_at = int(other["id"]) == target_pk
            if same_name or points_at:
                hidden.add(pk)
                break

    items: list[dict[str, Any]] = []
    seen_login: set[str] = set()
    for row in rows:
        pk = int(row["id"])
        if pk in hidden:
            continue
        login_id, login_kind = _login_id_of(row)
        nid = str(row["national_id"] or "").strip()
        dedupe_key = login_id or nid or f"pk-{pk}"
        if dedupe_key in seen_login:
            continue
        seen_login.add(dedupe_key)
        status = str(row["account_status"] or "").strip() or (
            "active" if int(row["is_active"] or 0) else "pending"
        )
        if status not in STATUSES:
            status = "active"
        display = login_id
        if not display:
            display = str(row["staff_name"] or "").strip() or "حساب قائم"
        items.append(
            {
                "account_key": nid,
                "national_id": nid if login_kind == "legacy" else "",
                "login_id": login_id,
                "login_kind": login_kind,
                "display": display,
                "name": str(row["staff_name"] or "").strip() if login_kind == "legacy" else "",
                "role": str(row["role"] or ""),
                "has_password": bool(row["has_password"]) and not int(row["must_set_password"] or 0),
                "is_active": bool(int(row["is_active"] or 0)) and status == "active",
                "status": status,
                "status_ar": STATUS_AR.get(status, STATUS_AR["active"]),
                "must_set_password": bool(int(row["must_set_password"] or 0)),
            }
        )
    items.sort(key=lambda item: (item.get("display") or "", item.get("account_key") or ""))
    return items


def _insert_user(
    connection: sqlite3.Connection,
    *,
    email: str,
    handle: str,
    role: str,
    status: str,
    consent_at: str,
    is_active: int,
) -> str:
    account_key = _new_account_key()
    try:
        connection.execute(
            """
            INSERT INTO users (
                national_id, name, role, specialty, password_hash, failed_attempts,
                is_active, official_email, login_handle, account_status, consent_at,
                must_set_password, activation_hash, activation_expires_at
            ) VALUES (?, '', ?, '', '', 0, ?, ?, ?, ?, ?, 1, '', '')
            """,
            (
                account_key,
                role,
                is_active,
                email or None,
                handle or None,
                status,
                consent_at,
            ),
        )
    except sqlite3.IntegrityError as error:
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN) from error
    return account_key


@router.post("/api/accounts/register")
def register_account(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    attach_host_gates()
    reject_public_identity(payload)
    if not _truthy(payload.get("consent") or payload.get("consent_ack")):
        raise HTTPException(status_code=400, detail=CONSENT_REQUIRED)
    email = _clean_email(payload.get("official_email") or payload.get("email"), required=True)
    handle = _clean_handle(payload.get("handle"), required=False)
    role = _clean_role(payload.get("role"))
    connection = connect()
    throttle = _client_key(request)
    try:
        _guard_throttle(connection, throttle)
        existing = _user_by_login(connection, email)
        if existing:
            _fail_throttle(connection, throttle)
            connection.commit()
            raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
        if handle:
            taken = connection.execute(
                "SELECT 1 FROM users WHERE trim(COALESCE(login_handle,'')) = ?",
                (handle,),
            ).fetchone()
            if taken:
                raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
        account_key = _insert_user(
            connection,
            email=email,
            handle=handle,
            role=role,
            status="pending",
            consent_at=_iso(),
            is_active=0,
        )
        receipt = _new_receipt()
        connection.execute(
            "INSERT INTO account_registration_requests(receipt, account_key, created_at) VALUES (?, ?, ?)",
            (receipt, account_key, _iso()),
        )
        _clear_throttle(connection, throttle)
        connection.commit()
        body = _public_status_payload("pending")
        body["receipt"] = receipt
        body["follow_code"] = receipt
        return body
    finally:
        connection.close()


@router.get("/api/accounts/status")
def account_status(receipt: str = Query(default="")):
    token = str(receipt or "").strip()
    connection = connect()
    try:
        row = connection.execute(
            """
            SELECT u.account_status
            FROM account_registration_requests r
            JOIN users u ON u.national_id = r.account_key
            WHERE r.receipt = ?
            LIMIT 1
            """,
            (token,),
        ).fetchone()
    finally:
        connection.close()
    if not row:
        return _public_status_payload("pending") | {"status": "unknown", "status_ar": "غير متاح"}
    return _public_status_payload(str(row[0] or "pending"))


def _activation_ok(row: sqlite3.Row, code: str) -> bool:
    digest = str(row["activation_hash"] or "")
    if not digest or not code:
        return False
    if hash_activation(code) != digest:
        return False
    expires = _parse_iso(str(row["activation_expires_at"] or ""))
    if expires is None or expires <= _now():
        return False
    return True


@router.post("/api/accounts/activate")
def activate_account(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    attach_host_gates()
    reject_public_identity(payload)
    login_id = str(payload.get("login_id") or payload.get("official_email") or payload.get("handle") or "").strip()
    code = western_digits(payload.get("activation_code") or payload.get("code") or "").strip().upper()
    if not login_id or not code:
        raise HTTPException(status_code=400, detail=BAD_LOGIN)
    connection = connect()
    throttle = _client_key(request) + ":act:" + hashlib.sha256(login_id.lower().encode("utf-8")).hexdigest()[:16]
    try:
        _guard_throttle(connection, throttle)
        row = _user_by_login(connection, login_id)
        if row is None or str(row["account_status"] or "") == "pending":
            _fail_throttle(connection, throttle)
            connection.commit()
            if row is not None and str(row["account_status"] or "") == "pending":
                raise HTTPException(status_code=403, detail=PENDING_BLOCK)
            raise HTTPException(status_code=401, detail=BAD_LOGIN)
        if str(row["account_status"] or "") in {"rejected", "revoked"}:
            raise HTTPException(status_code=403, detail=PENDING_BLOCK)
        if not _activation_ok(row, code):
            _fail_throttle(connection, throttle)
            connection.commit()
            raise HTTPException(status_code=401, detail=BAD_LOGIN)
        identity = str(row["national_id"] or "")
        connection.execute(
            "UPDATE users SET is_active = 1, must_set_password = 1 WHERE national_id = ?",
            (identity,),
        )
        token = _mint_opaque_session(connection, identity, limited=1)
        _clear_throttle(connection, throttle)
        connection.commit()
        body = {
            "ok": True,
            "token": token,
            "must_change_password": True,
            "must_set_password": True,
            "id": identity,
            "role": str(row["role"] or "منسوب"),
            "roles": [str(row["role"] or "منسوب")],
            "name": "",
        }
        return _with_host_session_cookie(request, body)
    finally:
        connection.close()


@router.post("/api/accounts/login")
def login_account(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    from .access import verify_password

    attach_host_gates()
    login_id = str(payload.get("login_id") or payload.get("official_email") or payload.get("handle") or "").strip()
    password = str(payload.get("password") or "")
    code = western_digits(payload.get("activation_code") or payload.get("code") or "").strip().upper()
    reject_public_identity(_login_scan_payload(payload if isinstance(payload, dict) else {}))
    if code and not password:
        return activate_account(request, {"login_id": login_id, "activation_code": code})
    if not login_id or not password:
        raise HTTPException(status_code=400, detail=BAD_LOGIN)
    bound = _transitional_or_bound_login(login_id, password)
    if bound is not None:
        return _with_host_session_cookie(request, bound)
    connection = connect()
    throttle = _client_key(request) + ":login:" + hashlib.sha256(login_id.lower().encode("utf-8")).hexdigest()[:16]
    try:
        _guard_throttle(connection, throttle)
        row = _user_by_login(connection, login_id)
        if row is None:
            _fail_throttle(connection, throttle)
            connection.commit()
            raise HTTPException(status_code=401, detail=BAD_LOGIN)
        status = str(row["account_status"] or "").strip()
        if status == "pending":
            raise HTTPException(status_code=403, detail=PENDING_BLOCK)
        if status in {"rejected", "revoked"}:
            raise HTTPException(status_code=403, detail=PENDING_BLOCK)
        if int(row["must_set_password"] or 0) == 1 or status == "approved":
            raise HTTPException(
                status_code=403,
                detail="أول دخول يكون برمز التفعيل ثم تعيين كلمة مرور خاصة.",
            )
        if int(row["is_active"] or 0) != 1:
            raise HTTPException(status_code=403, detail=PENDING_BLOCK)
        stored = str(row["password_hash"] or "")
        if not stored or not verify_password(password, stored):
            _fail_throttle(connection, throttle)
            connection.commit()
            raise HTTPException(status_code=401, detail=BAD_LOGIN)
        identity = str(row["national_id"] or "")
        token = _mint_opaque_session(connection, identity, limited=0)
        _clear_throttle(connection, throttle)
        connection.commit()
        body = {
            "ok": True,
            "token": token,
            "must_change_password": False,
            "must_set_password": False,
            "id": identity,
            "role": str(row["role"] or "منسوب"),
            "roles": [str(row["role"] or "منسوب")],
            "name": "",
        }
        return _with_host_session_cookie(request, body)
    finally:
        connection.close()


@router.post("/api/accounts/password")
def set_own_password(
    request: Request,
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    from .access import hash_password, verify_password

    user = _require_user(x_session_token)
    identity = str(user.get("id") or "")
    new_password = str(payload.get("password") or payload.get("new_password") or "")
    confirm = str(payload.get("confirm") or payload.get("password_confirm") or new_password)
    current = str(payload.get("current_password") or payload.get("activation_code") or "")
    if new_password != confirm:
        raise HTTPException(status_code=400, detail="كلمتا المرور غير متطابقتين")
    if len(new_password) < 8:
        raise HTTPException(status_code=400, detail="كلمة المرور لا تقل عن ٨ أحرف")
    connection = connect()
    try:
        row = connection.execute(
            "SELECT * FROM users WHERE national_id = ? LIMIT 1",
            (identity,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="الحساب غير موجود")
        email, _kind = _login_id_of(row)
        handle = str(row["login_handle"] or "").strip()
        if _password_equals_login(new_password, email, handle):
            raise HTTPException(status_code=400, detail=PASSWORD_EQ_LOGIN)
        status = str(row["account_status"] or "")
        if status == "pending":
            raise HTTPException(status_code=403, detail=PENDING_BLOCK)
        current_ok = False
        if current and _activation_ok(row, western_digits(current).strip().upper()):
            current_ok = True
        stored = str(row["password_hash"] or "")
        if stored and current and verify_password(current, stored):
            current_ok = True
        if not current_ok:
            raise HTTPException(status_code=400, detail="رمز التفعيل أو كلمة المرور الحالية غير صحيحة")
        if current and _secrets_equal(new_password, current):
            raise HTTPException(status_code=400, detail="كلمة المرور الجديدة يجب أن تختلف عن الحالية")
        connection.execute(
            """
            UPDATE users
            SET password_hash = ?, must_set_password = 0, is_active = 1,
                account_status = 'active', activation_hash = '', activation_expires_at = '',
                failed_attempts = 0, locked_until = ''
            WHERE national_id = ?
            """,
            (hash_password(new_password), identity),
        )
        try:
            connection.execute("DELETE FROM auth_sessions WHERE token = ?", (str(x_session_token or "").strip(),))
        except sqlite3.OperationalError:
            pass
        token = _mint_opaque_session(connection, identity, limited=0)
        connection.commit()
        body = {
            "ok": True,
            "token": token,
            "must_change_password": False,
            "must_set_password": False,
            "id": identity,
            "role": str(row["role"] or "منسوب"),
            "roles": [str(row["role"] or "منسوب")],
            "name": "",
        }
        return _with_host_session_cookie(request, body)
    finally:
        connection.close()


def _secrets_equal(left: str, right: str) -> bool:
    a = str(left or "")
    b = str(right or "")
    if len(a) != len(b):
        return False
    return secrets.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _admin_code_payload(code: str, status: str) -> dict[str, Any]:
    body = _public_status_payload(status)
    body["activation_code"] = code
    body["activation_ttl_hours"] = CODE_TTL_HOURS
    body["activation_ttl_hours_ar"] = to_eastern(CODE_TTL_HOURS)
    body.update(MISSING_SEND)
    return body


@router.post("/api/accounts/admin/approve")
def admin_approve(payload: dict[str, Any] = Body(default_factory=dict), x_session_token: str = Header(default="")):
    _require_principal(x_session_token)
    reject_public_identity(payload)
    receipt = str(payload.get("receipt") or "").strip()
    account_key = str(payload.get("account_key") or payload.get("national_id") or "").strip()
    connection = connect()
    try:
        if receipt:
            found = connection.execute(
                "SELECT account_key FROM account_registration_requests WHERE receipt = ?",
                (receipt,),
            ).fetchone()
            if not found:
                raise HTTPException(status_code=404, detail="الطلب غير موجود")
            account_key = str(found[0])
        if not account_key:
            raise HTTPException(status_code=400, detail="معرّف الحساب مطلوب")
        row = connection.execute(
            "SELECT * FROM users WHERE national_id = ? LIMIT 1",
            (account_key,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="الحساب غير موجود")
        if str(row["account_status"] or "") not in {"pending", "approved"}:
            raise HTTPException(status_code=409, detail="لا يمكن اعتماد هذا الحساب الآن")
        connection.execute(
            "UPDATE users SET account_status = 'approved', is_active = 0, must_set_password = 1 WHERE national_id = ?",
            (account_key,),
        )
        code = _issue_activation(connection, account_key)
        connection.commit()
        return _admin_code_payload(code, "approved")
    finally:
        connection.close()


@router.post("/api/accounts/admin/reject")
def admin_reject(payload: dict[str, Any] = Body(default_factory=dict), x_session_token: str = Header(default="")):
    _require_principal(x_session_token)
    reject_public_identity(payload)
    account_key = str(payload.get("account_key") or payload.get("national_id") or "").strip()
    receipt = str(payload.get("receipt") or "").strip()
    connection = connect()
    try:
        if receipt and not account_key:
            found = connection.execute(
                "SELECT account_key FROM account_registration_requests WHERE receipt = ?",
                (receipt,),
            ).fetchone()
            if found:
                account_key = str(found[0])
        if not account_key:
            raise HTTPException(status_code=400, detail="معرّف الحساب مطلوب")
        connection.execute(
            "UPDATE users SET account_status = 'rejected', is_active = 0 WHERE national_id = ?",
            (account_key,),
        )
        connection.commit()
        return _public_status_payload("rejected")
    finally:
        connection.close()


@router.post("/api/accounts/admin/manual")
def admin_manual_add(payload: dict[str, Any] = Body(default_factory=dict), x_session_token: str = Header(default="")):
    _require_principal(x_session_token)
    reject_public_identity(payload)
    handle = _clean_handle(payload.get("handle") or payload.get("login_handle"), required=True)
    role = _clean_role(payload.get("role"))
    connection = connect()
    try:
        taken = _user_by_login(connection, handle)
        if taken:
            raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
        account_key = _insert_user(
            connection,
            email="",
            handle=handle,
            role=role,
            status="approved",
            consent_at=_iso(),
            is_active=0,
        )
        code = _issue_activation(connection, account_key)
        connection.commit()
        body = _admin_code_payload(code, "approved")
        body["login_kind"] = "handle"
        body["account_key"] = account_key
        return body
    finally:
        connection.close()


@router.post("/api/accounts/admin/activation")
def admin_issue_activation(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    _require_principal(x_session_token)
    reject_public_identity(payload)
    account_key = str(payload.get("account_key") or payload.get("national_id") or "").strip()
    login_id = str(payload.get("login_id") or "").strip()
    connection = connect()
    try:
        row = None
        if account_key:
            row = connection.execute(
                "SELECT * FROM users WHERE national_id = ? LIMIT 1",
                (account_key,),
            ).fetchone()
        if row is None and login_id:
            row = _user_by_login(connection, login_id)
        if row is None:
            raise HTTPException(status_code=404, detail="الحساب غير موجود")
        if str(row["account_status"] or "") == "pending":
            raise HTTPException(status_code=403, detail=PENDING_BLOCK)
        identity = str(row["national_id"] or "")
        connection.execute(
            "UPDATE users SET account_status = 'approved', is_active = 0, must_set_password = 1 WHERE national_id = ?",
            (identity,),
        )
        code = _issue_activation(connection, identity)
        connection.commit()
        return _admin_code_payload(code, "approved")
    finally:
        connection.close()


ANON_PATHS = (
    "/api/accounts/register",
    "/api/accounts/login",
    "/api/accounts/activate",
    "/api/accounts/status",
    "/api/portal/register/options",
    "/api/portal/register/student",
    "/api/portal/register/teacher",
    "/api/portal/register/guardian",
    "/api/portal/register/status",
    "/api/portal/register/activate",
)
LIMITED_PASSWORD_PATH = "/api/accounts/password"
PUBLIC_HTML_PATHS = ("/portal-register.html",)


def _with_host_session_cookie(request: Request | None, body: dict[str, Any]) -> dict[str, Any] | JSONResponse:
    """يربط كعكة الجلسة بمساعد المضيف إن وُجد — بلا استيراد app.py."""
    token = str((body or {}).get("token") or "").strip()
    if request is None or not token:
        return body
    import sys

    host = sys.modules.get("Core_Engine.app")
    attach = getattr(host, "_attach_session_cookie", None) if host is not None else None
    if not callable(attach):
        return body
    response = JSONResponse(body)
    attach(response, request, token)
    return response


def attach_host_gates() -> None:
    """يفتح مسارات الحساب الطوعي على المضيف دون تعديل app.py."""
    import sys

    host = sys.modules.get("Core_Engine.app")
    if host is None:
        return
    anon = getattr(host, "_API_ANON_OPEN", None)
    if isinstance(anon, set):
        anon.update(ANON_PATHS)
    password_open = getattr(host, "_PASSWORD_OPEN", None)
    if isinstance(password_open, set):
        password_open.add(LIMITED_PASSWORD_PATH)
    public_html = getattr(host, "_PUBLIC_STATIC_EXACT", None)
    if isinstance(public_html, set):
        public_html.update(PUBLIC_HTML_PATHS)


attach_host_gates()


def public_payload_is_clean(payload: dict[str, Any]) -> bool:
    blob = json.dumps(payload, ensure_ascii=False)
    if EMAIL_RE.search(blob):
        return False
    if NID_RE.search(western_digits(blob)):
        return False
    for key in ("name", "display_name", "official_email", "email", "national_id"):
        if key in payload and payload.get(key):
            return False
    return True
