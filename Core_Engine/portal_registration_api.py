# تسجيل ذاتي للمعلم والطالب باعتماد المدير — وحدة معزولة.
# تُحمَّل من قائمة الراوترات في app.py دون أي تعديل آخر هناك.
# لا تفتح School_Data/school_1059.db ولا تكتب صفوف noor_* ولا جلسات ولا مقاعد لجان قبل approved.
from __future__ import annotations

import hashlib
import hmac
import json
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
SHARED_ROLES = ("student", "teacher")
SHARED_ENV = {
    "student": "PORTAL_JOIN_CODE_STUDENT",
    "teacher": "PORTAL_JOIN_CODE_TEACHER",
}
SHARED_MIN = 4
SHARED_MAX = 16
SHARED_CODE_RE = re.compile(r"^[A-Z0-9\-]+$")

# صفوف مغلقة من هيكل المدرسة في المستودع (students-registry + زيارات 1–4). بلا اختراع طلاب.
GRADES = ("الأول متوسط", "الثاني متوسط", "الثالث متوسط")
CLASSES = ("أ", "ب", "ج", "د")
# مواد التخصص من خيارات الحوكمة المحفوظة — ليست أسماء أشخاص.
SUBJECTS = (
    "لغتي الخالدة",
    "الرياضيات",
    "العلوم",
    "اللغة الإنجليزية",
    "الدراسات الإسلامية",
    "الاجتماعيات",
    "المهارات الرقمية",
    "التربية الفنية",
    "التربية البدنية",
    "المهارات الحياتية",
)
# مفاتيح بنك اللجان. جودة ← التحصيل لأن لا لجنة «جودة» في البنك. الكتابة إلى committee_seat مؤجلة (تتطلب هوية).
COMMITTEE_SUGGESTIONS = (
    {
        "key": "activity",
        "label": "نشاط",
        "bank_title": "لجنة النشاط الطلابي",
        "preview_label": "نشاط ← لجنة النشاط الطلابي",
    },
    {
        "key": "excellence",
        "label": "موهوبين",
        "bank_title": "لجنة التميز",
        "preview_label": "موهوبين ← لجنة التميز",
    },
    {
        "key": "guidance",
        "label": "توجيه",
        "bank_title": "لجنة التوجيه والإرشاد",
        "preview_label": "توجيه ← لجنة التوجيه والإرشاد",
    },
    {
        "key": "achievement",
        "label": "جودة",
        "bank_title": "لجنة التحصيل الدراسي",
        "preview_label": "جودة ← لجنة التحصيل الدراسي",
    },
)
COMMITTEE_KEYS = frozenset(item["key"] for item in COMMITTEE_SUGGESTIONS)
DIRECTORY_TABLES = ("noor_students", "noor_staff", "portal_sessions", "committee_seat")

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

CREATE TABLE IF NOT EXISTS portal_join_settings (
    role TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    code_plain TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    updater_hash TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS portal_registration_requests (
    receipt TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    handle TEXT NOT NULL DEFAULT '',
    grade_label TEXT NOT NULL DEFAULT '',
    class_label TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    assignment_json TEXT NOT NULL DEFAULT '{}',
    reject_reason TEXT NOT NULL DEFAULT '',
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


def normalize_join_code(code: Any) -> str:
    return western_digits(code or "").strip().upper()


def shared_code_env_name(role: str) -> str:
    return SHARED_ENV.get(str(role or "").strip(), "")


def _plain_is_simple(code: str) -> bool:
    text = normalize_join_code(code)
    if not (SHARED_MIN <= len(text) <= SHARED_MAX):
        return False
    return bool(SHARED_CODE_RE.fullmatch(text))


def _hashes_match(left: str, right: str) -> bool:
    a = str(left or "")
    b = str(right or "")
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _env_shared_plain(role: str) -> str:
    try:
        name = shared_code_env_name(role)
        if not name:
            return ""
        plain = normalize_join_code(os.environ.get(name) or "")
        return plain if _plain_is_simple(plain) else ""
    except (OSError, TypeError, ValueError, KeyError):
        return ""


def _effective_shared(connection: sqlite3.Connection, role: str) -> dict[str, str] | None:
    row = None
    try:
        row = connection.execute(
            "SELECT code_hash, code_plain FROM portal_join_settings WHERE role = ? LIMIT 1",
            (role,),
        ).fetchone()
    except sqlite3.Error:
        row = None
    if row is not None:
        plain = normalize_join_code(row["code_plain"] or "")
        digest = str(row["code_hash"] or "")
        if plain and _plain_is_simple(plain):
            digest = hash_join_code(plain)
        if digest:
            return {"plain": plain, "hash": digest, "source": "settings"}
    env_plain = _env_shared_plain(role)
    if env_plain:
        return {"plain": env_plain, "hash": hash_join_code(env_plain), "source": "env"}
    return None


def _store_shared_code(
    connection: sqlite3.Connection,
    *,
    role: str,
    plaintext: str,
    admin: dict[str, str],
) -> dict[str, str]:
    plain = normalize_join_code(plaintext)
    if not _plain_is_simple(plain):
        raise HTTPException(status_code=400, detail="رمز الانضمام المشترك غير صالح.")
    digest = hash_join_code(plain)
    now = _iso()
    connection.execute(
        """
        INSERT INTO portal_join_settings(role, code_hash, code_plain, updated_at, updater_hash)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(role) DO UPDATE SET
            code_hash = excluded.code_hash,
            code_plain = excluded.code_plain,
            updated_at = excluded.updated_at,
            updater_hash = excluded.updater_hash
        """,
        (role, digest, plain, now, admin.get("actor_hash") or ""),
    )
    _audit(
        connection,
        receipt="",
        action="shared_code_set",
        actor_kind="admin",
        actor_hash=admin.get("actor_hash") or "",
        detail={"role": role, "source": "settings"},
    )
    return {"plain": plain, "hash": digest, "source": "settings"}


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
    audit_cols = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(portal_audit_log)")
    }
    if audit_cols and "receipt" not in audit_cols:
        # جدول تدقيق المالك موجود سلفاً بلا عمود receipt — لا تُسقط الفهرس عند إصدار الرمز.
        for name, definition in (
            ("receipt", "TEXT NOT NULL DEFAULT ''"),
            ("actor_kind", "TEXT NOT NULL DEFAULT ''"),
            ("actor_hash", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in audit_cols:
                connection.execute(
                    f"ALTER TABLE portal_audit_log ADD COLUMN {name} {definition}"
                )
    connection.executescript(SCHEMA)
    columns = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(portal_registration_requests)")
    }
    extra = {
        "class_label": "TEXT NOT NULL DEFAULT ''",
        "payload_json": "TEXT NOT NULL DEFAULT '{}'",
        "assignment_json": "TEXT NOT NULL DEFAULT '{}'",
        "reject_reason": "TEXT NOT NULL DEFAULT ''",
    }
    for name, definition in extra.items():
        if name not in columns:
            connection.execute(
                f"ALTER TABLE portal_registration_requests ADD COLUMN {name} {definition}"
            )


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


def catalog_options() -> dict[str, Any]:
    return {
        "ok": True,
        "grades": list(GRADES),
        "classes": list(CLASSES),
        "subjects": list(SUBJECTS),
        "specialties": list(SUBJECTS),
        "committees": [dict(item) for item in COMMITTEE_SUGGESTIONS],
    }


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _load_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    text = str(value or "").strip()
    if not text:
        return {}
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _truthy(value: Any) -> bool:
    if value is True or value == 1:
        return True
    text = str(value or "").strip().lower()
    return text in {"1", "true", "yes", "on", "موافق", "نعم"}


def _pick_grade(value: Any) -> str:
    text = " ".join(str(value or "").strip().split())
    if text in GRADES:
        return text
    raise HTTPException(status_code=400, detail="الصف غير مسموح.")


def _pick_class(value: Any) -> str:
    text = str(value or "").strip()
    if text in CLASSES:
        return text
    raise HTTPException(status_code=400, detail="الفصل غير مسموح.")


def _pick_subject(value: Any) -> str:
    text = " ".join(str(value or "").strip().split())
    if text in SUBJECTS:
        return text
    raise HTTPException(status_code=400, detail="المادة غير مسموحة.")


def _pick_list(values: Any, picker) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [part.strip() for part in values.split(",") if part.strip()]
    if not isinstance(values, (list, tuple)):
        raise HTTPException(status_code=400, detail="القائمة غير صالحة.")
    out: list[str] = []
    for item in values:
        chosen = picker(item)
        if chosen not in out:
            out.append(chosen)
    return out


def _pick_committees(values: Any) -> list[str]:
    raw = values if not isinstance(values, str) else [part.strip() for part in values.split(",") if part.strip()]
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple)):
        raise HTTPException(status_code=400, detail="اللجان غير صالحة.")
    out: list[str] = []
    for item in raw:
        key = str(item or "").strip()
        if key not in COMMITTEE_KEYS:
            raise HTTPException(status_code=400, detail="اللجنة المقترحة غير مسموحة.")
        if key not in out:
            out.append(key)
    return out


def _student_payload(payload: dict[str, Any], *, assignment: bool = False) -> dict[str, Any]:
    grade = _pick_grade(payload.get("grade") or payload.get("grade_label"))
    class_label = _pick_class(payload.get("class_label") or payload.get("class"))
    body: dict[str, Any] = {"grade": grade, "class_label": class_label}
    if not assignment:
        if not _truthy(payload.get("guardian_consent")):
            raise HTTPException(status_code=400, detail="إقرار موافقة ولي الأمر مطلوب.")
        body["guardian_consent"] = True
    return body


def _teacher_payload(payload: dict[str, Any], *, assignment: bool = False) -> dict[str, Any]:
    specialty = _pick_subject(payload.get("specialty") or payload.get("specialty_label"))
    subjects = _pick_list(payload.get("subjects"), _pick_subject) or [specialty]
    grades = _pick_list(payload.get("grades"), _pick_grade)
    classes = _pick_list(payload.get("classes") or payload.get("class_labels"), _pick_class)
    committees = _pick_committees(payload.get("committees"))
    contact_label = _clean_label(payload.get("contact_label") or "")
    body: dict[str, Any] = {
        "specialty": specialty,
        "subjects": subjects,
        "grades": grades,
        "classes": classes,
        "committees": committees,
        "contact_label": contact_label,
    }
    if not assignment:
        if not _truthy(payload.get("privacy_ack")):
            raise HTTPException(status_code=400, detail="إقرار الخصوصية مطلوب.")
        body["privacy_ack"] = True
    return body


def _audit(
    connection: sqlite3.Connection,
    *,
    receipt: str,
    action: str,
    actor_kind: str,
    actor_hash: str = "",
    detail: dict[str, Any] | None = None,
) -> None:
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
    try:
        from .access import require_principal

        user = require_principal(token)
        return {
            "actor_hash": hash_actor(str(user.get("id") or "")),
            "role": str(user.get("role") or ""),
        }
    except PermissionError as error:
        message = str(error)
        if message != "لا جلسة":
            status = 403 if message == "هذا الإجراء للمدير" else 401
            raise HTTPException(status_code=status, detail=message) from error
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
        SELECT receipt, kind, status, handle, grade_label, class_label, payload_json,
               assignment_json, reject_reason, join_code_id, guardian_confirmed_at,
               reviewed_at, created_at, updated_at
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


def _accept_join_code(connection: sqlite3.Connection, code: str, role: str) -> int:
    """رمز مشترك للمعلم/الطالب بلا استهلاك. ولي الأمر يبقى رمزاً لمرة واحدة."""
    if role in SHARED_ROLES:
        current = _effective_shared(connection, role)
        if current is None or not _hashes_match(hash_join_code(code), current["hash"]):
            raise HTTPException(status_code=400, detail=BAD_CODE)
        return 0
    return _consume_code(connection, code, role)


def _insert_request(
    connection: sqlite3.Connection,
    *,
    kind: str,
    status: str,
    handle: str,
    grade_label: str,
    class_label: str,
    payload: dict[str, Any],
    join_code_id: int,
) -> str:
    receipt = _new_receipt()
    now = _iso()
    connection.execute(
        """
        INSERT INTO portal_registration_requests(
            receipt, kind, status, handle, grade_label, class_label, payload_json,
            join_code_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (receipt, kind, status, handle, grade_label, class_label, _dump(payload), join_code_id, now, now),
    )
    return receipt


def _count_table(connection: sqlite3.Connection, name: str) -> int:
    try:
        row = connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0] if row else 0)


def directory_counts(connection: sqlite3.Connection) -> dict[str, int]:
    return {name: _count_table(connection, name) for name in DIRECTORY_TABLES}


def _assert_no_directory_write(before: dict[str, int], after: dict[str, int]) -> None:
    for name in DIRECTORY_TABLES:
        if after.get(name, 0) != before.get(name, 0):
            raise HTTPException(status_code=409, detail="رُفضت الكتابة على سجل الدليل أو الجلسات أو اللجان.")


def _register(
    request: Request,
    payload: dict[str, Any],
    *,
    kind: str,
    code_role: str,
    status: str,
) -> dict[str, Any]:
    reject_public_pii(payload)
    join_code = western_digits(payload.get("join_code") or "").strip().upper()
    handle = _clean_handle(payload.get("handle"))
    if not join_code:
        raise HTTPException(status_code=400, detail="رمز الانضمام مطلوب.")
    fields = _student_payload(payload) if kind == "student" else _teacher_payload(payload)
    connection = connect()
    throttle = _client_key(request)
    try:
        _guard_throttle(connection, throttle)
        try:
            code_id = _accept_join_code(connection, join_code, code_role)
        except HTTPException as error:
            if error.status_code == 400:
                _fail_throttle(connection, throttle)
                connection.commit()
            raise
        _clear_throttle(connection, throttle)
        before = directory_counts(connection)
        receipt = _insert_request(
            connection,
            kind=kind,
            status=status,
            handle=handle,
            grade_label=str(fields.get("grade") or fields.get("specialty") or ""),
            class_label=str(fields.get("class_label") or ""),
            payload=fields,
            join_code_id=code_id,
        )
        _audit(
            connection,
            receipt=receipt,
            action="request",
            actor_kind="public",
            detail={"kind": kind, "status": status},
        )
        _assert_no_directory_write(before, directory_counts(connection))
        connection.commit()
    finally:
        connection.close()
    body = _public_status(status, kind)
    body["receipt"] = receipt
    body["follow_code"] = receipt
    return body


@router.get("/api/portal/register/options")
def register_options():
    return catalog_options()


@router.post("/api/portal/register/student")
def register_student(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    return _register(
        request,
        payload,
        kind="student",
        code_role="student",
        status="pending_guardian",
    )


@router.post("/api/portal/register/teacher")
def register_teacher(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    return _register(
        request,
        payload,
        kind="teacher",
        code_role="teacher",
        status="pending_admin",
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
        before = directory_counts(connection)
        _audit(
            connection,
            receipt=receipt,
            action="activate_ok",
            actor_kind="public",
            detail={"kind": kind, "status": "approved"},
        )
        _assert_no_directory_write(before, directory_counts(connection))
        connection.commit()
    finally:
        connection.close()
    return {"ok": True, "activated": True, "session": False}


def _request_view(row: sqlite3.Row) -> dict[str, Any]:
    payload = _load_json(row["payload_json"] if "payload_json" in row.keys() else {})
    assignment = _load_json(row["assignment_json"] if "assignment_json" in row.keys() else {})
    kind = str(row["kind"] or "")
    return {
        "receipt": str(row["receipt"] or ""),
        "kind": kind,
        "kind_ar": ROLE_AR.get(kind, ""),
        "status": str(row["status"] or ""),
        "status_ar": STATUS_AR.get(str(row["status"] or ""), STATUS_AR["unknown"]),
        "handle": str(row["handle"] or ""),
        "grade": payload.get("grade") or str(row["grade_label"] or ""),
        "class_label": payload.get("class_label") or str(row["class_label"] or ""),
        "payload": payload,
        "assignment": assignment,
        "reject_reason": str(row["reject_reason"] or ""),
        "created_at": str(row["created_at"] or ""),
        "created_at_ar": _display_when(str(row["created_at"] or "")),
    }


HIJRI_MONTHS = (
    "محرم",
    "صفر",
    "ربيع الأول",
    "ربيع الآخر",
    "جمادى الأولى",
    "جمادى الآخرة",
    "رجب",
    "شعبان",
    "رمضان",
    "شوال",
    "ذو القعدة",
    "ذو الحجة",
)
GREGORIAN_MONTHS = (
    "يناير",
    "فبراير",
    "مارس",
    "أبريل",
    "مايو",
    "يونيو",
    "يوليو",
    "أغسطس",
    "سبتمبر",
    "أكتوبر",
    "نوفمبر",
    "ديسمبر",
)


def _umm_al_qura_hijri(greg: datetime) -> tuple[int, int, int] | None:
    """أم القرى عبر المحوّل نفسه في calendar_engine. لا يُخترع تاريخ عند الفشل."""
    converter = None
    try:
        from .calendar_engine import Gregorian as converter
    except Exception:
        converter = None
    if converter is None:
        try:
            from hijri_converter import Gregorian as converter
        except Exception:
            return None
    try:
        converted = converter(greg.year, greg.month, greg.day).to_hijri()
    except Exception:
        return None
    return int(converted.day), int(converted.month), int(converted.year)


def _display_when(iso: str) -> str:
    text = str(iso or "").strip()
    if not text:
        return ""
    moment = _parse_iso(text)
    if moment is None:
        return ""
    hijri = _umm_al_qura_hijri(moment)
    if hijri is None:
        return ""
    day_h, month_h, year_h = hijri
    if not (1 <= month_h <= 12 and 1 <= moment.month <= 12):
        return ""
    hijri_text = f"{day_h} {HIJRI_MONTHS[month_h - 1]} {year_h}هـ"
    greg_text = f"{moment.day} {GREGORIAN_MONTHS[moment.month - 1]} {moment.year}م"
    return to_eastern(f"{hijri_text} {greg_text}")


def _admin_mutate(
    receipt: str,
    *,
    action: str,
    from_status: tuple[str, ...],
    to_status: str,
    admin: dict[str, str],
    reason: str = "",
    assignment_raw: dict[str, Any] | None = None,
):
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
        payload = _load_json(row["payload_json"] if "payload_json" in row.keys() else {})
        assignment: dict[str, Any] = {}
        if to_status == "approved":
            source = dict(payload)
            if assignment_raw:
                source.update(assignment_raw)
            assignment = _student_payload(source, assignment=True) if kind == "student" else _teacher_payload(source, assignment=True)
        if to_status == "rejected":
            reason = " ".join(str(reason or "").strip().split())
            if len(reason) < 4 or len(reason) > 80:
                raise HTTPException(status_code=400, detail="سبب الرفض مطلوب في سطر قصير.")
            reject_public_pii({"reason": reason})
        now = _iso()
        before = directory_counts(connection)
        connection.execute(
            """
            UPDATE portal_registration_requests
            SET status = ?, reviewed_at = ?, reviewer_hash = ?, updated_at = ?,
                reject_reason = ?, assignment_json = ?,
                grade_label = CASE WHEN ? != '' THEN ? ELSE grade_label END,
                class_label = CASE WHEN ? != '' THEN ? ELSE class_label END
            WHERE receipt = ?
            """,
            (
                to_status,
                now,
                admin["actor_hash"],
                now,
                reason if to_status == "rejected" else "",
                _dump(assignment) if assignment else str(row["assignment_json"] or "{}"),
                str(assignment.get("grade") or assignment.get("specialty") or ""),
                str(assignment.get("grade") or assignment.get("specialty") or ""),
                str(assignment.get("class_label") or ""),
                str(assignment.get("class_label") or ""),
                token,
            ),
        )
        _audit(
            connection,
            receipt=token,
            action=action,
            actor_kind="admin",
            actor_hash=admin["actor_hash"],
            detail={"kind": kind, "from": current, "to": to_status, "reason": reason},
        )
        if to_status == "approved" and kind == "teacher":
            committees = list(assignment.get("committees") or payload.get("committees") or [])
            _audit(
                connection,
                receipt=token,
                action="committee_promotion",
                actor_kind="admin",
                actor_hash=admin["actor_hash"],
                detail={
                    "deferred": True,
                    "reason": "committee_seat requires national_id",
                    "committees": committees,
                },
            )
        _assert_no_directory_write(before, directory_counts(connection))
        connection.commit()
    finally:
        connection.close()
    body = _public_status(to_status, kind)
    if assignment:
        body["assignment"] = assignment
    if reason:
        body["reject_reason"] = reason
    return body


def _shared_code_item(connection: sqlite3.Connection, role: str) -> dict[str, Any]:
    try:
        current = _effective_shared(connection, role)
    except (sqlite3.Error, RuntimeError, OSError, TypeError, ValueError):
        current = None
    return {
        "role": role,
        "role_ar": ROLE_AR[role],
        "configured": bool(current),
        "source": str((current or {}).get("source") or ""),
        "code": str((current or {}).get("plain") or ""),
    }


def _empty_shared_items() -> list[dict[str, Any]]:
    return [
        {
            "role": role,
            "role_ar": ROLE_AR[role],
            "configured": False,
            "source": "",
            "code": "",
        }
        for role in SHARED_ROLES
    ]


@router.get("/api/portal/register/admin/codes")
def list_join_codes(x_session_token: str = Header(default="")):
    _require_admin(x_session_token)
    try:
        connection = connect()
        try:
            items = [_shared_code_item(connection, role) for role in SHARED_ROLES]
        finally:
            connection.close()
        return {"ok": True, "items": items}
    except (sqlite3.Error, RuntimeError, OSError):
        return {"ok": True, "items": _empty_shared_items()}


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
    if role in SHARED_ROLES:
        plaintext = normalize_join_code(payload.get("code") or payload.get("join_code") or "")
        if not plaintext:
            raise HTTPException(status_code=400, detail="رمز الانضمام المشترك مطلوب.")
        connection = connect()
        try:
            stored = _store_shared_code(connection, role=role, plaintext=plaintext, admin=admin)
            connection.commit()
            row = connection.execute(
                "SELECT code_hash FROM portal_join_settings WHERE role = ?",
                (role,),
            ).fetchone()
            if row and str(row["code_hash"] or "") == plaintext:
                raise HTTPException(status_code=500, detail="رُفض تخزين سر نصي.")
        finally:
            connection.close()
        return {
            "ok": True,
            "role": role,
            "role_ar": ROLE_AR[role],
            "configured": True,
            "source": stored["source"],
            "code": stored["plain"],
        }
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


def _revoke_active_codes(connection: sqlite3.Connection, role: str, admin: dict[str, str]) -> int:
    cursor = connection.execute(
        """
        UPDATE portal_join_codes
        SET revoked = 1
        WHERE role = ? AND revoked = 0 AND use_count < max_uses
        """,
        (role,),
    )
    count = int(cursor.rowcount or 0)
    if count:
        _audit(
            connection,
            receipt="",
            action="code_revoke",
            actor_kind="admin",
            actor_hash=admin["actor_hash"],
            detail={"role": role, "count": count},
        )
    return count


@router.post("/api/portal/register/admin/codes/rotate")
def rotate_join_codes(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    admin = _require_admin(x_session_token)
    reject_public_pii(payload)
    role = str(payload.get("role") or "").strip()
    if role not in ROLES:
        raise HTTPException(status_code=400, detail="دور الرمز غير مسموح.")
    if role in SHARED_ROLES:
        issued = issue_join_code(
            {"role": role, "code": payload.get("code") or payload.get("join_code") or ""},
            x_session_token,
        )
        issued["rotated"] = True
        issued["revoked_count"] = 1
        issued["revoked_count_ar"] = to_eastern(1)
        return issued
    connection = connect()
    try:
        revoked = _revoke_active_codes(connection, role, admin)
        _audit(
            connection,
            receipt="",
            action="code_rotate",
            actor_kind="admin",
            actor_hash=admin["actor_hash"],
            detail={"role": role, "revoked": revoked},
        )
        connection.commit()
    finally:
        connection.close()
    issued = issue_join_code({"role": role, "ttl_minutes": payload.get("ttl_minutes")}, x_session_token)
    issued["rotated"] = True
    issued["revoked_count"] = revoked
    issued["revoked_count_ar"] = to_eastern(revoked)
    return issued


@router.post("/api/portal/register/admin/codes/revoke")
def revoke_join_codes(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    admin = _require_admin(x_session_token)
    reject_public_pii(payload)
    role = str(payload.get("role") or "").strip()
    if role not in ROLES:
        raise HTTPException(status_code=400, detail="دور الرمز غير مسموح.")
    connection = connect()
    try:
        count = _revoke_active_codes(connection, role, admin)
        connection.commit()
    finally:
        connection.close()
    return {"ok": True, "revoked_count": count, "revoked_count_ar": to_eastern(count)}


@router.get("/api/portal/register/admin/requests")
def list_requests(x_session_token: str = Header(default="")):
    _require_admin(x_session_token)
    connection = connect()
    try:
        rows = connection.execute(
            """
            SELECT receipt, kind, status, handle, grade_label, class_label, payload_json,
                   assignment_json, reject_reason, created_at, updated_at
            FROM portal_registration_requests
            ORDER BY created_at DESC
            LIMIT 200
            """
        ).fetchall()
    finally:
        connection.close()
    items = [_request_view(row) for row in rows]
    return {"ok": True, "count": len(items), "count_ar": to_eastern(len(items)), "items": items}


@router.get("/api/portal/register/admin/requests/{receipt}")
def request_preview(receipt: str, x_session_token: str = Header(default="")):
    _require_admin(x_session_token)
    connection = connect()
    try:
        row = _load_request(connection, receipt)
    finally:
        connection.close()
    if not row:
        raise HTTPException(status_code=404, detail="الطلب غير موجود.")
    return {"ok": True, "item": _request_view(row)}


@router.post("/api/portal/register/admin/approve")
def approve_request(
    payload: dict[str, Any] = Body(default_factory=dict),
    x_session_token: str = Header(default=""),
):
    admin = _require_admin(x_session_token)
    reject_public_pii(payload)
    assignment = payload.get("assignment")
    if assignment is not None and not isinstance(assignment, dict):
        raise HTTPException(status_code=400, detail="تعديل الإسناد غير صالح.")
    return _admin_mutate(
        str(payload.get("receipt") or ""),
        action="approve",
        from_status=("pending_admin",),
        to_status="approved",
        admin=admin,
        assignment_raw=assignment,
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
        reason=str(payload.get("reason") or payload.get("reject_reason") or ""),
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
