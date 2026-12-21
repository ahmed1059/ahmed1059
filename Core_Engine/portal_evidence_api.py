# بوابة شواهد معزولة لمدرسة S-40341 — بيانات وصفية وتدقيق في القاعدة، والملف خارجها.
# تُحمَّل من قائمة الراوترات في app.py دون أي تعديل آخر هناك.
# لا تفتح School_Data/school_1059.db ولا تكتب صفوف طلاب أو منسوبين.
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import secrets
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

router = APIRouter(tags=["portal-evidence"])

SCHOOL_CODE = "S-40341"
EASTERN = "٠١٢٣٤٥٦٧٨٩"
WESTERN = "0123456789"
_DIGIT_TRANS = str.maketrans(EASTERN + "۰۱۲۳۴۵۶۷۸۹", WESTERN + WESTERN)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_PACKAGED_DB = (_PROJECT_ROOT / "School_Data" / "school_1059.db").resolve()
_CANVAS = _PROJECT_ROOT / "Print_Canvas"
_BANK_PATH = _CANVAS / "data" / "committees-bank.json"

EVIDENCE_PREFIX = "ev_"
ACTOR_PREFIX = "pev-actor-v1|"
TICKET_PREFIX = "pev-tkt-v1|"
TICKET_TTL_SEC = 90
DEFAULT_MAX_BYTES = 5 * 1024 * 1024

ACADEMIC_YEARS = ("1447-1448", "1448-1449", "1449-1450")
GRADES = ("الأول متوسط", "الثاني متوسط", "الثالث متوسط")
CLASSES = ("أ", "ب", "ج", "د")
ACTIVITIES = ("اصطفاف صباحي", "استراحة", "صلاة", "نشاط طلابي")
STATUSES = ("active", "review", "closed", "archived")
STATUS_AR = {
    "active": "نشط",
    "review": "مراجعة",
    "closed": "مغلق",
    "archived": "مؤرشف",
}
STANDARDS = (
    {"key": "1-2-1-2", "title": "ميثاق أخلاقيات مهنة التعليم"},
    {"key": "1-3-1-1", "title": "بيئتنا الإيجابية والشراكة الداخلية"},
    {"key": "1-4-1-1", "title": "التشكيلات والأنصبة وتطابق المؤهلات"},
    {"key": "1-4-1-2", "title": "تغطية التشكيلات الإدارية"},
)
STANDARD_KEYS = frozenset(item["key"] for item in STANDARDS)
COMMITTEE_FALLBACK = (
    ("admin", "اللجنة الإدارية"),
    ("guidance", "لجنة التوجيه والإرشاد"),
    ("achievement", "لجنة التحصيل الدراسي"),
    ("excellence", "لجنة التميز"),
    ("fund", "فريق عمل الصندوق المدرسي"),
    ("budget", "لجنة الميزانية التشغيلية"),
    ("safety", "فريق عمل الأمن والسلامة المدرسية"),
    ("activity", "لجنة النشاط الطلابي"),
    ("discipline", "لجنة الانضباط المدرسي"),
    ("special", "لجنة التربية الخاصة"),
)
QUALITY_ALIASES = frozenset({"جودة", "quality", "لجنة الجودة"})
ALLOWED_MIME = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "application/pdf": ".pdf",
}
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
        "email",
        "mail",
        "ministry_email",
        "البريد",
        "mobile",
        "phone",
        "telephone",
        "الجوال",
        "الهاتف",
        "national_id",
        "nid",
        "identity",
        "الهوية",
        "رقم_الهوية",
    }
)
NID_RE = re.compile(r"(?<!\d)\d{10}(?!\d)")
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
MOBILE_RE = re.compile(r"(?<!\d)(?:\+?9665\d{8}|05\d{8}|5\d{8})(?!\d)")
PII_REJECT = "رُفضت الحمولة لأنها تحتوي هوية أو اسمًا أو بريدًا أو جوالًا."
DISABLED = "بوابة الشواهد معطّلة."
NO_SESSION = "لا جلسة"
FORBIDDEN_ROLE = "هذا الإجراء غير مسموح لهذا الدور"
MISSING_LADDER = "الاسترجاع يمر بالعام ثم اللجنة أو المعيار ثم الصف أو النشاط."
BAD_MIME = "صيغة الملف غير مسموحة. الصور الشائعة وPDF فقط."
TOO_LARGE = "الملف أكبر من سقف الحجم."
BAD_TICKET = "رابط الوصول غير صالح أو منتهٍ."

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

SCHEMA = """
CREATE TABLE IF NOT EXISTS portal_evidence_meta (
    evidence_id TEXT PRIMARY KEY,
    school_code TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    committee TEXT NOT NULL DEFAULT '',
    standard_or_indicator TEXT NOT NULL DEFAULT '',
    class_or_activity TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    object_key TEXT NOT NULL,
    mime TEXT NOT NULL DEFAULT '',
    byte_size INTEGER NOT NULL DEFAULT 0,
    is_test INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_portal_evidence_retrieve
ON portal_evidence_meta(
    academic_year, committee, standard_or_indicator, class_or_activity, evidence_id
);

CREATE TABLE IF NOT EXISTS portal_evidence_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    actor_hash TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS ix_portal_evidence_audit_id
ON portal_evidence_audit(evidence_id, id);

CREATE TRIGGER IF NOT EXISTS portal_evidence_audit_no_update
BEFORE UPDATE ON portal_evidence_audit
BEGIN
    SELECT RAISE(ABORT, 'append-only');
END;
CREATE TRIGGER IF NOT EXISTS portal_evidence_audit_no_delete
BEFORE DELETE ON portal_evidence_audit
BEGIN
    SELECT RAISE(ABORT, 'append-only');
END;
"""

_SIGN_CACHE: dict[str, bytes] = {}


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


def hash_actor(value: str) -> str:
    return _hash_text(ACTOR_PREFIX, value)[:32]


def store_enabled() -> bool:
    return bool((os.environ.get("PORTAL_EVIDENCE_STORE") or "").strip())


def _db_path() -> Path:
    raw = (os.environ.get("PORTAL_EVIDENCE_DB") or os.environ.get("DATABASE_PATH") or "").strip()
    if not raw:
        return Path(tempfile.gettempdir()) / "portal_evidence_isolated.db"
    path = Path(raw)
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    try:
        resolved = path.resolve()
    except OSError as error:
        raise RuntimeError("مسار قاعدة الشواهد غير صالح") from error
    if resolved == _PACKAGED_DB or resolved.name == "school_1059.db":
        raise RuntimeError("وحدة الشواهد ترفض School_Data/school_1059.db")
    return resolved


def _store_path() -> Path | None:
    raw = (os.environ.get("PORTAL_EVIDENCE_STORE") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    try:
        resolved = path.resolve()
    except OSError as error:
        raise RuntimeError("مسار تخزين الشواهد غير صالح") from error
    if resolved == _PACKAGED_DB or resolved.name == "school_1059.db":
        raise RuntimeError("تخزين الشواهد يرفض School_Data/school_1059.db")
    return resolved


def max_bytes() -> int:
    raw = (os.environ.get("PORTAL_EVIDENCE_MAX_BYTES") or "").strip()
    if not raw:
        return DEFAULT_MAX_BYTES
    try:
        value = int(western_digits(raw))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="سقف الحجم غير صالح") from error
    if value <= 0:
        raise HTTPException(status_code=400, detail="سقف الحجم غير صالح")
    return value


def cold_days() -> int | None:
    raw = (os.environ.get("PORTAL_EVIDENCE_COLD_DAYS") or "").strip()
    if not raw:
        return None
    try:
        value = int(western_digits(raw))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="مدة الأرشيف غير صالحة") from error
    if value < 0:
        raise HTTPException(status_code=400, detail="مدة الأرشيف غير صالحة")
    return value


def connect(*, migrate: bool | None = None) -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    if migrate is None:
        migrate = store_enabled()
    if migrate:
        ensure_tables(connection)
    return connection


def ensure_tables(connection: sqlite3.Connection) -> None:
    if not store_enabled():
        return
    connection.executescript(SCHEMA)


def tables_present(connection: sqlite3.Connection) -> bool:
    rows = connection.execute(
        """
        SELECT name FROM sqlite_master
        WHERE type = 'table' AND name IN ('portal_evidence_meta', 'portal_evidence_audit')
        """
    ).fetchall()
    names = {str(row[0]) for row in rows}
    return "portal_evidence_meta" in names and "portal_evidence_audit" in names


def _require_store() -> Path:
    if not store_enabled():
        raise HTTPException(status_code=503, detail=DISABLED)
    path = _store_path()
    if path is None:
        raise HTTPException(status_code=503, detail=DISABLED)
    path.mkdir(parents=True, exist_ok=True)
    (path / "objects").mkdir(parents=True, exist_ok=True)
    (path / "cold").mkdir(parents=True, exist_ok=True)
    return path


def _signing_key(store: Path) -> bytes:
    key_path = store / ".signing"
    cached = _SIGN_CACHE.get(str(key_path))
    if cached:
        return cached
    if key_path.is_file():
        secret = key_path.read_bytes()
    else:
        secret = secrets.token_bytes(32)
        key_path.write_bytes(secret)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
    if len(secret) < 16:
        raise HTTPException(status_code=503, detail=DISABLED)
    _SIGN_CACHE[str(key_path)] = secret
    return secret


def _bank_titles() -> dict[str, str]:
    titles = {key: title for key, title in COMMITTEE_FALLBACK}
    if not _BANK_PATH.is_file():
        return titles
    try:
        packed = json.loads(_BANK_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return titles
    committees = packed.get("committees") if isinstance(packed, dict) else {}
    if not isinstance(committees, dict):
        return titles
    for key, spec in committees.items():
        if key not in titles:
            continue
        if isinstance(spec, dict) and spec.get("title"):
            titles[key] = str(spec["title"])
    return titles


def _class_labels() -> list[str]:
    return [f"{grade}-{section}" for grade in GRADES for section in CLASSES]


def catalog_options() -> dict[str, Any]:
    titles = _bank_titles()
    committees = []
    for key, fallback in COMMITTEE_FALLBACK:
        title = titles.get(key, fallback)
        item = {"key": key, "title": title, "alias": "", "label": title}
        if key == "achievement":
            item["alias"] = "جودة"
            item["label"] = "جودة ← لجنة التحصيل الدراسي"
        committees.append(item)
    return {
        "ok": True,
        "enabled": store_enabled(),
        "school": SCHOOL_CODE,
        "years": list(ACADEMIC_YEARS),
        "committees": committees,
        "standards": [dict(item) for item in STANDARDS],
        "classes": _class_labels(),
        "activities": list(ACTIVITIES),
        "statuses": [{"key": key, "label": STATUS_AR[key]} for key in STATUSES],
    }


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


def _umm_al_qura_hijri(greg: datetime) -> tuple[int, int, int] | None:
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


def display_when(iso: str) -> str:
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


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _audit(
    connection: sqlite3.Connection,
    *,
    evidence_id: str,
    action: str,
    actor_kind: str,
    actor_hash: str = "",
    result: str = "",
    detail: dict[str, Any] | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO portal_evidence_audit(
            evidence_id, action, actor_kind, actor_hash, result, created_at, detail_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            evidence_id,
            action,
            actor_kind,
            actor_hash,
            result,
            _iso(),
            _dump(detail or {}),
        ),
    )


def _require_session(x_session_token: str) -> dict[str, Any]:
    token = str(x_session_token or "").strip()
    if not token:
        raise HTTPException(status_code=401, detail=NO_SESSION)
    connection = connect(migrate=False)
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
        committees: set[str] = set()
        standards: set[str] = set()
        if row is not None:
            nid = str(row["national_id"] or "")
            try:
                seats = connection.execute(
                    "SELECT committee_id FROM committee_seat WHERE national_id = ?",
                    (nid,),
                ).fetchall()
                committees = {str(item[0] or "").strip() for item in seats if str(item[0] or "").strip()}
            except sqlite3.Error:
                committees = set()
    finally:
        connection.close()
    if row is None:
        raise HTTPException(status_code=401, detail=NO_SESSION)
    role = str(row["role"] or "")
    nid = str(row["national_id"] or "")
    if role in STANDARD_KEYS:
        standards.add(role)
    return {
        "actor_hash": hash_actor(nid),
        "role": role,
        "is_manager": role.startswith("مدير"),
        "committees": sorted(committees),
        "standards": sorted(standards),
    }


def _can_access(actor: dict[str, Any], row: sqlite3.Row | dict[str, Any]) -> bool:
    if actor.get("is_manager"):
        return True
    committee = str(_field(row, "committee") or "")
    standard = str(_field(row, "standard_or_indicator") or "")
    if committee and committee in set(actor.get("committees") or []):
        return True
    if standard and standard in set(actor.get("standards") or []):
        return True
    return False


def _field(row: sqlite3.Row | dict[str, Any], key: str) -> Any:
    if isinstance(row, dict):
        return row.get(key)
    return row[key] if key in row.keys() else ""


def _pick_year(value: Any) -> str:
    text = " ".join(str(value or "").strip().split())
    if text in ACADEMIC_YEARS:
        return text
    raise HTTPException(status_code=400, detail="العام الدراسي غير مسموح.")


def _pick_committee(value: Any) -> str:
    text = " ".join(str(value or "").strip().split())
    if not text:
        return ""
    if text in QUALITY_ALIASES:
        return "achievement"
    titles = _bank_titles()
    if text in titles:
        return text
    for key, title in titles.items():
        if text == title:
            return key
    raise HTTPException(status_code=400, detail="اللجنة ليست من البنك المعتمد.")


def _pick_standard(value: Any) -> str:
    text = " ".join(str(value or "").strip().split())
    if not text:
        return ""
    if text in STANDARD_KEYS:
        return text
    for item in STANDARDS:
        if text == item["title"]:
            return item["key"]
    raise HTTPException(status_code=400, detail="المعيار أو المؤشر غير مسموح.")


def _pick_class_or_activity(value: Any) -> str:
    text = " ".join(str(value or "").strip().split())
    if not text:
        return ""
    if text in _class_labels() or text in ACTIVITIES:
        return text
    raise HTTPException(status_code=400, detail="الصف أو النشاط غير مسموح.")


def _pick_status(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "active"
    if text in STATUSES:
        return text
    for key, label in STATUS_AR.items():
        if text == label:
            return key
    raise HTTPException(status_code=400, detail="حالة الشاهد غير مسموحة.")


def sniff_mime(data: bytes) -> str:
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def process_payload(data: bytes, mime: str) -> tuple[bytes, str]:
    if mime == "application/pdf":
        return _process_pdf(data), "application/pdf"
    return _process_image(data), "image/jpeg"


def _process_image(data: bytes) -> bytes:
    from PIL import Image

    image = Image.open(io.BytesIO(data))
    image = image.convert("RGB")
    image.thumbnail((1920, 1920))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=80, optimize=True, exif=b"")
    processed = output.getvalue()
    return processed or data


def _process_pdf(data: bytes) -> bytes:
    try:
        from pypdf import PdfReader, PdfWriter
    except Exception:
        return data
    try:
        reader = PdfReader(io.BytesIO(data))
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        if getattr(writer, "compress_identical_objects", None):
            writer.compress_identical_objects()
        for page in writer.pages:
            if getattr(page, "compress_content_streams", None):
                page.compress_content_streams()
        output = io.BytesIO()
        writer.write(output)
        processed = output.getvalue()
        return processed or data
    except Exception:
        return data


def _disk_for_key(store: Path, object_key: str, *, cold: bool = False) -> Path:
    relative = Path(str(object_key or "").replace("\\", "/").lstrip("/"))
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise HTTPException(status_code=400, detail="مفتاح الكائن غير صالح.")
    root = (store / ("cold" if cold else "objects")).resolve()
    disk = (root / relative).resolve()
    if root != disk and root not in disk.parents:
        raise HTTPException(status_code=400, detail="مفتاح الكائن غير صالح.")
    return disk


def _new_id() -> str:
    return EVIDENCE_PREFIX + secrets.token_urlsafe(18)


def _object_key(*, year: str, committee: str, standard: str, evidence_id: str, ext: str) -> str:
    bucket = committee or standard or "general"
    return f"{SCHOOL_CODE}/{year}/{bucket}/{evidence_id}{ext}"


def _row_view(row: sqlite3.Row, *, include_ticket: bool = False, actor: dict[str, Any] | None = None) -> dict[str, Any]:
    titles = _bank_titles()
    committee = str(row["committee"] or "")
    standard = str(row["standard_or_indicator"] or "")
    status = str(row["status"] or "")
    created = str(row["created_at"] or "")
    body = {
        "evidence_id": str(row["evidence_id"] or ""),
        "school": str(row["school_code"] or SCHOOL_CODE),
        "academic_year": str(row["academic_year"] or ""),
        "academic_year_ar": to_eastern(row["academic_year"] or ""),
        "committee": committee,
        "committee_title": titles.get(committee, ""),
        "committee_label": (
            "جودة ← لجنة التحصيل الدراسي" if committee == "achievement" else titles.get(committee, "")
        ),
        "standard_or_indicator": standard,
        "class_or_activity": str(row["class_or_activity"] or ""),
        "status": status,
        "status_ar": STATUS_AR.get(status, ""),
        "sha256": str(row["sha256"] or ""),
        "object_key": str(row["object_key"] or ""),
        "mime": str(row["mime"] or ""),
        "byte_size": int(row["byte_size"] or 0),
        "created_at": created,
        "created_at_ar": display_when(created),
    }
    if include_ticket and actor is not None:
        issued = issue_access_ticket(str(row["evidence_id"] or ""), actor["actor_hash"])
        body["access"] = issued
    return body


def issue_access_ticket(evidence_id: str, actor_hash: str) -> dict[str, Any]:
    store = _require_store()
    exp = int(_now().timestamp()) + TICKET_TTL_SEC
    payload = f"{evidence_id}|{exp}|{actor_hash}"
    secret = _signing_key(store)
    sig = hmac.new(secret, (TICKET_PREFIX + payload).encode("utf-8"), hashlib.sha256).hexdigest()[:40]
    return {
        "ticket": f"v1.{evidence_id}.{exp}.{actor_hash}.{sig}",
        "expires_in": TICKET_TTL_SEC,
    }


def parse_access_ticket(ticket: str, actor_hash: str) -> str:
    text = str(ticket or "").strip()
    parts = text.split(".")
    if len(parts) != 5 or parts[0] != "v1":
        raise HTTPException(status_code=403, detail=BAD_TICKET)
    _kind, evidence_id, exp_text, ticket_actor, sig = parts
    if not evidence_id.startswith(EVIDENCE_PREFIX):
        raise HTTPException(status_code=403, detail=BAD_TICKET)
    if ticket_actor != actor_hash:
        raise HTTPException(status_code=403, detail=BAD_TICKET)
    try:
        exp = int(exp_text)
    except ValueError as error:
        raise HTTPException(status_code=403, detail=BAD_TICKET) from error
    if exp < int(_now().timestamp()):
        raise HTTPException(status_code=403, detail=BAD_TICKET)
    store = _require_store()
    payload = f"{evidence_id}|{exp}|{actor_hash}"
    expect = hmac.new(
        _signing_key(store),
        (TICKET_PREFIX + payload).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:40]
    if not hmac.compare_digest(expect, sig):
        raise HTTPException(status_code=403, detail=BAD_TICKET)
    return evidence_id


def apply_cold_retention(connection: sqlite3.Connection, store: Path) -> int:
    days = cold_days()
    if days is None:
        return 0
    cutoff = _now() - timedelta(days=days)
    rows = connection.execute(
        """
        SELECT evidence_id, object_key, status, created_at
        FROM portal_evidence_meta
        WHERE status = 'closed'
        """
    ).fetchall()
    moved = 0
    for row in rows:
        moment = _parse_iso(str(row["created_at"] or ""))
        if moment is None or moment > cutoff:
            continue
        src = _disk_for_key(store, str(row["object_key"] or ""), cold=False)
        dest = _disk_for_key(store, str(row["object_key"] or ""), cold=True)
        if src.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read_bytes())
            src.unlink()
        connection.execute(
            """
            UPDATE portal_evidence_meta
            SET status = 'archived', updated_at = ?
            WHERE evidence_id = ?
            """,
            (_iso(), str(row["evidence_id"] or "")),
        )
        moved += 1
    return moved


def purge_test_data() -> dict[str, Any]:
    store = _require_store()
    connection = connect()
    try:
        apply_cold_retention(connection, store)
        rows = connection.execute(
            "SELECT evidence_id, object_key FROM portal_evidence_meta WHERE is_test = 1"
        ).fetchall()
        removed = 0
        for row in rows:
            for cold in (False, True):
                disk = _disk_for_key(store, str(row["object_key"] or ""), cold=cold)
                if disk.is_file():
                    disk.unlink()
            connection.execute(
                "DELETE FROM portal_evidence_meta WHERE evidence_id = ?",
                (str(row["evidence_id"] or ""),),
            )
            _audit(
                connection,
                evidence_id=str(row["evidence_id"] or ""),
                action="purge_test",
                actor_kind="system",
                result="ok",
            )
            removed += 1
        connection.commit()
    finally:
        connection.close()
    return {"ok": True, "removed": removed}


def store_evidence(
    *,
    data: bytes,
    filename: str,
    academic_year: str,
    committee: str = "",
    standard_or_indicator: str = "",
    class_or_activity: str = "",
    status: str = "active",
    actor: dict[str, Any],
    is_test: bool = False,
) -> dict[str, Any]:
    reject_public_pii(
        {
            "filename": filename,
            "academic_year": academic_year,
            "committee": committee,
            "standard_or_indicator": standard_or_indicator,
            "class_or_activity": class_or_activity,
        }
    )
    if not actor.get("is_manager") and not (actor.get("committees") or actor.get("standards")):
        raise HTTPException(status_code=403, detail=FORBIDDEN_ROLE)
    store = _require_store()
    payload = bytes(data or b"")
    if not payload:
        raise HTTPException(status_code=400, detail="الملف مطلوب.")
    if len(payload) > max_bytes():
        raise HTTPException(status_code=400, detail=TOO_LARGE)
    mime = sniff_mime(payload)
    if mime not in ALLOWED_MIME:
        raise HTTPException(status_code=400, detail=BAD_MIME)
    year = _pick_year(academic_year)
    committee_key = _pick_committee(committee)
    standard_key = _pick_standard(standard_or_indicator)
    slot = _pick_class_or_activity(class_or_activity)
    if not committee_key and not standard_key:
        raise HTTPException(status_code=400, detail="اللجنة أو المعيار مطلوب.")
    if not actor.get("is_manager"):
        probe = {
            "committee": committee_key,
            "standard_or_indicator": standard_key,
        }
        if not _can_access(actor, probe):
            raise HTTPException(status_code=403, detail=FORBIDDEN_ROLE)
    status_key = _pick_status(status)
    processed, stored_mime = process_payload(payload, mime)
    digest = hashlib.sha256(processed).hexdigest()
    evidence_id = _new_id()
    ext = ALLOWED_MIME[stored_mime]
    object_key = _object_key(
        year=year,
        committee=committee_key,
        standard=standard_key,
        evidence_id=evidence_id,
        ext=ext,
    )
    disk = _disk_for_key(store, object_key, cold=False)
    disk.parent.mkdir(parents=True, exist_ok=True)
    disk.write_bytes(processed)
    now = _iso()
    connection = connect()
    try:
        apply_cold_retention(connection, store)
        connection.execute(
            """
            INSERT INTO portal_evidence_meta(
                evidence_id, school_code, academic_year, committee, standard_or_indicator,
                class_or_activity, status, sha256, object_key, mime, byte_size, is_test,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evidence_id,
                SCHOOL_CODE,
                year,
                committee_key,
                standard_key,
                slot,
                status_key,
                digest,
                object_key,
                stored_mime,
                len(processed),
                1 if is_test else 0,
                now,
                now,
            ),
        )
        _audit(
            connection,
            evidence_id=evidence_id,
            action="save",
            actor_kind="session",
            actor_hash=str(actor.get("actor_hash") or ""),
            result="ok",
            detail={"mime": stored_mime, "bytes": len(processed)},
        )
        connection.commit()
        row = connection.execute(
            "SELECT * FROM portal_evidence_meta WHERE evidence_id = ?",
            (evidence_id,),
        ).fetchone()
    finally:
        connection.close()
    return _row_view(row, include_ticket=True, actor=actor)


def list_evidence(
    *,
    academic_year: str,
    committee: str = "",
    standard_or_indicator: str = "",
    class_or_activity: str = "",
    evidence_id: str = "",
    actor: dict[str, Any],
) -> dict[str, Any]:
    store = _require_store()
    year = _pick_year(academic_year)
    committee_key = _pick_committee(committee)
    standard_key = _pick_standard(standard_or_indicator)
    if not committee_key and not standard_key:
        raise HTTPException(status_code=400, detail=MISSING_LADDER)
    if not actor.get("is_manager"):
        allowed_committee = committee_key in set(actor.get("committees") or [])
        allowed_standard = standard_key in set(actor.get("standards") or [])
        if not allowed_committee and not allowed_standard:
            raise HTTPException(status_code=403, detail=FORBIDDEN_ROLE)
    slot = _pick_class_or_activity(class_or_activity) if class_or_activity else ""
    token = str(evidence_id or "").strip()
    if token and not token.startswith(EVIDENCE_PREFIX):
        raise HTTPException(status_code=403, detail=FORBIDDEN_ROLE)
    connection = connect()
    try:
        apply_cold_retention(connection, store)
        sql = """
            SELECT * FROM portal_evidence_meta
            WHERE school_code = ? AND academic_year = ?
        """
        params: list[Any] = [SCHOOL_CODE, year]
        if committee_key and standard_key:
            sql += " AND committee = ? AND standard_or_indicator = ?"
            params.extend([committee_key, standard_key])
        elif committee_key:
            sql += " AND committee = ?"
            params.append(committee_key)
        else:
            sql += " AND standard_or_indicator = ?"
            params.append(standard_key)
        if slot:
            sql += " AND class_or_activity = ?"
            params.append(slot)
        if token:
            sql += " AND evidence_id = ?"
            params.append(token)
        sql += " ORDER BY academic_year, committee, standard_or_indicator, class_or_activity, evidence_id"
        rows = connection.execute(sql, params).fetchall()
        items = [_row_view(row) for row in rows if _can_access(actor, row)]
    finally:
        connection.close()
    return {"ok": True, "items": items, "count": len(items), "count_ar": to_eastern(len(items))}


def get_evidence(evidence_id: str, actor: dict[str, Any]) -> dict[str, Any]:
    _require_store()
    token = str(evidence_id or "").strip()
    connection = connect()
    try:
        row = None
        if token.startswith(EVIDENCE_PREFIX):
            row = connection.execute(
                "SELECT * FROM portal_evidence_meta WHERE evidence_id = ? AND school_code = ?",
                (token, SCHOOL_CODE),
            ).fetchone()
        if row is None or not _can_access(actor, row):
            if not actor.get("is_manager"):
                raise HTTPException(status_code=403, detail=FORBIDDEN_ROLE)
            raise HTTPException(status_code=404, detail="الشاهد غير موجود.")
        return _row_view(row, include_ticket=True, actor=actor)
    finally:
        connection.close()


def download_evidence(ticket: str, actor: dict[str, Any]) -> FileResponse:
    store = _require_store()
    connection = connect()
    evidence_id = ""
    try:
        try:
            evidence_id = parse_access_ticket(ticket, str(actor.get("actor_hash") or ""))
            row = connection.execute(
                "SELECT * FROM portal_evidence_meta WHERE evidence_id = ? AND school_code = ?",
                (evidence_id, SCHOOL_CODE),
            ).fetchone()
            if row is None or not _can_access(actor, row):
                _audit(
                    connection,
                    evidence_id=evidence_id,
                    action="download",
                    actor_kind="session",
                    actor_hash=str(actor.get("actor_hash") or ""),
                    result="denied",
                )
                connection.commit()
                raise HTTPException(status_code=403, detail=FORBIDDEN_ROLE)
            cold = str(row["status"] or "") == "archived"
            disk = _disk_for_key(store, str(row["object_key"] or ""), cold=cold)
            if not disk.is_file() and not cold:
                disk = _disk_for_key(store, str(row["object_key"] or ""), cold=True)
            if not disk.is_file():
                _audit(
                    connection,
                    evidence_id=evidence_id,
                    action="download",
                    actor_kind="session",
                    actor_hash=str(actor.get("actor_hash") or ""),
                    result="missing",
                )
                connection.commit()
                raise HTTPException(status_code=404, detail="الملف غير موجود.")
            _audit(
                connection,
                evidence_id=evidence_id,
                action="download",
                actor_kind="session",
                actor_hash=str(actor.get("actor_hash") or ""),
                result="ok",
            )
            connection.commit()
            mime = str(row["mime"] or "application/octet-stream")
            return FileResponse(
                path=str(disk),
                media_type=mime,
                filename=f"{evidence_id}{Path(str(row['object_key'] or '')).suffix}",
            )
        except HTTPException as error:
            if error.status_code in {401, 403, 404} and error.detail == BAD_TICKET:
                _audit(
                    connection,
                    evidence_id=evidence_id,
                    action="download",
                    actor_kind="session",
                    actor_hash=str(actor.get("actor_hash") or ""),
                    result="denied",
                )
                connection.commit()
            raise
    finally:
        connection.close()


@router.get("/api/portal/evidence/options")
def evidence_options(x_session_token: str = Header(default="")):
    _require_session(x_session_token)
    options = catalog_options()
    if not options["enabled"]:
        raise HTTPException(status_code=503, detail=DISABLED)
    return options


@router.get("/api/portal/evidence")
def evidence_list(
    academic_year: str = "",
    committee: str = "",
    standard_or_indicator: str = "",
    class_or_activity: str = "",
    evidence_id: str = "",
    x_session_token: str = Header(default=""),
):
    actor = _require_session(x_session_token)
    return list_evidence(
        academic_year=academic_year,
        committee=committee,
        standard_or_indicator=standard_or_indicator,
        class_or_activity=class_or_activity,
        evidence_id=evidence_id,
        actor=actor,
    )


@router.get("/api/portal/evidence/item")
def evidence_item(evidence_id: str = "", x_session_token: str = Header(default="")):
    actor = _require_session(x_session_token)
    return get_evidence(evidence_id, actor)


@router.post("/api/portal/evidence")
def evidence_save(
    academic_year: str = Form(""),
    committee: str = Form(""),
    standard_or_indicator: str = Form(""),
    class_or_activity: str = Form(""),
    status: str = Form("active"),
    file: UploadFile | None = File(None),
    x_session_token: str = Header(default=""),
):
    actor = _require_session(x_session_token)
    payload = b""
    filename = ""
    if file is not None:
        filename = Path(str(file.filename or "")).name
        payload = file.file.read()
    return store_evidence(
        data=payload,
        filename=filename,
        academic_year=academic_year,
        committee=committee,
        standard_or_indicator=standard_or_indicator,
        class_or_activity=class_or_activity,
        status=status,
        actor=actor,
        is_test=False,
    )


@router.get("/api/portal/evidence/file")
def evidence_file(ticket: str = "", x_session_token: str = Header(default="")):
    actor = _require_session(x_session_token)
    return download_evidence(ticket, actor)


def isolated_app():
    """تطبيق مستقل للاختبار والتحميل دون Core_Engine.app."""
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles

    app = FastAPI(title="portal-evidence-isolated")
    app.include_router(router)

    def _page(name: str) -> HTMLResponse:
        path = _CANVAS / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="not found")
        return HTMLResponse(path.read_text(encoding="utf-8"))

    @app.get("/portal-evidence.html")
    def evidence_page():
        return _page("portal-evidence.html")

    css_dir = _CANVAS / "css"
    js_dir = _CANVAS / "js"
    fonts_dir = _CANVAS / "fonts"
    assets_dir = _PROJECT_ROOT / "School_Data" / "assets"
    if css_dir.is_dir():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="pev-css")
    if js_dir.is_dir():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="pev-js")
    if fonts_dir.is_dir():
        app.mount("/fonts", StaticFiles(directory=str(fonts_dir)), name="pev-fonts")
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="pev-assets")
    return app
