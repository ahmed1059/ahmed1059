# ثبات توقيع الجلسة: حفظ ثم قراءة بعد تفريغ المسار وقاعدة للقراءة فقط.
# تشغيل: python3 -m Core_Engine.session_signature_persist_test
# بلا 8060 وبلا School_Data/school_1059.db وبلا PORTAL_EVIDENCE_STORE.
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OWNER_NID = "1008379958"
OWNER_PWD = "OwnerSigPersist99"
HMAC = "unit-test-signature-persist-hmac-32chars"
PACKAGED_DB = ROOT / "School_Data" / "school_1059.db"


async def _http(app, method, path, *, body=b"", headers=None):
    hdrs = list(headers or [])
    if body and not any(k.lower() == b"content-length" for k, _ in hdrs):
        hdrs.append((b"content-length", str(len(body)).encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": hdrs,
        "client": ("127.0.0.1", 123),
        "server": ("test", 443),
    }
    messages: list[dict] = []
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    start = next((m for m in messages if m.get("type") == "http.response.start"), None)
    resp = b"".join(m.get("body", b"") for m in messages if m.get("type") == "http.response.body")
    return (start.get("status") if start else None), resp


def _reload() -> None:
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]


def _ink_data_url() -> str:
    image = Image.new("RGBA", (240, 90), (255, 255, 255, 255))
    for x in range(30, 210):
        for y in range(38, 46):
            image.putpixel((x, y), (10, 10, 10, 255))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _arm_env(tmp: Path) -> Path:
    db_path = tmp / "school_1059.db"
    os.environ["DATABASE_PATH"] = str(db_path)
    os.environ["PORTAL_HMAC_SECRET"] = HMAC
    os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
    os.environ["OWNER_NATIONAL_ID"] = OWNER_NID
    os.environ["OWNER_ADMIN_PASSWORD"] = OWNER_PWD
    os.environ.pop("PORTAL_REQUIRE_SECRET", None)
    os.environ.pop("CURSOR_APP_URL", None)
    os.environ.pop("PORTAL_EVIDENCE_STORE", None)
    os.environ.pop("PORT", None)
    return db_path


def main() -> int:
    errors: list[str] = []
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    packaged_mtime = PACKAGED_DB.stat().st_mtime if PACKAGED_DB.is_file() else None
    journey = (ROOT / "Print_Canvas" / "js" / "app-journey.js").read_text(encoding="utf-8")
    if "openSignatureModal({ required: true });\n          return user;" in journey and (
        "if (!path)" in journey.split("function bootstrapUserSignature")[1].split("fetchSessionSignatureDataUrl")[0]
    ):
        errors.append("bootstrap must not auto-open before GET /api/session/signature")
    if "fetch(\"/api/session/signature\"" not in journey:
        errors.append("read path GET /api/session/signature missing")
    if "method: \"POST\"" not in journey or "body: JSON.stringify({ signature: dataUrl })" not in journey:
        errors.append("save path POST /api/session/signature missing")

    tmp = Path(tempfile.mkdtemp(prefix="sig-persist-"))
    _reload()
    db_path = _arm_env(tmp)
    from Core_Engine.access import login
    from Core_Engine.database import connect, init_db
    from Core_Engine import session_signature_api as sig

    sig._column_ready = False
    sig._active_signatures_dir = None
    init_db()
    user = login(OWNER_NID, OWNER_PWD)
    if not user or not user.get("token"):
        errors.append("owner login failed")
        print("FAIL session_signature_persist_test")
        for item in errors:
            print(" -", item)
        return 1
    token = user["token"]
    data_url = _ink_data_url()

    saved = sig.save_user_signature(OWNER_NID, data_url)
    if not saved.get("ok") or not saved.get("signature_data_url"):
        errors.append("writable save must return data url")
    conn = connect()
    row = conn.execute(
        "SELECT signature_path FROM users WHERE national_id = ?",
        (OWNER_NID,),
    ).fetchone()
    conn.close()
    if not row or not str(row[0] or "").strip():
        errors.append("writable save must store signature_path")
    isolated_file = tmp / "signatures" / f"sig_{OWNER_NID}.png"
    if not isolated_file.is_file():
        errors.append(f"save must write isolated file {isolated_file}")
    school_data_hit = ROOT / "School_Data" / "signatures" / f"sig_{OWNER_NID}.png"
    if school_data_hit.is_file():
        errors.append("must not write School_Data/signatures during isolated test")

    conn = connect()
    conn.execute("UPDATE users SET signature_path = '' WHERE national_id = ?", (OWNER_NID,))
    conn.commit()
    conn.close()
    sig._column_ready = False
    path_after_clear = sig.get_user_signature_path(OWNER_NID)
    read_after_clear = sig.read_user_signature_data_url(OWNER_NID)
    if path_after_clear != f"sig_{OWNER_NID}.png":
        errors.append(f"disk fallback path expected after DB clear, got {path_after_clear!r}")
    if not read_after_clear or not read_after_clear.startswith("data:image/png"):
        errors.append("disk fallback must return data url after DB clear")

    os.chmod(db_path, 0o444)
    sig._column_ready = False
    try:
        ro_saved = sig.save_user_signature(OWNER_NID, data_url)
        if not ro_saved.get("ok") or not ro_saved.get("signature_data_url"):
            errors.append("readonly save must still return ok when file is written")
    except Exception as error:  # noqa: BLE001
        errors.append(f"readonly save raised {type(error).__name__}: {error}")
    os.chmod(db_path, 0o644)

    _reload()
    _arm_env(tmp)
    from Core_Engine.app import app
    from Core_Engine.access import login as login2

    user2 = login2(OWNER_NID, OWNER_PWD)
    token2 = (user2 or {}).get("token") or token
    headers = [
        (b"content-type", b"application/json"),
        (b"x-session-token", token2.encode("ascii")),
    ]
    post_body = json.dumps({"signature": data_url}).encode("utf-8")
    post_status, post_raw = asyncio.run(
        _http(app, "POST", "/api/session/signature", body=post_body, headers=headers)
    )
    if post_status != 200:
        errors.append(f"POST /api/session/signature expected 200 got {post_status} {post_raw[:180]!r}")
    else:
        post_payload = json.loads(post_raw.decode("utf-8"))
        if not post_payload.get("signature_data_url"):
            errors.append("POST must return signature_data_url")

    get_status, get_raw = asyncio.run(
        _http(app, "GET", "/api/session/signature", headers=headers)
    )
    if get_status != 200:
        errors.append(f"GET /api/session/signature expected 200 got {get_status}")
    else:
        get_payload = json.loads(get_raw.decode("utf-8"))
        if not get_payload.get("has_signature") or not get_payload.get("signature_data_url"):
            errors.append("GET /api/session/signature must report saved signature")

    sess_status, sess_raw = asyncio.run(
        _http(app, "GET", "/api/session", headers=headers)
    )
    if sess_status != 200:
        errors.append(f"GET /api/session expected 200 got {sess_status}")
    else:
        sess_payload = json.loads(sess_raw.decode("utf-8"))
        if not str(sess_payload.get("signature_path") or "").strip():
            errors.append("GET /api/session must expose signature_path after save")

    from Core_Engine.database import connect as connect2

    conn2 = connect2()
    conn2.execute("UPDATE users SET signature_path = '' WHERE national_id = ?", (OWNER_NID,))
    conn2.commit()
    conn2.close()
    from Core_Engine import session_signature_api as sig2

    sig2._column_ready = False
    sig2._active_signatures_dir = None
    relogin = login2(OWNER_NID, OWNER_PWD)
    token3 = (relogin or {}).get("token") or token2
    headers3 = [
        (b"content-type", b"application/json"),
        (b"x-session-token", token3.encode("ascii")),
    ]
    sess2_status, sess2_raw = asyncio.run(
        _http(app, "GET", "/api/session", headers=headers3)
    )
    if sess2_status != 200:
        errors.append(f"GET /api/session after re-login expected 200 got {sess2_status}")
    else:
        sess2_payload = json.loads(sess2_raw.decode("utf-8"))
        if not str(sess2_payload.get("signature_path") or "").strip():
            errors.append("re-login must still expose signature_path from saved file")
    get2_status, get2_raw = asyncio.run(
        _http(app, "GET", "/api/session/signature", headers=headers3)
    )
    if get2_status != 200:
        errors.append(f"GET /api/session/signature after re-login expected 200 got {get2_status}")
    else:
        get2_payload = json.loads(get2_raw.decode("utf-8"))
        if not get2_payload.get("has_signature"):
            errors.append("re-login must keep has_signature true when file exists")

    if packaged_mtime is not None and PACKAGED_DB.is_file():
        if PACKAGED_DB.stat().st_mtime != packaged_mtime:
            errors.append("School_Data/school_1059.db must not be touched")

    if errors:
        print("FAIL session_signature_persist_test")
        for item in errors:
            print(" -", item)
        return 1
    print("OK session_signature_persist_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
