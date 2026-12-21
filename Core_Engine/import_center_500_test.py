# تشخيص 500 مركز الاستيراد — قاعدة مؤقتة بلا 8060 وبلا school_1059.db
# تشغيل: python3 -m Core_Engine.import_center_500_test
from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "School_Data" / "school_1059.db"
SNAPSHOT = ROOT / "data" / "trial-school.db"


async def _http(app, method: str, path: str, token: str, body: bytes = b"", content_type: str | None = None):
    messages: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        messages.append(message)

    headers = [
        (b"host", b"127.0.0.1"),
        (b"x-session-token", token.encode()),
        (b"accept", b"application/json"),
    ]
    if content_type:
        headers.append((b"content-type", content_type.encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 9),
        "server": ("127.0.0.1", 18069),
    }
    await app(scope, receive, send)
    start = next((m for m in messages if m.get("type") == "http.response.start"), None)
    payload = b"".join(m.get("body", b"") for m in messages if m.get("type") == "http.response.body")
    return (start.get("status") if start else None), payload


def _reload(db: Path):
    os.environ["DATABASE_PATH"] = str(db)
    os.environ.pop("PORTAL_EVIDENCE_STORE", None)
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    from Core_Engine.app import app
    from Core_Engine.database import DB_PATH

    if Path(DB_PATH).resolve() != db.resolve():
        raise RuntimeError("DATABASE_PATH mismatch")
    if LIVE.exists() and Path(DB_PATH).resolve() == LIVE.resolve():
        raise RuntimeError("must not use school_1059.db")
    return app


def _principal_session(connection: sqlite3.Connection) -> str:
    from Core_Engine.access import prepare_access

    prepare_access(connection)
    row = connection.execute(
        "SELECT national_id FROM users WHERE role LIKE '%مدير%' LIMIT 1"
    ).fetchone()
    if not row:
        connection.execute(
            "INSERT INTO users (national_id, name, role, password_hash) VALUES (?,?,?,?)",
            ("id-1", "مدير اختبار", "مدير المدرسة", "x"),
        )
        nid = "id-1"
    else:
        nid = row[0]
    token = secrets.token_urlsafe(24)
    moment = datetime.now().replace(microsecond=0).isoformat(sep=" ")
    connection.execute(
        "INSERT INTO auth_sessions (token, national_id, created_at, limited) VALUES (?,?,?,0)",
        (token, nid, moment),
    )
    connection.commit()
    return token


def _drop_column(db: Path, table: str, column: str) -> None:
    connection = sqlite3.connect(db)
    info = list(connection.execute(f"PRAGMA table_info({table})"))
    keep = [row for row in info if row[1] != column]
    cols = ", ".join(row[1] for row in keep)
    defs = []
    for row in keep:
        part = f"{row[1]} {row[2]}" if row[2] else row[1]
        if row[5]:
            part += " PRIMARY KEY"
        defs.append(part)
    connection.execute(f"ALTER TABLE {table} RENAME TO {table}_old")
    connection.execute(f"CREATE TABLE {table} ({', '.join(defs)})")
    connection.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM {table}_old")
    connection.execute(f"DROP TABLE {table}_old")
    connection.commit()
    connection.close()


def _multipart(fields: list[tuple[str, str]], files: list[tuple[str, str, bytes, str]]):
    boundary = "----importCenterTest"
    chunks: list[bytes] = []
    for key, value in fields:
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode()
        )
    for name, filename, data, ctype in files:
        header = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; "
            f"filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n"
        ).encode()
        chunks.append(header + data + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _xlsx_type() -> str:
    return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _one_third_sheet(path: Path, national_id: str) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "ثالث متوسط-1"
    sheet["A1"] = "الصف"
    sheet["B1"] = "ثالث متوسط"
    sheet["A2"] = "الفصل"
    sheet["B2"] = "1"
    sheet["A3"] = "اسم الطالب"
    sheet["B3"] = "رقم الهوية"
    sheet["C3"] = "تاريخ الميلاد"
    sheet["A4"] = "ثالث متوسط"
    sheet["B4"] = national_id
    sheet["C4"] = datetime(2012, 1, 15)
    workbook.save(path)


def _staff_sheet(path: Path, rows: list[tuple]) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["الاسم", "رقم الهوية", "الوظيفة"])
    for national_id, name, role in rows:
        label = (name or "").strip() or (role or "").strip() or national_id
        sheet.append([label, national_id, role or ""])
    workbook.save(path)


def _assert_json_ok(errors: list[str], label: str, status, body: bytes) -> dict:
    if status != 200 or b"Internal Server Error" in body:
        errors.append(f"{label}: expected 200 json, got {status} {body[:120]!r}")
        return {}
    try:
        return json.loads(body.decode("utf-8"))
    except json.JSONDecodeError:
        errors.append(f"{label}: body is not json {body[:80]!r}")
        return {}


def main() -> int:
    errors: list[str] = []
    if os.environ.get("PORTAL_EVIDENCE_STORE"):
        errors.append("PORTAL_EVIDENCE_STORE must stay unset")
    if not SNAPSHOT.is_file():
        print("FAIL")
        print("- trial-school.db missing")
        return 1
    tmp = Path(os.environ.get("TMPDIR") or "/tmp") / f"import-center-500-{secrets.token_hex(4)}"
    tmp.mkdir(parents=True, exist_ok=True)

    miss = tmp / "no-is-deleted.db"
    shutil.copyfile(SNAPSHOT, miss)
    _drop_column(miss, "noor_students", "is_deleted")
    conn = sqlite3.connect(miss)
    token_miss = _principal_session(conn)
    conn.close()
    app = _reload(miss)
    status, body = asyncio.run(_http(app, "GET", "/api/session/import-center/snapshot", token_miss))
    snap_miss = _assert_json_ok(errors, "snapshot missing is_deleted", status, body)
    if snap_miss and int(snap_miss.get("students") or 0) != 347:
        errors.append(f"snapshot missing is_deleted students {snap_miss.get('students')}")

    seed = tmp / "trial-copy.db"
    shutil.copyfile(SNAPSHOT, seed)
    conn = sqlite3.connect(seed)
    token = _principal_session(conn)
    before_students = int(
        conn.execute("SELECT COUNT(*) FROM noor_students WHERE COALESCE(is_deleted,0)=0").fetchone()[0]
    )
    before_staff = int(
        conn.execute("SELECT COUNT(*) FROM noor_staff WHERE COALESCE(is_deleted,0)=0").fetchone()[0]
    )
    third = conn.execute(
        """
        SELECT national_id FROM noor_students
        WHERE grade = 'ثالث متوسط' AND classroom = '1' AND COALESCE(is_deleted,0)=0
        LIMIT 1
        """
    ).fetchone()
    staff_rows = list(
        conn.execute(
            "SELECT national_id, name, role FROM noor_staff WHERE COALESCE(is_deleted,0)=0"
        )
    )
    conn.close()
    if before_students != 347:
        errors.append(f"seed students expected 347 got {before_students}")
    if before_staff != 35:
        errors.append(f"seed staff expected 35 got {before_staff}")
    if not third:
        errors.append("seed missing ثالث متوسط / 1")

    app = _reload(seed)
    status, body = asyncio.run(_http(app, "GET", "/api/session/import-center/snapshot", token))
    snap = _assert_json_ok(errors, "snapshot trial", status, body)
    preview_row = None
    for row in snap.get("classes") or []:
        if row.get("grade") == "ثالث متوسط" and str(row.get("classroom") or "") == "1":
            preview_row = row
            break
    if not preview_row:
        errors.append("snapshot missing ثالث متوسط classroom 1")
    elif int(preview_row.get("count") or 0) != 1:
        errors.append(f"snapshot ثالث متوسط/1 count expected 1 got {preview_row.get('count')}")

    students_xlsx = tmp / "third-one.xlsx"
    _one_third_sheet(students_xlsx, third[0] if third else "id-100")
    raw_students = students_xlsx.read_bytes()
    body_bytes, ctype = _multipart(
        [("kind", "students")],
        [("files", "students.xlsx", raw_students, _xlsx_type())],
    )
    status, body = asyncio.run(
        _http(app, "POST", "/api/session/import-center/analyze", token, body=body_bytes, content_type=ctype)
    )
    analyzed = _assert_json_ok(errors, "analyze students", status, body)
    analyze_row = None
    for row in analyzed.get("distribution") or analyzed.get("classes") or []:
        if row.get("grade") == "ثالث متوسط" and str(row.get("classroom") or "") == "1":
            analyze_row = row
            break
    if not analyze_row:
        errors.append("analyze missing ثالث متوسط classroom 1")
    elif int(analyze_row.get("count") or 0) != 1:
        errors.append(f"analyze ثالث متوسط/1 count expected 1 got {analyze_row.get('count')}")
    student_token = analyzed.get("token") or ""
    if student_token:
        commit_body = json.dumps({"token": student_token, "tokens": [student_token]}).encode()
        status, body = asyncio.run(
            _http(
                app,
                "POST",
                "/api/session/import-center/commit",
                token,
                body=commit_body,
                content_type="application/json",
            )
        )
        committed = _assert_json_ok(errors, "commit students", status, body)
        if int(committed.get("inserted") or 0) != 0:
            errors.append(f"student commit inserted {committed.get('inserted')}")

    staff_xlsx = tmp / "GetEmployeeDataList_معلم.xlsx"
    _staff_sheet(staff_xlsx, staff_rows)
    raw_staff = staff_xlsx.read_bytes()
    body_bytes, ctype = _multipart(
        [("kind", "teachers")],
        [("files", "GetEmployeeDataList_معلم.xlsx", raw_staff, _xlsx_type())],
    )
    status, body = asyncio.run(
        _http(app, "POST", "/api/session/import-center/analyze", token, body=body_bytes, content_type=ctype)
    )
    staff_analyzed = _assert_json_ok(errors, "analyze teachers", status, body)
    staff_token = staff_analyzed.get("token") or ""
    if staff_token:
        commit_body = json.dumps({"token": staff_token, "tokens": [staff_token]}).encode()
        status, body = asyncio.run(
            _http(
                app,
                "POST",
                "/api/session/import-center/commit",
                token,
                body=commit_body,
                content_type="application/json",
            )
        )
        staff_committed = _assert_json_ok(errors, "commit teachers", status, body)
        if int(staff_committed.get("inserted") or 0) != 0:
            errors.append(f"staff commit inserted {staff_committed.get('inserted')}")

    conn = sqlite3.connect(seed)
    after_students = int(
        conn.execute("SELECT COUNT(*) FROM noor_students WHERE COALESCE(is_deleted,0)=0").fetchone()[0]
    )
    after_staff = int(
        conn.execute("SELECT COUNT(*) FROM noor_staff WHERE COALESCE(is_deleted,0)=0").fetchone()[0]
    )
    conn.close()
    if after_students != 347:
        errors.append(f"students duplicated: {after_students}")
    if after_staff != 35:
        errors.append(f"staff duplicated: {after_staff}")

    no_staff = tmp / "no-staff.db"
    shutil.copyfile(SNAPSHOT, no_staff)
    conn = sqlite3.connect(no_staff)
    conn.execute("DROP TABLE noor_staff")
    conn.execute(
        """
        CREATE TABLE noor_staff (
            national_id TEXT PRIMARY KEY,
            name TEXT,
            mobile TEXT,
            specialty TEXT,
            role TEXT,
            updated_at TEXT
        )
        """
    )
    token_ns = _principal_session(conn)
    conn.close()
    app_ns = _reload(no_staff)
    status, body = asyncio.run(_http(app_ns, "GET", "/api/session/import-center/snapshot", token_ns))
    _assert_json_ok(errors, "snapshot no staff table", status, body)
    body_bytes, ctype = _multipart(
        [("kind", "matrix")],
        [("files", "students.xlsx", raw_students, _xlsx_type())],
    )
    status, body = asyncio.run(
        _http(app_ns, "POST", "/api/session/import-center/analyze", token_ns, body=body_bytes, content_type=ctype)
    )
    _assert_json_ok(errors, "analyze matrix no staff", status, body)

    if LIVE.exists() and os.path.samefile(LIVE, seed):
        errors.append("wrote production db")
    if os.environ.get("PORTAL_EVIDENCE_STORE"):
        errors.append("PORTAL_EVIDENCE_STORE was set")

    if errors:
        print("FAIL")
        for item in errors:
            print("-", item)
        return 1
    print("OK import-center-500")
    print("preview_row", {"grade": "ثالث متوسط", "classroom": "1", "count": 1})
    print("students", after_students, "staff", after_staff)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
