# دليل بوابة الطالب من كشف الوزارة: ربط بالسجل القائم فقط، بلا كتابة على هوية الطالب.
from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

EASTERN = "٠١٢٣٤٥٦٧٨٩"
WESTERN = "0123456789"
_DIGIT_TRANS = str.maketrans(EASTERN, WESTERN)
STANDARD_MOBILE = re.compile(r"9665\d{8}")
STRICT_NID = re.compile(r"\d{10}")
SCHOOL_CODES = frozenset({"1059", "40341", "040341", "059", "s40341"})
QUARANTINE_NID = "nid_not_10_ascii"
AUTH_FAIL = "بيانات الدخول غير صحيحة."

# مراكز أعمدة كشف 06/12/2026: جوال، هوية، مسلسل.
MOBILE_X = 60.3
NID_X = 498.1
INDEX_X = 561.8

SCHEMA = """
CREATE TABLE IF NOT EXISTS portal_directory (
    student_nid TEXT PRIMARY KEY,
    ministry_email TEXT NOT NULL UNIQUE,
    mobile TEXT NOT NULL DEFAULT '',
    mobile_standard INTEGER NOT NULL DEFAULT 0,
    mobile_shared INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS portal_directory_quarantine (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reason TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS portal_credentials (
    student_nid TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def western_digits(value: str) -> str:
    return str(value or "").translate(_DIGIT_TRANS)


def to_eastern(value) -> str:
    text = str(value if value is not None else "")
    return "".join(EASTERN[int(ch)] if ch.isdigit() else ch for ch in text)


def date_digits(value: str) -> str:
    return "".join(ch for ch in western_digits(value) if ch.isdigit())


def dates_match(stored: str, given: str) -> bool:
    left = date_digits(stored)
    right = date_digits(given)
    return bool(left) and left == right


def normalize_email(value: str) -> str:
    return str(value or "").strip().lower()


def local_part(email: str) -> str:
    text = normalize_email(email)
    return text.split("@", 1)[0] if "@" in text else text


def is_school_code(email: str) -> bool:
    return local_part(email) in SCHOOL_CODES


def ensure_directory(connection) -> None:
    connection.executescript(SCHEMA)


def _nearest(x: float) -> str:
    pairs = (("mobile", MOBILE_X), ("nid", NID_X), ("idx", INDEX_X))
    return min(pairs, key=lambda item: abs(item[1] - x))[0]


def parse_roster_pdf(path: str) -> list[dict]:
    """يقرأ الكشف إلى صفوف خام. لا يطبع ولا يخزّن القيم في السجل."""
    import fitz

    rows: list[dict] = []
    doc = fitz.open(path)
    try:
        for page in doc:
            emails = []
            others = []
            for word in page.get_text("words"):
                if "@" in word[4]:
                    emails.append(word)
                elif re.search(r"\d", word[4]):
                    others.append(word)
            for email_word in emails:
                near = [
                    word
                    for word in others
                    if abs(word[1] - email_word[1]) <= 6
                ]
                buckets: dict[str, list] = defaultdict(list)
                for word in near:
                    center = (word[0] + word[2]) / 2
                    buckets[_nearest(center)].append(word)
                nid_raw = "".join(
                    word[4] for word in sorted(buckets["nid"], key=lambda item: item[0])
                )
                mobile = "".join(
                    re.sub(r"\D", "", word[4])
                    for word in sorted(buckets["mobile"], key=lambda item: item[0])
                )
                rows.append(
                    {
                        "email": normalize_email(email_word[4]),
                        "nid_raw": nid_raw,
                        "mobile": mobile,
                    }
                )
    finally:
        doc.close()
    return rows


def _live_id_map(connection) -> dict[str, str]:
    found: dict[str, str] = {}
    duplicated: set[str] = set()
    for (nid,) in connection.execute(
        "SELECT national_id FROM noor_students WHERE COALESCE(is_deleted,0)=0"
    ):
        digits = "".join(ch for ch in str(nid or "") if ch.isdigit())
        if not digits:
            continue
        if digits in found:
            duplicated.add(digits)
        else:
            found[digits] = str(nid)
    for digits in duplicated:
        found.pop(digits, None)
    return found


def apply_roster(connection, rows: list[dict]) -> dict:
    """يربط الصفوف الصالحة فقط. لا يُدرج طلابًا ولا يمس جدول noor_students."""
    ensure_directory(connection)
    connection.execute("DELETE FROM portal_directory")
    connection.execute("DELETE FROM portal_directory_quarantine")
    live = _live_id_map(connection)
    mobile_counts = Counter(str(row.get("mobile") or "") for row in rows if row.get("mobile"))
    linked = 0
    quarantine = 0
    standard_off = 0
    shared_rows = 0
    seen_email: set[str] = set()
    for row in rows:
        raw = str(row.get("nid_raw") or "")
        email = normalize_email(row.get("email") or "")
        mobile = str(row.get("mobile") or "")
        if not STRICT_NID.fullmatch(raw):
            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            connection.execute(
                """
                INSERT OR IGNORE INTO portal_directory_quarantine(reason, token_hash)
                VALUES (?, ?)
                """,
                (QUARANTINE_NID, digest),
            )
            quarantine += 1
            continue
        stored = live.get(raw)
        if not stored or not email or email in seen_email:
            continue
        standard = 1 if STANDARD_MOBILE.fullmatch(mobile) else 0
        shared = 1 if standard and mobile_counts.get(mobile, 0) > 1 else 0
        kept_mobile = mobile if standard else ""
        if not standard:
            standard_off += 1
        if shared:
            shared_rows += 1
        connection.execute(
            """
            INSERT INTO portal_directory(
                student_nid, ministry_email, mobile, mobile_standard, mobile_shared, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (stored, email, kept_mobile, standard, shared, _now()),
        )
        seen_email.add(email)
        linked += 1
    live_count = connection.execute(
        "SELECT COUNT(*) FROM noor_students WHERE COALESCE(is_deleted,0)=0"
    ).fetchone()[0]
    q_count = connection.execute(
        "SELECT COUNT(*) FROM portal_directory_quarantine WHERE reason = ?",
        (QUARANTINE_NID,),
    ).fetchone()[0]
    return {
        "directory_rows": linked,
        "quarantine_nid_not_10_ascii": int(q_count or 0),
        "live_students": int(live_count or 0),
        "mobile_standard_0": standard_off,
        "mobile_shared_rows": shared_rows,
        "parsed_rows": len(rows),
    }


def import_roster_pdf(connection, path: str) -> dict:
    return apply_roster(connection, parse_roster_pdf(path))


def directory_by_email(connection, email: str) -> dict | None:
    row = connection.execute(
        """
        SELECT student_nid, ministry_email, mobile, mobile_standard, mobile_shared
        FROM portal_directory WHERE ministry_email = ? LIMIT 1
        """,
        (normalize_email(email),),
    ).fetchone()
    if not row:
        return None
    return {
        "student_nid": row[0],
        "ministry_email": row[1],
        "mobile": row[2] or "",
        "mobile_standard": int(row[3] or 0),
        "mobile_shared": int(row[4] or 0),
    }


def find_by_mobile(connection, mobile: str) -> dict | None:
    """جوال مكرر أو غير معياري لا يختار حسابًا."""
    digits = "".join(ch for ch in western_digits(mobile) if ch.isdigit())
    if not STANDARD_MOBILE.fullmatch(digits):
        return None
    rows = connection.execute(
        """
        SELECT student_nid, ministry_email, mobile_shared
        FROM portal_directory
        WHERE mobile = ? AND mobile_standard = 1 AND mobile_shared = 0
        """,
        (digits,),
    ).fetchall()
    if len(rows) != 1:
        return None
    return {"student_nid": rows[0][0], "ministry_email": rows[0][1]}
