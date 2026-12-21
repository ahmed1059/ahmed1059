# تشخيص 500 الترويسة والمنسوبين — قاعدة مؤقتة بلا 8060 وبلا school_1059.db
# تشغيل: python3 -m Core_Engine.school_500_letterhead_staff_test
from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "School_Data" / "school_1059.db"
SNAPSHOT = ROOT / "data" / "trial-school.db"


async def _get(app, path: str, token: str) -> tuple[int | None, bytes]:
    messages: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [
            (b"host", b"127.0.0.1"),
            (b"x-session-token", token.encode()),
            (b"accept", b"application/json"),
        ],
        "client": ("127.0.0.1", 9),
        "server": ("127.0.0.1", 18064),
    }
    await app(scope, receive, send)
    start = next((m for m in messages if m.get("type") == "http.response.start"), None)
    body = b"".join(m.get("body", b"") for m in messages if m.get("type") == "http.response.body")
    return (start.get("status") if start else None), body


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


def main() -> int:
    errors: list[str] = []
    if LIVE.exists() and LIVE.stat().st_mtime_ns:
        # الملف إن وُجد لا يُمس — الاختبار يرفضه كهدف
        pass
    tmp = Path(os.environ.get("TMPDIR") or "/tmp") / f"school500-test-{secrets.token_hex(4)}"
    tmp.mkdir(parents=True, exist_ok=True)

    miss = tmp / "miss.db"
    os.environ["DATABASE_PATH"] = str(miss)
    os.environ.pop("PORTAL_EVIDENCE_STORE", None)
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    from Core_Engine.access import prepare_access
    from Core_Engine.database import connect

    connection = connect()
    prepare_access(connection)
    connection.execute(
        """
        CREATE TABLE noor_staff (
            national_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            mobile TEXT,
            specialty TEXT,
            role TEXT,
            updated_at TEXT
        )
        """
    )
    connection.execute(
        "INSERT INTO noor_staff VALUES ('id-1','معلم اختبار','','رياضيات','معلم','')"
    )
    connection.execute(
        "INSERT INTO users (national_id, name, role, password_hash) VALUES (?,?,?,?)",
        ("id-1", "معلم اختبار", "مدير المدرسة", "x"),
    )
    token = _principal_session(connection)
    connection.close()
    app = _reload(miss)
    status, body = asyncio.run(_get(app, "/api/noor/staff", token))
    if status != 200 or b"Internal Server Error" in body:
        errors.append(f"staff missing-active expected 200 json, got {status} {body[:80]!r}")
    elif b'"people"' not in body:
        errors.append("staff missing-active json without people")

    if not SNAPSHOT.is_file():
        errors.append("trial-school.db missing")
    else:
        ro = tmp / "ro.db"
        shutil.copyfile(SNAPSHOT, ro)
        conn = sqlite3.connect(ro)
        token_ro = _principal_session(conn)
        conn.close()
        os.chmod(ro, 0o444)
        app_ro = _reload(ro)
        status, body = asyncio.run(_get(app_ro, "/api/session/letterhead", token_ro))
        if status != 200 or b"Internal Server Error" in body:
            errors.append(f"letterhead readonly expected 200 json, got {status} {body[:80]!r}")
        elif b"stamp_note" not in body:
            errors.append("letterhead readonly json without stamp_note")
        os.chmod(ro, 0o644)

    seed_db = tmp / "seed.db"
    shutil.copyfile(SNAPSHOT, seed_db)
    os.environ["DATABASE_PATH"] = str(seed_db)
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]
    from Core_Engine.database import connect as connect_seed
    from Core_Engine.database import init_db

    init_db()
    seeded = connect_seed()
    try:
        row = seeded.execute(
            """
            SELECT statistical_number, education_office, classrooms, labs, sports_halls,
                   total_students, total_staff
            FROM school_settings WHERE id = 1
            """
        ).fetchone()
    finally:
        seeded.close()
    if not row:
        errors.append("school_settings row missing after init_db")
    else:
        if row[0] != "40341":
            errors.append(f"statistical_number expected 40341 got {row[0]!r}")
        if row[1] != "مكتب التعليم بقباء":
            errors.append(f"education_office mismatch {row[1]!r}")
        if row[2] != "12":
            errors.append(f"classrooms expected 12 got {row[2]!r}")
        if str(row[3] or "") != "":
            errors.append("labs must stay empty without approved source")
        if str(row[4] or "") != "":
            errors.append("sports_halls must stay empty without approved source")
        if str(row[5]) != "341":
            errors.append(f"total_students expected 341 got {row[5]!r}")
        if str(row[6]) != "38":
            errors.append(f"total_staff expected 38 got {row[6]!r}")

    if LIVE.exists() and os.path.samefile(LIVE, seed_db):
        errors.append("wrote production db")

    if errors:
        print("FAIL")
        for item in errors:
            print("-", item)
        return 1
    print("OK school-500-letterhead-staff")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
