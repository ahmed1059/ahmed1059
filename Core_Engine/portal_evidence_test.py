# اختبار معزول لبوابة الشواهد — قاعدة ومجلد مؤقتان، بلا 8060 وبلا school_1059.db.
from __future__ import annotations

import hashlib
import io
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIVE = ROOT / "School_Data" / "school_1059.db"
TEMP_DIR = Path(tempfile.mkdtemp(prefix="pev-unit-"))
TEMP_DB = TEMP_DIR / "isolated.db"
TEMP_STORE = TEMP_DIR / "store"
os.environ["DATABASE_PATH"] = str(TEMP_DB)
os.environ["PORTAL_EVIDENCE_DB"] = str(TEMP_DB)
os.environ["PORTAL_EVIDENCE_STORE"] = ""
os.environ["PORTAL_EVIDENCE_MAX_BYTES"] = "4096"
os.environ["PORTAL_EVIDENCE_COLD_DAYS"] = "1"
os.environ.pop("PORT", None)

from fastapi import HTTPException
from PIL import Image

from Core_Engine import portal_evidence_api as pev

FORBIDDEN_FILES = (
    "Print_Canvas/js/erp-nav.js",
    "Print_Canvas/js/erp-suite.js",
    "Print_Canvas/dashboard.html",
    "Print_Canvas/js/dashboard.js",
    "Print_Canvas/js/official-frame-core.js",
    "School_Data/school_1059.db",
)
SECRET_NAMES = (
    "APP_HMAC_SECRET",
    "HMAC_SECRET",
    "SAAD_HMAC_SECRET",
    "SESSION_HMAC_SECRET",
)
ADMIN_TOKEN = "pev-admin-token"
STAFF_TOKEN = "pev-staff-token"
OWNER_TOKEN = "pev-owner-token"
STANDARD_TOKEN = "pev-standard-token"
TINY_PDF = (
    b"%PDF-1.1\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 3 3]>>endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
    b"0000000058 00000 n \n0000000115 00000 n \n"
    b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF\n"
)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jpeg(exif: bool = False, size: int = 24) -> bytes:
    image = Image.new("RGB", (size, size), (12, 90, 80))
    buf = io.BytesIO()
    if exif:
        meta = Image.Exif()
        meta[271] = "UNITCAM"
        image.save(buf, format="JPEG", quality=95, exif=meta)
    else:
        image.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def _seed() -> None:
    connection = pev.connect(migrate=False)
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
            CREATE TABLE IF NOT EXISTS committee_seat (
                committee_id TEXT NOT NULL,
                national_id TEXT NOT NULL,
                seat TEXT NOT NULL,
                PRIMARY KEY (committee_id, national_id)
            );
            """
        )
        created = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000001', '', 'مدير المدرسة', '', 1)"
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000002', '', 'معلم', '', 1)"
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000003', '', 'معلم', '', 1)"
        )
        connection.execute(
            "INSERT INTO users(national_id, name, role, password_hash, is_active) VALUES ('1000000004', '', '1-4-1-1', '', 1)"
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000001', ?, 0)",
            (ADMIN_TOKEN, created),
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000002', ?, 0)",
            (STAFF_TOKEN, created),
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000003', ?, 0)",
            (OWNER_TOKEN, created),
        )
        connection.execute(
            "INSERT INTO auth_sessions(token, national_id, created_at, limited) VALUES (?, '1000000004', ?, 0)",
            (STANDARD_TOKEN, created),
        )
        connection.execute(
            "INSERT INTO committee_seat(committee_id, national_id, seat) VALUES ('achievement', '1000000003', 'member')"
        )
        connection.commit()
    finally:
        connection.close()


def _actor(token: str) -> dict:
    return pev._require_session(token)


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


def _counts() -> dict[str, int]:
    connection = pev.connect(migrate=False)
    try:
        out = {}
        for table in ("noor_students", "noor_staff"):
            out[table] = int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        return out
    finally:
        connection.close()


def _audit_actions() -> list[tuple[str, str]]:
    connection = pev.connect()
    try:
        rows = connection.execute(
            "SELECT action, result FROM portal_evidence_audit ORDER BY id"
        ).fetchall()
        return [(str(row[0]), str(row[1])) for row in rows]
    finally:
        connection.close()


def _enable_store() -> None:
    TEMP_STORE.mkdir(parents=True, exist_ok=True)
    os.environ["PORTAL_EVIDENCE_STORE"] = str(TEMP_STORE)


def _disable_store() -> None:
    os.environ["PORTAL_EVIDENCE_STORE"] = ""
    pev._SIGN_CACHE.clear()


def main() -> int:
    errors: list[str] = []
    before = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    live_before = _sha(LIVE) if LIVE.is_file() else ""
    _seed()

    routes = {getattr(route, "path", "") for route in pev.router.routes}
    for path in (
        "/api/portal/evidence",
        "/api/portal/evidence/options",
        "/api/portal/evidence/item",
        "/api/portal/evidence/file",
    ):
        _assert(errors, path in routes, f"missing route {path}")

    _expect_http(
        errors,
        "options without session while disabled",
        401,
        lambda: pev.evidence_options(x_session_token=""),
    )
    _expect_http(
        errors,
        "save without session while disabled",
        401,
        lambda: pev.evidence_item(evidence_id="ev_none", x_session_token=""),
    )
    _expect_http(
        errors,
        "options disabled with session",
        503,
        lambda: pev.evidence_options(x_session_token=ADMIN_TOKEN),
    )
    _expect_http(
        errors,
        "list disabled with session",
        503,
        lambda: pev.evidence_list(academic_year="1448-1449", committee="achievement", x_session_token=ADMIN_TOKEN),
    )
    _expect_http(
        errors,
        "save disabled with session",
        503,
        lambda: pev.store_evidence(
            data=_jpeg(),
            filename="shot.jpg",
            academic_year="1448-1449",
            committee="جودة",
            actor=_actor(ADMIN_TOKEN),
            is_test=True,
        ),
    )
    connection = pev.connect(migrate=False)
    try:
        _assert(errors, not pev.tables_present(connection), "tables created while store empty")
    finally:
        connection.close()
    _assert(errors, not any(TEMP_STORE.rglob("*")), "store files written while disabled")

    _enable_store()
    _expect_http(errors, "options without session", 401, lambda: pev.evidence_options(x_session_token=""))
    _expect_http(errors, "list without session", 401, lambda: pev.evidence_list(academic_year="1448-1449", committee="achievement", x_session_token=""))
    _expect_http(errors, "item without session", 401, lambda: pev.evidence_item(evidence_id="ev_missing", x_session_token=""))
    _expect_http(errors, "file without session", 401, lambda: pev.evidence_file(ticket="v1.x", x_session_token=""))
    _expect_http(
        errors,
        "staff list unauthorized",
        403,
        lambda: pev.evidence_list(academic_year="1448-1449", committee="achievement", x_session_token=STAFF_TOKEN),
    )
    _expect_http(
        errors,
        "staff save unauthorized",
        403,
        lambda: pev.store_evidence(
            data=_jpeg(),
            filename="shot.jpg",
            academic_year="1448-1449",
            committee="achievement",
            actor=_actor(STAFF_TOKEN),
            is_test=True,
        ),
    )

    known_date = pev.display_when("2026-08-30T12:00:00+00:00")
    _assert(
        errors,
        known_date == "١٧ ربيع الأول ١٤٤٨هـ ٣٠ أغسطس ٢٠٢٦م",
        f"umm al-qura display {known_date!r}",
    )
    _assert(errors, pev.display_when("") == "", "empty date invented")
    _assert(errors, pev.display_when("not-a-date") == "", "invalid date invented")

    options = pev.evidence_options(x_session_token=ADMIN_TOKEN)
    quality = next((item for item in options.get("committees") or [] if item.get("key") == "achievement"), {})
    _assert(errors, quality.get("alias") == "جودة", "quality alias")
    _assert(errors, quality.get("label") == "جودة ← لجنة التحصيل الدراسي", "quality mapping")
    _assert(errors, quality.get("title") == "لجنة التحصيل الدراسي", "quality title")
    _assert(errors, len(options.get("committees") or []) == 10, "invented committee")
    _assert(errors, "جودة" not in {item.get("key") for item in options.get("committees") or []}, "quality key added")
    _assert(errors, options.get("school") == "S-40341", "school code")

    oversized = b"%PDF-1.4\n" + (b"0" * (pev.max_bytes() + 8))
    _expect_http(
        errors,
        "oversize save",
        400,
        lambda: pev.store_evidence(
            data=oversized,
            filename="big.pdf",
            academic_year="1448-1449",
            committee="achievement",
            actor=_actor(ADMIN_TOKEN),
            is_test=True,
        ),
    )
    _expect_http(
        errors,
        "bad mime",
        400,
        lambda: pev.store_evidence(
            data=b"not-an-image",
            filename="note.txt",
            academic_year="1448-1449",
            committee="achievement",
            actor=_actor(ADMIN_TOKEN),
            is_test=True,
        ),
    )
    _expect_http(
        errors,
        "list without ladder",
        400,
        lambda: pev.list_evidence(academic_year="1448-1449", actor=_actor(ADMIN_TOKEN)),
    )
    _expect_http(
        errors,
        "pii filename",
        400,
        lambda: pev.store_evidence(
            data=_jpeg(),
            filename="user@school.edu.jpg",
            academic_year="1448-1449",
            committee="achievement",
            actor=_actor(ADMIN_TOKEN),
            is_test=True,
        ),
    )

    original = _jpeg(exif=True, size=64)
    _assert(errors, b"UNITCAM" in original or b"Exif" in original, "fixture missing exif marker")
    saved = pev.store_evidence(
        data=original,
        filename="shot.jpg",
        academic_year="1448-1449",
        committee="جودة",
        standard_or_indicator="1-4-1-1",
        class_or_activity="الثالث متوسط-أ",
        actor=_actor(ADMIN_TOKEN),
        is_test=True,
    )
    _assert(errors, saved.get("committee") == "achievement", "quality did not map to achievement")
    _assert(errors, saved.get("committee_label") == "جودة ← لجنة التحصيل الدراسي", "quality label")
    _assert(errors, saved.get("school") == "S-40341", "saved school")
    _assert(errors, saved.get("status_ar") == "نشط", "status arabic")
    _assert(errors, "هـ" in str(saved.get("created_at_ar") or "") and "م" in str(saved.get("created_at_ar") or ""), "dual date")
    _assert(errors, "\n" not in str(saved.get("created_at_ar") or ""), "date wrapped")
    evidence_id = str(saved.get("evidence_id") or "")
    object_key = str(saved.get("object_key") or "")
    digest = str(saved.get("sha256") or "")
    stored_path = TEMP_STORE / "objects" / object_key
    _assert(errors, stored_path.is_file(), "file not outside db")
    stored_bytes = stored_path.read_bytes()
    _assert(errors, hashlib.sha256(stored_bytes).hexdigest() == digest, "hash not after processing")
    _assert(errors, b"UNITCAM" not in stored_bytes, "exif not stripped")
    _assert(errors, stored_bytes.startswith(b"\xff\xd8\xff"), "processed image not jpeg")
    connection = pev.connect()
    try:
        blob = connection.execute("SELECT * FROM portal_evidence_meta").fetchone()
        _assert(errors, blob is not None and not any(isinstance(blob[key], bytes) and len(blob[key]) > 64 for key in blob.keys()), "file blob in db")
        _assert(errors, str(blob["sha256"]) == digest, "meta hash")
        _assert(errors, str(blob["object_key"]) == object_key, "meta object key")
    finally:
        connection.close()

    listed = pev.list_evidence(
        academic_year="1448-1449",
        committee="achievement",
        class_or_activity="الثالث متوسط-أ",
        evidence_id=evidence_id,
        actor=_actor(ADMIN_TOKEN),
    )
    _assert(errors, listed.get("count") == 1, "bounded retrieve miss")
    _assert(errors, listed["items"][0]["evidence_id"] == evidence_id, "retrieve id")
    owner_list = pev.list_evidence(
        academic_year="1448-1449",
        committee="achievement",
        actor=_actor(OWNER_TOKEN),
    )
    _assert(errors, owner_list.get("count") == 1, "committee owner retrieve")
    _expect_http(
        errors,
        "committee owner other committee",
        403,
        lambda: pev.list_evidence(academic_year="1448-1449", committee="activity", actor=_actor(OWNER_TOKEN)),
    )
    standard_list = pev.list_evidence(
        academic_year="1448-1449",
        standard_or_indicator="1-4-1-1",
        actor=_actor(STANDARD_TOKEN),
    )
    _assert(errors, standard_list.get("count") == 1, "standard owner retrieve")
    _expect_http(
        errors,
        "staff item unauthorized",
        403,
        lambda: pev.get_evidence(evidence_id, _actor(STAFF_TOKEN)),
    )
    _expect_http(
        errors,
        "staff unknown id",
        403,
        lambda: pev.get_evidence("ev_not_a_real_id_value", _actor(STAFF_TOKEN)),
    )

    pdf_saved = pev.store_evidence(
        data=TINY_PDF,
        filename="minute.pdf",
        academic_year="1448-1449",
        committee="achievement",
        class_or_activity="نشاط طلابي",
        status="closed",
        actor=_actor(ADMIN_TOKEN),
        is_test=True,
    )
    connection = pev.connect()
    try:
        past = (datetime.now(timezone.utc) - timedelta(days=3)).replace(microsecond=0).isoformat()
        connection.execute(
            "UPDATE portal_evidence_meta SET created_at = ? WHERE evidence_id = ?",
            (past, pdf_saved["evidence_id"]),
        )
        connection.commit()
        moved = pev.apply_cold_retention(connection, TEMP_STORE)
        connection.commit()
        _assert(errors, moved >= 1, "cold archive did not move closed row")
        status = connection.execute(
            "SELECT status FROM portal_evidence_meta WHERE evidence_id = ?",
            (pdf_saved["evidence_id"],),
        ).fetchone()
        _assert(errors, status is not None and str(status[0]) == "archived", "cold status")
    finally:
        connection.close()
    cold_path = TEMP_STORE / "cold" / str(pdf_saved["object_key"])
    hot_path = TEMP_STORE / "objects" / str(pdf_saved["object_key"])
    _assert(errors, cold_path.is_file(), "cold file missing")
    _assert(errors, not hot_path.is_file(), "hot file remained after cold")

    item = pev.get_evidence(evidence_id, _actor(ADMIN_TOKEN))
    ticket = str((item.get("access") or {}).get("ticket") or "")
    _assert(errors, bool(ticket), "signed ticket missing")
    response = pev.download_evidence(ticket, _actor(ADMIN_TOKEN))
    downloaded = Path(str(response.path)).read_bytes()
    _assert(errors, hashlib.sha256(downloaded).hexdigest() == digest, "download hash mismatch")
    _expect_http(
        errors,
        "staff download",
        403,
        lambda: pev.evidence_file(ticket=ticket, x_session_token=STAFF_TOKEN),
    )
    expired = ticket.split(".")
    if len(expired) == 5:
        expired[2] = "1"
        _expect_http(
            errors,
            "expired ticket",
            403,
            lambda: pev.evidence_file(ticket=".".join(expired), x_session_token=ADMIN_TOKEN),
        )
    _expect_http(
        errors,
        "download without session",
        401,
        lambda: pev.evidence_file(ticket=ticket, x_session_token=""),
    )

    actions = _audit_actions()
    _assert(errors, ("download", "ok") in actions, "download audit missing")
    _assert(errors, ("download", "denied") in actions, "denied download audit missing")
    _assert(errors, ("save", "ok") in actions, "save audit missing")
    connection = pev.connect()
    try:
        try:
            connection.execute("UPDATE portal_evidence_audit SET action = 'x' WHERE id = 1")
            errors.append("audit update must abort")
        except sqlite3.Error:
            pass
        try:
            connection.execute("DELETE FROM portal_evidence_audit WHERE id = 1")
            errors.append("audit delete must abort")
        except sqlite3.Error:
            pass
        blob = str(
            connection.execute(
                "SELECT evidence_id, action, actor_kind, actor_hash, result, detail_json FROM portal_evidence_audit"
            ).fetchall()
        )
        for needle in ("1000000001", "1000000002", "1000000003", "مدير المدرسة"):
            if needle in blob:
                errors.append("audit stored directory identity")
                break
        audit_before = int(connection.execute("SELECT COUNT(*) FROM portal_evidence_audit").fetchone()[0])
    finally:
        connection.close()

    purged = pev.purge_test_data()
    _assert(errors, purged.get("removed") >= 1, "test purge empty")
    _assert(errors, not stored_path.is_file(), "test file remained")
    connection = pev.connect()
    try:
        left = int(connection.execute("SELECT COUNT(*) FROM portal_evidence_meta").fetchone()[0])
        audit_after = int(connection.execute("SELECT COUNT(*) FROM portal_evidence_audit").fetchone()[0])
        _assert(errors, left == 0, "test meta remained")
        _assert(errors, audit_after >= audit_before, "audit deleted with files")
    finally:
        connection.close()

    counts = _counts()
    for name, value in counts.items():
        _assert(errors, value == 0, f"{name} grew to {value}")

    html = (ROOT / "Print_Canvas" / "portal-evidence.html").read_text(encoding="utf-8")
    js = (ROOT / "Print_Canvas" / "js" / "portal-evidence.js").read_text(encoding="utf-8")
    css = (ROOT / "Print_Canvas" / "css" / "portal-evidence.css").read_text(encoding="utf-8")
    api_src = (ROOT / "Core_Engine" / "portal_evidence_api.py").read_text(encoding="utf-8")
    test_src = Path(__file__).read_text(encoding="utf-8")
    for blob, label in ((html, "html"), (js, "js"), (css, "css"), (api_src, "api")):
        _assert(errors, "localStorage" not in blob, f"{label} persists in the browser store")
        _assert(errors, "doc-official-header" not in blob, f"{label} uses official header")
        for secret in SECRET_NAMES:
            if secret in blob and label != "api":
                errors.append(f"{label} names host secret")
        _assert(errors, "8060" not in blob, f"{label} uses live port")
    for secret in SECRET_NAMES:
        _assert(errors, secret not in api_src, "api names host secret")
        _assert(errors, secret in test_src, "test lost secret denylist")
    _assert(errors, 'dir="rtl"' in html, "rtl missing")
    _assert(errors, "wash-board" in html, "missing wash-board")
    _assert(errors, "العودة" in html, "return button missing")
    _assert(errors, "حفظ" in html and "إلغاء" in html, "save/cancel missing")
    _assert(errors, "المملكة العربية السعودية" in html, "identity column missing")
    _assert(errors, "وزارة التعليم" in html, "identity ministry missing")
    _assert(errors, "الإدارة العامة للتعليم بمنطقة المدينة المنورة" in html, "identity admin missing")
    _assert(errors, "متوسطة سعد بن الربيع الأنصاري" in html, "identity school missing")
    _assert(errors, "toEastern" in js and "٠١٢٣٤٥٦٧٨٩" in js, "eastern numerals missing")
    _assert(errors, 'createElement("bdi")' in js, "date dir missing")
    _assert(errors, ".pev-date-cell" in css and "white-space: nowrap" in css, "date nowrap missing")
    _assert(errors, "portal_evidence_meta" in api_src and "portal_evidence_audit" in api_src, "tables missing")
    _assert(errors, "PORTAL_EVIDENCE_STORE" in api_src, "store env missing")
    _assert(errors, "S-40341" in api_src, "school code missing")

    app_py = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    _assert(errors, app_py.count('"portal_evidence_api"') == 1, "router registration missing or duplicated")
    _assert(errors, '"portal_registration_api",\n    "portal_evidence_api",' in app_py, "router not in optional list")
    host = "Core_Engine" + ".app"
    _assert(errors, ("from " + host) not in test_src, "test imported the host app")
    _assert(errors, ("import " + host) not in test_src, "test imported the host app module")

    after = {path: _sha(ROOT / path) for path in FORBIDDEN_FILES if (ROOT / path).is_file()}
    for path, digest in before.items():
        _assert(errors, after.get(path) == digest, f"forbidden file changed {path}")
    if live_before and LIVE.is_file() and _sha(LIVE) != live_before:
        errors.append("live school_1059.db was written")
    if TEMP_DB.resolve() == LIVE.resolve():
        errors.append("test used live db path")

    _disable_store()

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
