# اختبار معزول للتسجيل الذاتي — قاعدة مؤقتة، بلا 8060 وبلا school_1059.db.
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIVE = ROOT / "School_Data" / "school_1059.db"
TEMP_DB = Path(tempfile.mkdtemp(prefix="preg-unit-")) / "isolated.db"
os.environ["DATABASE_PATH"] = str(TEMP_DB)
os.environ["PORTAL_REGISTRATION_DB"] = str(TEMP_DB)
os.environ["PORTAL_HMAC_SECRET"] = "preg-unit-session-hmac-32chars!!"
os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
os.environ.pop("PORT", None)
os.environ.pop("PORTAL_EVIDENCE_STORE", None)

from fastapi import HTTPException
from starlette.requests import Request

from Core_Engine import portal_registration_api as preg

FORBIDDEN_FILES = (
    "Print_Canvas/js/erp-nav.js",
    "Print_Canvas/js/erp-suite.js",
    "Print_Canvas/dashboard.html",
    "Print_Canvas/js/dashboard.js",
    "Print_Canvas/js/official-frame-core.js",
    "Core_Engine/app.py",
    "School_Data/school_1059.db",
)
ADMIN_TOKEN = "preg-admin-token"
STAFF_TOKEN = "preg-staff-token"
HANDLES = {"student": "طالب-أ", "teacher": "معلم-ب"}
STUDENT_ENV = "STUENV4X"
TEACHER_ENV = "TCHENV4X"
STUDENT_SET = "STUSET5Y"
TEACHER_SET = "TCHSET5Y"
STUDENT_NEXT = "STUNXT6Z"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _request(path: str = "/api/portal/register/student", client_host: str = "127.0.0.1") -> Request:
    return Request(
        {
            "type": "http",
            "asgi": {"version": "3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [],
            "client": (client_host, 9),
            "server": ("isolated", 0),
        }
    )


def _seed() -> None:
    connection = preg.connect()
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                national_id TEXT PRIMARY KEY,
                name TEXT,
                role TEXT,
                password_hash TEXT,
                is_active INTEGER DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS auth_sessions (
                token TEXT PRIMARY KEY,
                national_id TEXT,
                created_at TEXT,
                limited INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS noor_students (national_id TEXT);
            CREATE TABLE IF NOT EXISTS noor_staff (national_id TEXT);
            CREATE TABLE IF NOT EXISTS portal_sessions (token TEXT);
            CREATE TABLE IF NOT EXISTS committee_seat (
                committee_id TEXT NOT NULL,
                national_id TEXT NOT NULL,
                seat TEXT NOT NULL,
                PRIMARY KEY (committee_id, national_id)
            );
            """
        )
        created = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        # شكل جدول تدقيق المالك بلا receipt — يجب ألا يمنع إصدار الرمز بعد دخول المدير.
        connection.executescript(
            """
            DROP TABLE IF EXISTS portal_audit_log;
            CREATE TABLE portal_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_nid TEXT NOT NULL DEFAULT '',
                actor_name TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL,
                target TEXT NOT NULL DEFAULT '',
                detail_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            """
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000001', '', 'مدير المدرسة', '', 1)"
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000002', '', 'معلم', '', 1)"
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000001', ?, 0)",
            (ADMIN_TOKEN, created),
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000002', ?, 0)",
            (STAFF_TOKEN, created),
        )
        connection.commit()
    finally:
        connection.close()


def _set_shared(role: str, code: str) -> str:
    payload = preg.issue_join_code({"role": role, "code": code}, x_session_token=ADMIN_TOKEN)
    if not payload.get("configured"):
        raise AssertionError("shared join code was not stored")
    return code


def _issue(role: str) -> str:
    if role in preg.SHARED_ROLES:
        raise AssertionError("shared roles must use _set_shared")
    payload = preg.issue_join_code({"role": role, "ttl_minutes": 30}, x_session_token=ADMIN_TOKEN)
    code = str(payload.get("code") or "")
    if not code:
        raise AssertionError("plaintext code missing from one-time response")
    return code


def _expire_code(code: str) -> None:
    digest = preg.hash_join_code(code)
    past = (datetime.now(timezone.utc) - timedelta(minutes=2)).replace(microsecond=0).isoformat()
    connection = preg.connect()
    try:
        connection.execute(
            "UPDATE portal_join_codes SET expires_at = ? WHERE code_hash = ?",
            (past, digest),
        )
        connection.commit()
    finally:
        connection.close()


def _counts() -> dict[str, int]:
    connection = preg.connect()
    try:
        return preg.directory_counts(connection)
    finally:
        connection.close()


def _audit_actions() -> list[str]:
    connection = preg.connect()
    try:
        rows = connection.execute("SELECT action FROM portal_audit_log ORDER BY id").fetchall()
        return [str(row[0]) for row in rows]
    finally:
        connection.close()


def _code_hashes() -> list[str]:
    connection = preg.connect()
    try:
        rows = connection.execute("SELECT code_hash FROM portal_join_codes").fetchall()
        shared = connection.execute("SELECT code_hash FROM portal_join_settings").fetchall()
        return [str(row[0]) for row in rows] + [str(row[0]) for row in shared]
    finally:
        connection.close()


def _status_body(receipt: str) -> dict:
    response = preg.register_status(receipt=receipt)
    return json.loads(response.body.decode("utf-8"))


def _assert(errors: list[str], cond: bool, message: str) -> None:
    if not cond:
        errors.append(message)


def _expect_http(errors: list[str], message: str, status: int, call):
    try:
        call()
        errors.append(f"{message} did not raise")
        return None
    except HTTPException as error:
        if error.status_code != status:
            errors.append(f"{message} status {error.status_code}")
        return error


def main() -> int:
    errors: list[str] = []
    before = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    live_before = _sha(LIVE) if LIVE.is_file() else ""
    _seed()

    routes = {getattr(route, "path", "") for route in preg.router.routes}
    for path in (
        "/api/portal/register/student",
        "/api/portal/register/teacher",
        "/api/portal/register/status",
        "/api/portal/register/options",
        "/api/portal/register/admin/approve",
        "/api/portal/register/admin/reject",
        "/api/portal/register/admin/codes",
        "/api/portal/register/admin/codes/rotate",
    ):
        _assert(errors, path in routes, f"missing route {path}")

    _expect_http(errors, "admin list without session", 401, lambda: preg.list_requests(x_session_token=""))
    _expect_http(errors, "non-principal list", 403, lambda: preg.list_requests(x_session_token=STAFF_TOKEN))
    _expect_http(
        errors,
        "admin preview without session",
        401,
        lambda: preg.request_preview("reg_pending_token", x_session_token=""),
    )
    _assert(errors, hasattr(preg, "router") and preg.router is not None, "registration router missing")

    known_date = preg._display_when("2026-08-30T12:00:00+00:00")
    _assert(
        errors,
        known_date == "١٧ ربيع الأول ١٤٤٨هـ ٣٠ أغسطس ٢٠٢٦م",
        f"umm al-qura display {known_date!r}",
    )
    _assert(errors, preg._display_when("") == "", "empty date invented")
    _assert(errors, preg._display_when("   ") == "", "blank date invented")
    _assert(errors, preg._display_when("not-a-date") == "", "invalid date invented")

    _expect_http(
        errors,
        "nid payload",
        400,
        lambda: preg.register_student(
            _request(),
            {"join_code": "ABCDEFGH", "handle": "طالب-أ", "national_id": "1000000003"},
        ),
    )

    os.environ.pop("PORTAL_JOIN_CODE_STUDENT", None)
    os.environ.pop("PORTAL_JOIN_CODE_TEACHER", None)
    listed_empty = preg.list_join_codes(x_session_token=ADMIN_TOKEN)
    empty_items = {str(item.get("role") or ""): item for item in (listed_empty.get("items") or [])}
    _assert(errors, empty_items.get("student", {}).get("configured") is False, "unset student code still configured")
    _assert(errors, empty_items.get("teacher", {}).get("configured") is False, "unset teacher code still configured")
    _assert(errors, empty_items.get("student", {}).get("source") == "", "unset student source not empty")
    _assert(errors, empty_items.get("teacher", {}).get("source") == "", "unset teacher source not empty")
    _assert(errors, empty_items.get("student", {}).get("code") == "", "unset student code not empty")
    _assert(errors, empty_items.get("teacher", {}).get("code") == "", "unset teacher code not empty")

    original_shared = preg._effective_shared

    def _boom_shared(_connection, _role):
        raise sqlite3.OperationalError("no such table: portal_join_settings")

    preg._effective_shared = _boom_shared
    try:
        listed_optional = preg.list_join_codes(x_session_token=ADMIN_TOKEN)
    except HTTPException as error:
        errors.append(f"optional join settings read {error.status_code}")
        listed_optional = {}
    finally:
        preg._effective_shared = original_shared
    _assert(errors, listed_optional.get("ok") is True, "optional join settings read dropped session")
    optional_items = listed_optional.get("items") or []
    _assert(errors, len(optional_items) == 2, "optional join settings items missing")
    _assert(
        errors,
        all(item.get("configured") is False for item in optional_items),
        "optional join settings still configured",
    )

    from Core_Engine.access import mint_session_token, parse_signed_session_token, session_user

    signed_token = mint_session_token("1000000001", limited=0)
    _assert(errors, bool(parse_signed_session_token(signed_token)), "signed admin token missing")
    restore_conn = preg.connect()
    try:
        restore_conn.execute("DELETE FROM auth_sessions")
        restore_conn.commit()
        _assert(errors, bool(session_user(signed_token)), "signed session dropped without auth_sessions row")
        try:
            listed_signed = preg.list_join_codes(x_session_token=signed_token)
        except HTTPException as error:
            errors.append(f"signed session join codes {error.status_code}")
            listed_signed = {}
        _assert(errors, listed_signed.get("ok") is True, "signed session join codes not ok")
        created = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        restore_conn.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000001', ?, 0)",
            (ADMIN_TOKEN, created),
        )
        restore_conn.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000002', ?, 0)",
            (STAFF_TOKEN, created),
        )
        restore_conn.commit()
    finally:
        restore_conn.close()
    public_before = json.dumps(preg.register_options(), ensure_ascii=False)
    for secret in (STUDENT_ENV, TEACHER_ENV, STUDENT_SET, TEACHER_SET, STUDENT_NEXT):
        _assert(errors, secret not in public_before, "public options leaked join code before env")
    unset_probe = "UNSET1X"
    _expect_http(
        errors,
        "unset student join rejected",
        400,
        lambda: preg.register_student(
            _request("/api/portal/register/student", "10.0.0.9"),
            {
                "join_code": unset_probe,
                "handle": "طالب-د",
                "grade": "الأول متوسط",
                "class_label": "أ",
                "guardian_consent": True,
            },
        ),
    )
    _expect_http(
        errors,
        "unset teacher join rejected",
        400,
        lambda: preg.register_teacher(
            _request("/api/portal/register/teacher", "10.0.0.9"),
            {
                "join_code": unset_probe,
                "handle": "معلم-د",
                "specialty": "الرياضيات",
                "privacy_ack": True,
            },
        ),
    )

    os.environ["PORTAL_JOIN_CODE_STUDENT"] = STUDENT_ENV
    os.environ["PORTAL_JOIN_CODE_TEACHER"] = TEACHER_ENV
    _expect_http(errors, "admin codes without session", 401, lambda: preg.list_join_codes(x_session_token=""))
    _expect_http(errors, "non-principal codes", 403, lambda: preg.list_join_codes(x_session_token=STAFF_TOKEN))
    _expect_http(
        errors,
        "shared student without code",
        400,
        lambda: preg.issue_join_code({"role": "student"}, x_session_token=ADMIN_TOKEN),
    )
    listed_env = preg.list_join_codes(x_session_token=ADMIN_TOKEN)
    env_items = {str(item.get("role") or ""): item for item in (listed_env.get("items") or [])}
    _assert(errors, env_items.get("student", {}).get("configured") is True, "env student code not configured")
    _assert(errors, env_items.get("teacher", {}).get("configured") is True, "env teacher code not configured")
    _assert(errors, env_items.get("student", {}).get("source") == "env", "student source not env")
    public_options = json.dumps(preg.register_options(), ensure_ascii=False)
    for secret in (STUDENT_ENV, TEACHER_ENV, STUDENT_SET, TEACHER_SET, STUDENT_NEXT):
        _assert(errors, secret not in public_options, "public options leaked join code")

    pending_env = preg.register_student(
        _request(),
        {
            "join_code": STUDENT_ENV,
            "handle": "طالب-ب",
            "grade": "الأول متوسط",
            "class_label": "أ",
            "guardian_consent": True,
        },
    )
    _assert(errors, pending_env.get("status") == "pending_guardian", "env student not pending")
    reused_env = preg.register_student(
        _request(),
        {
            "join_code": STUDENT_ENV,
            "handle": "طالب-ج",
            "grade": "الثاني متوسط",
            "class_label": "ب",
            "guardian_consent": True,
        },
    )
    _assert(errors, reused_env.get("status") == "pending_guardian", "shared env code not reusable")
    _assert(errors, STUDENT_ENV not in json.dumps(pending_env, ensure_ascii=False), "register leaked join code")

    _set_shared("student", STUDENT_SET)
    _set_shared("teacher", TEACHER_SET)
    _expect_http(
        errors,
        "replaced env code rejected",
        400,
        lambda: preg.register_student(
            _request(),
            {
                "join_code": STUDENT_ENV,
                "handle": HANDLES["student"],
                "grade": "الأول متوسط",
                "class_label": "أ",
                "guardian_consent": True,
            },
        ),
    )
    rotated = preg.rotate_join_codes({"role": "student", "code": STUDENT_NEXT}, x_session_token=ADMIN_TOKEN)
    _assert(errors, rotated.get("configured") is True, "rotate did not store shared code")
    _expect_http(
        errors,
        "rotated shared code rejected",
        400,
        lambda: preg.register_student(
            _request(),
            {
                "join_code": STUDENT_SET,
                "handle": HANDLES["student"],
                "grade": "الأول متوسط",
                "class_label": "أ",
                "guardian_consent": True,
            },
        ),
    )
    student_code = STUDENT_NEXT
    guardian_code = _issue("guardian")
    teacher_code = TEACHER_SET
    expired_code = _issue("guardian")
    _expire_code(expired_code)

    hashes = _code_hashes()
    for plaintext in (student_code, guardian_code, teacher_code, expired_code):
        _assert(errors, plaintext not in hashes, "join code stored as hash column plaintext")
        _assert(errors, preg.hash_join_code(plaintext) in hashes, "join code hash missing")

    options = preg.register_options()
    _assert(errors, "الأول متوسط" in options.get("grades", []), "grade catalog")
    _assert(errors, "أ" in options.get("classes", []), "class catalog")
    quality = next((item for item in options.get("committees") or [] if item.get("key") == "achievement"), {})
    _assert(errors, quality.get("label") == "جودة", "quality label")
    _assert(errors, quality.get("bank_title") == "لجنة التحصيل الدراسي", "quality bank mapping")
    _assert(errors, quality.get("preview_label") == "جودة ← لجنة التحصيل الدراسي", "quality preview mapping")
    _assert(errors, len(options.get("committees") or []) == 4, "invented committee row")

    pending_student = preg.register_student(
        _request(),
        {
            "join_code": student_code,
            "handle": HANDLES["student"],
            "grade": "الثالث متوسط",
            "class_label": "أ",
            "guardian_consent": True,
        },
    )
    student_receipt = str(pending_student.get("receipt") or "")
    _assert(errors, pending_student.get("status") == "pending_guardian", "student not pending_guardian")

    pending_error = _expect_http(
        errors,
        "pending activate",
        403,
        lambda: preg.activate_request({"receipt": student_receipt}),
    )
    if pending_error is not None:
        _assert(errors, preg.UNAPPROVED in str(pending_error.detail), "pending detail")
    _expect_http(
        errors,
        "approve before guardian",
        409,
        lambda: preg.approve_request({"receipt": student_receipt}, x_session_token=ADMIN_TOKEN),
    )

    unknown = _status_body("reg_unknown_token_value_xxx")
    known = _status_body(student_receipt)
    _assert(errors, set(unknown.keys()) == set(known.keys()), "status key enumeration")
    _assert(errors, unknown.get("status") == "unknown", "unknown status")
    _assert(errors, unknown.get("kind") == "", "unknown kind leaked")
    _assert(errors, "items" not in unknown, "public status listed items")

    expired_error = _expect_http(
        errors,
        "expired code",
        400,
        lambda: preg.confirm_guardian(
            _request(),
            {"receipt": student_receipt, "join_code": expired_code},
        ),
    )
    if expired_error is not None:
        _assert(errors, preg.EXPIRED_CODE in str(expired_error.detail), "expired detail")

    guardian = preg.confirm_guardian(
        _request(),
        {"receipt": student_receipt, "join_code": guardian_code},
    )
    _assert(errors, guardian.get("status") == "pending_admin", "student not pending_admin")

    listed = preg.list_requests(x_session_token=ADMIN_TOKEN)
    listed_items = listed.get("items") or []
    _assert(errors, bool(listed_items), "admin list empty")
    shown_date = str(listed_items[0].get("created_at_ar") or "")
    _assert(errors, "هـ" in shown_date and "م" in shown_date, "created_at_ar missing dual calendars")
    _assert(errors, "\n" not in shown_date, "created_at_ar wrapped")
    _assert(errors, ":" not in shown_date, "created_at_ar still clock ISO")
    _assert(errors, any(ch in shown_date for ch in "٠١٢٣٤٥٦٧٨٩"), "created_at_ar missing eastern digits")
    _assert(
        errors,
        not any("0" <= ch <= "9" for ch in shown_date),
        "created_at_ar western digits",
    )

    approved_student = preg.approve_request(
        {
            "receipt": student_receipt,
            "assignment": {"grade": "الثالث متوسط", "class_label": "ب"},
        },
        x_session_token=ADMIN_TOKEN,
    )
    _assert(errors, approved_student.get("status") == "approved", "student not approved")
    _assert(errors, (approved_student.get("assignment") or {}).get("class_label") == "ب", "student class not adjusted")
    student_ok = preg.activate_request({"receipt": student_receipt})
    _assert(errors, student_ok.get("session") is False, "session issued before directory")

    pending_teacher = preg.register_teacher(
        _request(),
        {
            "join_code": teacher_code,
            "handle": HANDLES["teacher"],
            "specialty": "الرياضيات",
            "subjects": ["الرياضيات"],
            "grades": ["الثالث متوسط"],
            "classes": ["أ"],
            "committees": ["activity", "excellence"],
            "contact_label": "مكتب المعلمين",
            "privacy_ack": True,
        },
    )
    teacher_receipt = str(pending_teacher.get("receipt") or "")
    _assert(errors, pending_teacher.get("status") == "pending_admin", "teacher not pending_admin")
    _expect_http(
        errors,
        "pending teacher activate",
        403,
        lambda: preg.activate_request({"receipt": teacher_receipt}),
    )

    teacher_approve = preg.approve_request(
        {
            "receipt": teacher_receipt,
            "assignment": {
                "specialty": "الرياضيات",
                "subjects": ["الرياضيات"],
                "grades": ["الثاني متوسط", "الثالث متوسط"],
                "classes": ["أ", "ب"],
                "committees": ["activity", "guidance"],
            },
        },
        x_session_token=ADMIN_TOKEN,
    )
    _assert(errors, teacher_approve.get("status") == "approved", "teacher not approved")
    _assert(
        errors,
        (teacher_approve.get("assignment") or {}).get("committees") == ["activity", "guidance"],
        "teacher committees not adjusted",
    )
    teacher_ok = preg.activate_request({"receipt": teacher_receipt})
    _assert(errors, teacher_ok.get("ok") is True, "approved teacher activate")

    reject_code = teacher_code
    reject_reg = preg.register_teacher(
        _request(),
        {
            "join_code": reject_code,
            "handle": "معلم-ج",
            "specialty": "العلوم",
            "privacy_ack": True,
        },
    )
    reject_receipt = str(reject_reg.get("receipt") or "")
    rejected = preg.reject_request(
        {"receipt": reject_receipt, "reason": "نقص بيانات الصف"},
        x_session_token=ADMIN_TOKEN,
    )
    _assert(errors, rejected.get("status") == "rejected", "reject status")
    _expect_http(
        errors,
        "rejected activate",
        403,
        lambda: preg.activate_request({"receipt": reject_receipt}),
    )

    revoked = preg.revoke_request({"receipt": teacher_receipt}, x_session_token=ADMIN_TOKEN)
    _assert(errors, revoked.get("status") == "revoked", "revoke status")
    _expect_http(
        errors,
        "revoked activate",
        403,
        lambda: preg.activate_request({"receipt": teacher_receipt}),
    )

    actions = _audit_actions()
    for needed in ("request", "approve", "reject", "revoke", "guardian_confirm", "committee_promotion", "shared_code_set"):
        _assert(errors, needed in actions, f"audit missing {needed}")
    _assert(errors, actions.count("request") >= 3, "audit request count")
    _assert(errors, actions.count("approve") >= 2, "audit approve count")
    connection = preg.connect()
    try:
        try:
            connection.execute("UPDATE portal_audit_log SET action = 'x' WHERE id = 1")
            errors.append("audit update must abort")
        except sqlite3.Error:
            pass
        blob = str(
            connection.execute(
                "SELECT receipt, action, actor_kind, actor_hash, detail_json FROM portal_audit_log"
            ).fetchall()
        )
        for needle in ("1000000001", "1000000002"):
            if needle in blob:
                errors.append("audit stored directory identity")
                break
    finally:
        connection.close()

    counts = _counts()
    for name, value in counts.items():
        _assert(errors, value == 0, f"{name} grew to {value}")

    locked = None
    for _ in range(preg.MAX_ATTEMPTS):
        locked = _expect_http(
            errors,
            "bad join code",
            400,
            lambda: preg.register_teacher(
                _request(),
                {
                    "join_code": "NOTACODE",
                    "handle": HANDLES["teacher"],
                    "specialty": "الرياضيات",
                    "privacy_ack": True,
                },
            ),
        )
    _expect_http(
        errors,
        "rate limit",
        429,
        lambda: preg.register_teacher(
            _request(),
            {
                "join_code": "NOTACODE",
                "handle": HANDLES["teacher"],
                "specialty": "الرياضيات",
                "privacy_ack": True,
            },
        ),
    )
    if locked is not None:
        _assert(errors, preg.BAD_CODE in str(locked.detail), "bad code detail")

    html = (ROOT / "Print_Canvas" / "portal-register.html").read_text(encoding="utf-8")
    admin_html = (ROOT / "Print_Canvas" / "portal-register-admin.html").read_text(encoding="utf-8")
    js = (ROOT / "Print_Canvas" / "js" / "portal-register.js").read_text(encoding="utf-8")
    admin_js = (ROOT / "Print_Canvas" / "js" / "portal-register-admin.js").read_text(encoding="utf-8")
    css = (ROOT / "Print_Canvas" / "css" / "portal-register.css").read_text(encoding="utf-8")
    aj_html = (ROOT / "Print_Canvas" / "app-journey.html").read_text(encoding="utf-8")
    aj_js = (ROOT / "Print_Canvas" / "js" / "app-journey-planning.js").read_text(encoding="utf-8")
    api_src = (ROOT / "Core_Engine" / "portal_registration_api.py").read_text(encoding="utf-8")
    for blob, label in ((html, "html"), (admin_html, "admin-html"), (js, "js"), (admin_js, "admin-js"), (css, "css")):
        _assert(errors, "localStorage" not in blob, f"{label} persists in the browser store")
        _assert(errors, "doc-official-header" not in blob, f"{label} uses official header")
    _assert(errors, "localStorage." not in aj_html and "localStorage[" not in aj_html, "aj-html persists in the browser store")
    _assert(errors, "localStorage." not in aj_js and "localStorage[" not in aj_js, "aj-js persists in the browser store")
    _assert(errors, "doc-official-header" not in aj_html and "doc-official-header" not in aj_js, "journey uses official header")
    _assert(errors, "PORTAL_JOIN_CODE_STUDENT" in api_src and "PORTAL_JOIN_CODE_TEACHER" in api_src, "env names missing")
    _assert(errors, "portal_join_settings" in api_src, "settings table missing")
    _assert(errors, "require_principal" in api_src, "admin session not using access.require_principal")
    _assert(errors, "SHARED_DEFAULT" not in api_src, "hardcoded shared default remains")
    _assert(errors, 'source": "default"' not in api_src and "source': 'default'" not in api_src, "default source branch remains")
    _assert(errors, 'id="aj-join-codes-form"' in aj_html, "signed-in join form missing")
    _assert(errors, 'id="aj-join-teacher"' in aj_html and 'id="aj-join-student"' in aj_html, "signed-in join fields missing")
    _assert(errors, "/api/portal/register/admin/codes" in aj_js, "signed-in join api missing")
    _assert(errors, 'id="shared-code-form"' in admin_html, "admin shared form missing")
    _assert(errors, "shared-teacher" in admin_html and "shared-student" in admin_html, "admin shared fields missing")
    for secret in (STUDENT_ENV, TEACHER_ENV, STUDENT_SET, TEACHER_SET, STUDENT_NEXT):
        _assert(errors, secret not in html and secret not in admin_html, "public html contains join code")
        _assert(errors, secret not in js and secret not in admin_js, "public js contains join code")
        _assert(errors, secret not in aj_html and secret not in aj_js, "admin journey contains join code")
    _assert(errors, 'dir="rtl"' in html and 'dir="rtl"' in admin_html, "rtl missing")
    _assert(errors, "wash-board" in html, "register missing wash-board")
    _assert(errors, "toEastern" in js and "٠١٢٣٤٥٦٧٨٩" in js, "eastern numerals missing")
    _assert(errors, "العودة" in html and "العودة" in admin_html, "return button missing")
    _assert(errors, "المملكة العربية السعودية" in html, "identity column missing")
    _assert(errors, "student-class" in html and "guardian_consent" in html, "student class/consent missing")
    _assert(errors, "teacher-committees" in html and "privacy_ack" in html, "teacher committees/privacy missing")
    _assert(errors, "reg-privacy-note" in html, "privacy note missing")
    _assert(errors, "preview-panel" in admin_html and "reject-reason" in admin_html, "admin preview missing")
    _assert(errors, "جودة ← لجنة التحصيل الدراسي" in admin_js or "preview_label" in admin_js, "quality map missing in preview")
    _assert(errors, "reg-actions-cell" in admin_js and "reg-actions-cell" in css, "actions cell missing")
    _assert(errors, 'createElement("bdi")' in admin_js and 'setAttribute("dir", "rtl")' in admin_js, "date dir missing")
    _assert(errors, "reg-date-cell" in admin_js and "reg-date-part" in admin_js, "date cell split missing")
    _assert(errors, ".reg-date-cell" in css and "white-space: nowrap" in css, "date nowrap missing")
    _assert(errors, "login-sheet-admin" in admin_html, "admin sheet width missing")
    _assert(errors, ".reg-date" in css and "unicode-bidi: isolate" in css, "date isolate missing")

    app_py = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    _assert(errors, app_py.count('"portal_registration_api"') == 1, "router registration missing or duplicated")
    _assert(errors, '"trial_admin_api",\n    "portal_registration_api",' in app_py, "router not in optional list")
    this_src = Path(__file__).read_text(encoding="utf-8")
    host = "Core_Engine" + ".app"
    _assert(errors, ("from " + host) not in this_src, "test imported the host app")
    _assert(errors, ("import " + host) not in this_src, "test imported the host app module")

    after = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    for path, digest in before.items():
        _assert(errors, after.get(path) == digest, f"forbidden file changed {path}")
    if live_before and LIVE.is_file() and _sha(LIVE) != live_before:
        errors.append("live school_1059.db was written")
    if TEMP_DB.resolve() == LIVE.resolve():
        errors.append("test used live db path")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
