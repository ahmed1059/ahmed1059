# تسجيل ذاتي للمعلم والطالب باعتماد المدير — وحدة معزولة.
# لا تُحمَّل من app.py في هذا الفرع. الاختبار يركّب الراوتر على تطبيق مستقل.
# لا تفتح School_Data/school_1059.db ولا تكتب صفوف noor_* ولا جلسات قبل approved.
from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

router = APIRouter(tags=["portal-registration"])

EASTERN = "٠١٢٣٤٥٦٧٨٩"
WESTERN = "0123456789"
_DIGIT_TRANS = str.maketrans(EASTERN + "۰۱۲۳۴۵۶۷۸۹", WESTERN + WESTERN)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PACKAGED_DB = (_PROJECT_ROOT / "School_Data" / "school_1059.db").resolve()
_CANVAS = _PROJECT_ROOT / "Print_Canvas"

CODE_TTL_MINUTES = 30
CODE_TTL_CAP = 120
MAX_ATTEMPTS = 5
LOCK_MINUTES = 15
HANDLE_MAX = 40
RECEIPT_PREFIX = "reg_"
CODE_PREFIX = "join-v1|"
THROTTLE_PREFIX = "thr-v1|"
ACTOR_PREFIX = "actor-v1|"

STATUSES = (
    "pending_guardian",
    "pending_admin",
    "approved",
    "rejected",
    "revoked",
)
STATUS_AR = {
    "pending_guardian": "بانتظار تأكيد ولي الأمر",
    "pending_admin": "بانتظار اعتماد المدير",
    "approved": "معتمد",
    "rejected": "مرفوض",
    "revoked": "مُبطَل",
    "unknown": "غير متاح",
}
ROLES = ("student", "teacher", "guardian")
ROLE_AR = {"student": "طالب", "teacher": "معلم", "guardian": "ولي أمر"}

FORBIDDEN_KEYS = frozenset(
    {
        "name",
        "display_name",
        "student_name",
        "teacher_name",
        "full_name",
        "first_name",
        "last_name",
        "الاسم",
        "اسم",
        "اسم_الطالب",
        "email",
        "e_mail",
        "mail",
        "ministry_email",
        "البريد",
        "mobile",
        "phone",
        "telephone",
        "guardian_phone",
        "الجوال",
        "الهاتف",
        "national_id",
        "student_nid",
        "staff_nid",
        "nid",
        "identity",
        "الهوية",
        "رقم_الهوية",
        "السجل_المدني",
    }
)
NID_RE = re.compile(r"(?<!\d)\d{10}(?!\d)")
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
MOBILE_RE = re.compile(r"(?<!\d)(?:\+?9665\d{8}|05\d{8}|5\d{8})(?!\d)")
PII_REJECT = "رُفضت الحمولة لأنها تحتوي هوية أو اسمًا أو بريدًا أو جوالًا."
UNAPPROVED = "الطلب غير معتمد."
EXPIRED_CODE = "انتهت صلاحية رمز الانضمام."
BAD_CODE = "رمز الانضمام غير صالح."
LOCKED = "محاولات كثيرة. انتظر ثم أعد المحاولة."

SCHEMA = """
CREATE TABLE IF NOT EXISTS portal_join_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    code_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    max_uses INTEGER NOT NULL DEFAULT 1,
    use_count INTEGER NOT NULL DEFAULT 0,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    creator_hash TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_portal_join_codes_role ON portal_join_codes(role, expires_at);

CREATE TABLE IF NOT EXISTS portal_registration_requests (
    receipt TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    handle TEXT NOT NULL DEFAULT '',
    grade_label TEXT NOT NULL DEFAULT '',
    join_code_id INTEGER,
    guardian_confirmed_at TEXT NOT NULL DEFAULT '',
    reviewed_at TEXT NOT NULL DEFAULT '',
    reviewer_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_portal_reg_status ON portal_registration_requests(status, kind);

CREATE TABLE IF NOT EXISTS portal_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    actor_hash TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_portal_audit_receipt ON portal_audit_log(receipt, id);

CREATE TABLE IF NOT EXISTS portal_register_throttle (
    throttle_key TEXT PRIMARY KEY,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS portal_audit_log_no_update
BEFORE UPDATE ON portal_audit_log
BEGIN
    SELECT RAISE(ABORT, 'append-only');
END;
CREATE TRIGGER IF NOT EXISTS portal_audit_log_no_delete
BEFORE DELETE ON portal_audit_log
BEGIN
    SELECT RAISE(ABORT, 'append-only');
END;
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


def _hash_text(prefix: str, value: str) -> str:
    raw = prefix + western_digits(value).strip()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_join_code(code: str) -> str:
    return _hash_text(CODE_PREFIX, western_digits(code).strip().upper())


def hash_actor(value: str) -> str:
    return _hash_text(ACTOR_PREFIX, value)[:32]


def _db_path() -> Path:
    raw = (os.environ.get("PORTAL_REGISTRATION_DB") or os.environ.get("DATABASE_PATH") or "").strip()
    if not raw:
        return Path(tempfile.gettempdir()) / "portal_registration_isolated.db"
    path = Path(raw)
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    try:
        resolved = path.resolve()
    except OSError as error:
        raise RuntimeError("مسار قاعدة التسجيل غير صالح") from error
    if resolved == _PACKAGED_DB or resolved.name == "school_1059.db":
        raise RuntimeError("وحدة التسجيل ترفض School_Data/school_1059.db")
    return resolved


def connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    ensure_tables(connection)
    return connection


def ensure_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)


def _norm_key(key: Any) -> str:
    return str(key or "").strip().lower().replace("-", "_").replace(" ", "_")


def payload_has_pii(payload: Any) -> bool:
    stack: list[Any] = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if _norm_key(key) in FORBIDDEN_KEYS:
                    return True
                stack.append(value)
        elif isinstance(node, (list, tuple)):
            stack.extend(node)
        elif isinstance(node, str):
            text = western_digits(node).strip()
            if not text:
                continue
            if EMAIL_RE.search(text) or "@" in text:
                return True
            compact = re.sub(r"[\s\-()]", "", text)
            if MOBILE_RE.search(compact) or NID_RE.search(compact):
                return True
    return False


def reject_public_pii(payload: Any) -> None:
    if payload_has_pii(payload):
        raise HTTPException(status_code=400, detail=PII_REJECT)


def _clean_handle(value: Any) -> str:
    handle = " ".join(str(value or "").strip().split())
    if not handle:
        raise HTTPException(status_code=400, detail="اللقب الظاهر مطلوب.")
    if len(handle) > HANDLE_MAX:
        raise HTTPException(status_code=400, detail="اللقب الظاهر أطول من المسموح.")
    digits = western_digits(handle)
    compact = re.sub(r"\D", "", digits)
    if len(compact) >= 10:
        raise HTTPException(status_code=400, detail=PII_REJECT)
    return handle


def _clean_label(value: Any) -> str:
    label = " ".join(str(value or "").strip().split())
    if len(label) > HANDLE_MAX:
        raise HTTPException(status_code=400, detail="الوسم أطول من المسموح.")
    compact = re.sub(r"\D", "", western_digits(label))
    if len(compact) >= 10:
        raise HTTPException(status_code=400, detail=PII_REJECT)
    return label


def _new_receipt() -> str:
    return RECEIPT_PREFIX + secrets.token_urlsafe(24)


def _new_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


def _client_key(request: Request | None) -> str:
    host = ""
    if request is not None and request.client is not None:
        host = str(request.client.host or "")
    return _hash_text(THROTTLE_PREFIX, host or "unknown")


def _audit(
    connection: sqlite3.Connection,
    *,
    receipt: str,
    action: str,
    actor_kind: str,
    actor_hash: str = "",
    detail: dict[str, Any] | None = None,
) -> None:
    import json

    connection.execute(
        """
        INSERT INTO portal_audit_log(receipt, action, actor_kind, actor_hash, detail_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            str(receipt or ""),
            str(action or "").strip(),
            str(actor_kind or "").strip(),
            str(actor_hash or ""),
            json.dumps(detail or {}, ensure_ascii=False, separators=(",", ":")),
            _iso(),
        ),
    )


def _throttle_row(connection: sqlite3.Connection, key: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT throttle_key, failed_attempts, locked_until FROM portal_register_throttle WHERE throttle_key = ?",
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
        INSERT INTO portal_register_throttle(throttle_key, failed_attempts, locked_until, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(throttle_key) DO UPDATE SET
            failed_attempts = excluded.failed_attempts,
            locked_until = excluded.locked_until,
            updated_at = excluded.updated_at
        """,
        (key, attempts, locked, _iso(now)),
    )


def _clear_throttle(connection: sqlite3.Connection, key: str) -> None:
    connection.execute("DELETE FROM portal_register_throttle WHERE throttle_key = ?", (key,))


def _require_admin(x_session_token: str) -> dict[str, str]:
    token = str(x_session_token or "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="لا جلسة")
    connection = connect()
    try:
        try:
            row = connection.execute(
                """
                SELECT u.national_id, u.role
                FROM auth_sessions s
                JOIN users u ON u.national_id = s.national_id
                WHERE s.token = ? AND COALESCE(u.is_active, 1) = 1
                LIMIT 1
                """,
                (token,),
            ).fetchone()
        except sqlite3.Error:
            row = None
    finally:
        connection.close()
    if not row:
        raise HTTPException(status_code=401, detail="لا جلسة")
    role = str(row["role"] or "")
    if not role.startswith("مدير"):
        raise HTTPException(status_code=403, detail="هذا الإجراء للمدير")
    return {"actor_hash": hash_actor(str(row["national_id"] or "")), "role": role}


def _public_status(status: str, kind: str = "") -> dict[str, Any]:
    key = status if status in STATUSES else "unknown"
    return {
        "ok": True,
        "status": key,
        "status_ar": STATUS_AR[key],
        "kind": kind if key != "unknown" else "",
        "kind_ar": ROLE_AR.get(kind, "") if key != "unknown" else "",
    }


def _load_request(connection: sqlite3.Connection, receipt: str) -> sqlite3.Row | None:
    token = str(receipt or "").strip()
    if not token.startswith(RECEIPT_PREFIX):
        return None
    return connection.execute(
        """
        SELECT receipt, kind, status, handle, grade_label, join_code_id,
               guardian_confirmed_at, reviewed_at, created_at, updated_at
        FROM portal_registration_requests WHERE receipt = ? LIMIT 1
        """,
        (token,),
    ).fetchone()


def _consume_code(connection: sqlite3.Connection, code: str, role: str) -> int:
    digest = hash_join_code(code)
    row = connection.execute(
        """
        SELECT id, role, expires_at, max_uses, use_count, revoked
        FROM portal_join_codes WHERE code_hash = ? LIMIT 1
        """,
        (digest,),
    ).fetchone()
    if not row or str(row["role"] or "") != role:
        raise HTTPException(status_code=400, detail=BAD_CODE)
    if int(row["revoked"] or 0):
        raise HTTPException(status_code=400, detail=BAD_CODE)
    expires = _parse_iso(str(row["expires_at"] or ""))
    if expires is None or expires <= _now():
        raise HTTPException(status_code=400, detail=EXPIRED_CODE)
    if int(row["use_count"] or 0) >= int(row["max_uses"] or 0):
        raise HTTPException(status_code=400, detail=BAD_CODE)
    connection.execute(
        "UPDATE portal_join_codes SET use_count = use_count + 1 WHERE id = ?",
        (int(row["id"]),),
    )
    return int(row["id"])


def _insert_request(
    connection: sqlite3.Connection,
    *,
    kind: str,
    status: str,
    handle: str,
    grade_label: str,
    join_code_id: int,
) -> str:
    receipt = _new_receipt()
    now = _iso()
    connection.execute(
        """
        INSERT INTO portal_registration_requests(
            receipt, kind, status, handle, grade_label, join_code_id,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (receipt, kind, status, handle, grade_label, join_code_id, now, now),
    )
    return receipt


def _count_table(connection: sqlite3.Connection, name: str) -> int:
    try:
        row = connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0] if row else 0)


def _assert_no_directory_or_session(connection: sqlite3.Connection) -> None:
    for name in ("noor_students", "noor_staff", "portal_sessions"):
        if _count_table(connection, name):
            raise HTTPException(status_code=409, detail="رُفضت الكتابة على سجل الدليل أو الجلسات.")


def _register(
    request: Request,
    payload: dict[str, Any],
    *,
    kind: str,
    code_role: str,
    status: str,
    label_key: str,
) -> dict[str, Any]:
    reject_public_pii(payload)
    join_code = western_digits(payload.get("join_code") or "").strip().upper()
    handle = _clean_handle(payload.get("handle"))
    grade_label = _clean_label(payload.get(label_key) or payload.get("grade_label") or "")
    if not join_code:
        raise HTTPException(status_code=400, detail="رمز الانضمام مطلوب.")
    connection = connect()
    throttle = _client_key(request)
    try:
        _guard_throttle(connection, throttle)
        try:
            code_id = _consume_code(connection, join_code, code_role)
        except HTTPException as error:
            if error.status_code == 400:
                _fail_throttle(connection, throttle)
                connection.commit()
            raise
        _clear_throttle(connection, throttle)
        _assert_no_directory_or_session(connection)
        receipt = _insert_request(
            connection,
            kind=kind,
            status=status,
            handle=handle,
            grade_label=grade_label,
            join_code_id=code_id,
        )
        _audit(
            connection,
            receipt=receipt,
            action="request",
            actor_kind="public",
            detail={"kind": kind, "status": status},
        )
        connection.commit()
    finally:
        connection.close()
    body = _public_status(status, kind)
    body["receipt"] = receipt
    return body


@router.post("/api/portal/register/student")
def register_student(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    return _register(
        request,
        payload,
        kind="student",
        code_role="student",
        status="pending_guardian",
        label_key="grade_label",
    )


@router.post("/api/portal/register/teacher")
def register_teacher(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    return _register(
        request,
        payload,
        kind="teacher",
        code_role="teacher",
        status="pending_admin",
        label_key="specialty_label",
    )


@router.post("/api/portal/register/guardian")
def confirm_guardian(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    reject_public_pii(payload)
    receipt = str(payload.get("receipt") or "").strip()
    join_code = western_digits(payload.get("join_code") or "").strip().upper()
    if not receipt or not join_code:
        raise HTTPException(status_code=400, detail="الإيصال ورمز ولي الأمر مطلوبان.")
    connection = connect()
    throttle = _client_key(request)
    try:
        _guard_throttle(connection, throttle)
        row = _load_request(connection, receipt)
        if not row or str(row["kind"] or "") != "student":
            _fail_throttle(connection, throttle)
            connection.commit()
            raise HTTPException(status_code=400, detail=BAD_CODE)
        if str(row["status"] or "") != "pending_guardian":
            raise HTTPException(status_code=409, detail="الطلب ليس بانتظار ولي الأمر.")
        try:
            _consume_code(connection, join_code, "guardian")
        except HTTPException as error:
            if error.status_code == 400:
                _fail_throttle(connection, throttle)
                connection.commit()
            raise
        _clear_throttle(connection, throttle)
        now = _iso()
        connection.execute(
            """
            UPDATE portal_registration_requests
            SET status = 'pending_admin', guardian_confirmed_at = ?, updated_at = ?
            WHERE receipt = ?
            """,
            (now, now, receipt),
        )
        _audit(
            connection,
            receipt=receipt,
            action="guardian_confirm",
            actor_kind="guardian",
            detail={"kind": "student", "status": "pending_admin"},
        )
        connection.commit()
    finally:
        connection.close()
    body = _public_status("pending_admin", "student")
    body["receipt"] = receipt
    return body


@router.get("/api/portal/register/status")
def register_status(receipt: str = ""):
    token = str(receipt or "").strip()
    connection = connect()
    try:
        row = _load_request(connection, token)
    finally:
        connection.close()
    if not row:
        return JSONResponse(_public_status("unknown"))
    return JSONResponse(_public_status(str(row["status"] or ""), str(row["kind"] or "")))


@router.post("/api/portal/register/activate")
def activate_request(payload: dict[str, Any] = Body(default_factory=dict)):
    reject_public_pii(payload)
    receipt = str(payload.get("receipt") or "").strip()
    connection = connect()
    try:
        row = _load_request(connection, receipt)
        status = str(row["status"] or "") if row else "unknown"
        kind = str(row["kind"] or "") if row else ""
        if status != "approved":
            _audit(
                connection,
                receipt=receipt if row else "",
                action="activate_denied",
                actor_kind="public",
                detail={"status": status if row else "unknown"},
            )
            connection.commit()
            raise HTTPException(status_code=403, detail=UNAPPROVED)
        _assert_no_directory_or_session(connection)
        _audit(
            connection,
            receipt=receipt,
            action="activate_ok",
            actor_kind="public",
            detail={"kind": kind, "status": "approved"},
        )
        connection.commit()
    finally:
        connection.close()
    return {"ok": True, "activated": True, "session": False}


def _admin_mutate(receipt: str, *, action: str, from_status: tuple[str, ...], to_status: str, admin: dict[str, str]):
    token = str(receipt or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="الإيصال مطلوب.")
    connection = connect()
    try:
        row = _load_request(connection, token)
        if not row:
            raise HTTPException(status_code=404, detail="الطلب غير موجود.")
        current = str(row["status"] or "")
        kind = str(row["kind"] or "")
        if current not in from_status:
            raise HTTPException(status_code=409, detail="حالة الطلب لا تسمح بهذا الإجراء.")
        now = _iso()
        connection.execute(
            """
            UPDATE portal_registration_requests
            SET status = ?, reviewed_at = ?, reviewer_hash = ?, updated_at = ?
            WHERE receipt = ?
            """,
            (to_status, now, admin["actor_hash"], now, token),
        )
        _audit(
            connection,
            receipt=token,
            action=action,
            actor_kind="admin",
            actor_hash=admin["actor_hash"],
            detail={"kind": kind, "from": current, "to": to_status},
        )
        connection.commit()
    finally:
        connection.close()
    return _public_status(to_status, kind)


@router.post("/api/portal/register/admin/codes")
def issue_join_code(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    admin = _require_admin(x_session_token)
    reject_public_pii(payload)
    role = str(payload.get("role") or "").strip()
    if role not in ROLES:
        raise HTTPException(status_code=400, detail="دور الرمز غير مسموح.")
    try:
        ttl = int(western_digits(payload.get("ttl_minutes") or CODE_TTL_MINUTES))
    except (TypeError, ValueError):
        ttl = CODE_TTL_MINUTES
    ttl = max(5, min(CODE_TTL_CAP, ttl))
    try:
        max_uses = int(western_digits(payload.get("max_uses") or 1))
    except (TypeError, ValueError):
        max_uses = 1
    max_uses = max(1, min(20, max_uses))
    plaintext = _new_code()
    digest = hash_join_code(plaintext)
    expires = _now() + timedelta(minutes=ttl)
    connection = connect()
    try:
        cursor = connection.execute(
            """
            INSERT INTO portal_join_codes(
                role, code_hash, expires_at, max_uses, use_count, revoked, created_at, creator_hash
            ) VALUES (?, ?, ?, ?, 0, 0, ?, ?)
            """,
            (role, digest, _iso(expires), max_uses, _iso(), admin["actor_hash"]),
        )
        _audit(
            connection,
            receipt="",
            action="code_issue",
            actor_kind="admin",
            actor_hash=admin["actor_hash"],
            detail={"role": role, "code_id": int(cursor.lastrowid or 0), "ttl_minutes": ttl},
        )
        connection.commit()
        code_id = int(cursor.lastrowid or 0)
    finally:
        connection.close()
    stored = connect()
    try:
        row = stored.execute("SELECT code_hash FROM portal_join_codes WHERE id = ?", (code_id,)).fetchone()
        if row and str(row["code_hash"] or "") == plaintext:
            raise HTTPException(status_code=500, detail="رُفض تخزين سر نصي.")
    finally:
        stored.close()
    return {
        "ok": True,
        "role": role,
        "role_ar": ROLE_AR[role],
        "code": plaintext,
        "expires_at": _iso(expires),
        "expires_at_ar": to_eastern(_iso(expires)),
        "ttl_minutes": ttl,
        "ttl_minutes_ar": to_eastern(ttl),
        "max_uses": max_uses,
        "max_uses_ar": to_eastern(max_uses),
    }


@router.get("/api/portal/register/admin/requests")
def list_requests(x_session_token: str = Header(default="")):
    _require_admin(x_session_token)
    connection = connect()
    try:
        rows = connection.execute(
            """
            SELECT receipt, kind, status, handle, grade_label, created_at, updated_at
            FROM portal_registration_requests
            ORDER BY created_at DESC
            LIMIT 200
            """
        ).fetchall()
    finally:
        connection.close()
    items = []
    for row in rows:
        items.append(
            {
                "receipt": str(row["receipt"] or ""),
                "kind": str(row["kind"] or ""),
                "kind_ar": ROLE_AR.get(str(row["kind"] or ""), ""),
                "status": str(row["status"] or ""),
                "status_ar": STATUS_AR.get(str(row["status"] or ""), STATUS_AR["unknown"]),
                "handle": str(row["handle"] or ""),
                "grade_label": str(row["grade_label"] or ""),
                "created_at": str(row["created_at"] or ""),
                "created_at_ar": to_eastern(row["created_at"] or ""),
            }
        )
    return {"ok": True, "count": len(items), "count_ar": to_eastern(len(items)), "items": items}


@router.post("/api/portal/register/admin/approve")
def approve_request(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    admin = _require_admin(x_session_token)
    reject_public_pii(payload)
    return _admin_mutate(
        str(payload.get("receipt") or ""),
        action="approve",
        from_status=("pending_admin",),
        to_status="approved",
        admin=admin,
    )


@router.post("/api/portal/register/admin/reject")
def reject_request(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    admin = _require_admin(x_session_token)
    reject_public_pii(payload)
    return _admin_mutate(
        str(payload.get("receipt") or ""),
        action="reject",
        from_status=("pending_guardian", "pending_admin"),
        to_status="rejected",
        admin=admin,
    )


@router.post("/api/portal/register/admin/revoke")
def revoke_request(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    admin = _require_admin(x_session_token)
    reject_public_pii(payload)
    return _admin_mutate(
        str(payload.get("receipt") or ""),
        action="revoke",
        from_status=("approved",),
        to_status="revoked",
        admin=admin,
    )


def isolated_app():
    """تطبيق مستقل للاختبار والتحميل دون Core_Engine.app."""
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles

    app = FastAPI(title="portal-registration-isolated")
    app.include_router(router)

    def _page(name: str) -> HTMLResponse:
        path = _CANVAS / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="not found")
        return HTMLResponse(path.read_text(encoding="utf-8"))

    @app.get("/portal-register.html")
    def register_page():
        return _page("portal-register.html")

    @app.get("/portal-register-admin.html")
    def admin_page():
        return _page("portal-register-admin.html")

    css_dir = _CANVAS / "css"
    js_dir = _CANVAS / "js"
    fonts_dir = _CANVAS / "fonts"
    assets_dir = _PROJECT_ROOT / "School_Data" / "assets"
    if css_dir.is_dir():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="preg-css")
    if js_dir.is_dir():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="preg-js")
    if fonts_dir.is_dir():
        app.mount("/fonts", StaticFiles(directory=str(fonts_dir)), name="preg-fonts")
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="preg-assets")

    return app
