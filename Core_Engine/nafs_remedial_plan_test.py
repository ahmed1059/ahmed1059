# اختبار الخطة العلاجية على نسخة القاعدة في %TEMP% — لا يكتب School_Data.
from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

LIVE = Path(__file__).resolve().parent.parent / "School_Data" / "school_1059.db"
LINEAR = "س + ٥ = ١٢"
TOKEN = "remedial-plan-readonly-token"
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_db(dest: Path) -> None:
    if dest.exists():
        dest.unlink()
    source = sqlite3.connect(f"file:{LIVE.as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(dest)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()


def _fixture(root: Path) -> None:
    images = root / "question_images"
    images.mkdir(parents=True)
    (images / "q_aaaaaaaa.png").write_bytes(PNG)
    (root / "nafs_questions.csv").write_text(
        "question_id,question,options,image_file\n"
        "x1,بسّط (٢س³)(٣س²),أ ١,q_aaaaaaaa.png\n"
        "x2,إذا كان س + ٥ = ١٢,أ ٧,q_bbbbbbbb.png\n"
        "x3,بسّط (٤س²)(٥س³),أ ٢٠,q_missing999.png\n",
        encoding="utf-8",
    )
    (images / "q_bbbbbbbb.png").write_bytes(PNG)
    (root / "nafs_questions_classified.csv").write_text(
        "question\nCLASSIFIED-SENTINEL-XYZ\n",
        encoding="utf-8",
    )
    (root / "nafs_summary_ar.txt").write_text("SUMMARY-SENTINEL-XYZ\n", encoding="utf-8")


def main() -> int:
    errors: list[str] = []
    if not LIVE.is_file():
        print("FAIL\n - live db missing")
        return 1
    before = _sha(LIVE)
    dest = Path(tempfile.gettempdir()) / "rp_remedial_plan_test.db"
    _copy_db(dest)
    fixture = Path(tempfile.mkdtemp(prefix="rp_exports_"))
    _fixture(fixture)
    os.environ["DATABASE_PATH"] = str(dest)
    os.environ["NAFS_EXPORTS_DIR"] = str(fixture)

    from fastapi import HTTPException

    from .nafs_remedial_plan import build_plan, build_zip, remedial_plan

    source = Path(__file__).with_name("nafs_remedial_plan.py").read_text(encoding="utf-8")
    if "nafs_questions_classified" in source or "nafs_summary_ar" in source:
        errors.append("module names the corrupted export files")
    app_source = Path(__file__).with_name("app.py").read_text(encoding="utf-8")
    if '"nafs_remedial_plan"' not in app_source:
        errors.append("router not registered")

    try:
        remedial_plan(domain="math", skill="الجبر", x_session_token="")
        errors.append("missing session returned a plan")
    except HTTPException as error:
        if error.status_code != 401:
            errors.append(f"anon status {error.status_code}")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    connection = sqlite3.connect(dest)
    try:
        row = connection.execute(
            "SELECT national_id FROM users WHERE COALESCE(is_active,1)=1 LIMIT 1"
        ).fetchone()
        if not row:
            errors.append("copy has no active user")
        else:
            connection.execute(
                """
                INSERT INTO auth_sessions (token, national_id, created_at, limited, chosen_role)
                VALUES (?, ?, ?, 0, '')
                """,
                (TOKEN, row[0], stamp),
            )
            connection.commit()
    finally:
        connection.close()

    opened: list[str] = []
    real_open = open

    def guarded(file, *args, **kwargs):
        path = str(file)
        if "classified" in path or "summary_ar" in path:
            opened.append(path)
            raise AssertionError(path)
        return real_open(file, *args, **kwargs)

    import builtins

    builtins.open = guarded
    try:
        try:
            payload = remedial_plan(domain="math", skill="الجبر", x_session_token=TOKEN)
        except HTTPException as error:
            payload = None
            errors.append(f"authed status {error.status_code}")
        try:
            packed = build_zip("q_aaaaaaaa.png")
        except HTTPException as error:
            packed = b""
            errors.append(f"zip status {error.status_code}")
        try:
            build_zip("..\\q_aaaaaaaa.png")
            errors.append("traversal was accepted")
        except HTTPException as error:
            if error.status_code != 400:
                errors.append(f"traversal status {error.status_code}")
    finally:
        builtins.open = real_open

    if opened:
        errors.append("opened a forbidden export")
    if payload:
        body = payload.get("body_html") or ""
        dumped = str(payload)
        if LINEAR in dumped or LINEAR in body:
            errors.append("linear stem was included")
        stems = [item.get("stem") or "" for item in payload.get("exercises") or []]
        if not any("بسّط" in stem and "٢ص³" in stem for stem in stems):
            errors.append("bank item 96 stem missing")
        if not any(item.get("id") == 96 for item in payload.get("exercises") or []):
            errors.append("bank id 96 missing")
        if "pct" in (payload.get("events") or {}):
            errors.append("student percent invented")
        if (payload.get("events") or {}).get("notice") != "لا أحداث طلاب مسجّلة":
            errors.append("events notice missing")
        worked = payload.get("worked_example") or {}
        if "٦س⁶" not in (worked.get("wrong") or "") or "٦س⁵" not in (worked.get("right") or ""):
            errors.append("saved monomial example missing")
        if "CLASSIFIED-SENTINEL-XYZ" in dumped or "SUMMARY-SENTINEL-XYZ" in dumped:
            errors.append("sentinel leaked")
        if "q_missing999.png" in (payload.get("images") or []):
            errors.append("missing png was listed")
        if "q_bbbbbbbb.png" in (payload.get("images") or []):
            errors.append("unrelated image was listed")
        if "q_aaaaaaaa.png" not in (payload.get("images") or []):
            errors.append("existing matched image omitted")
        if 'data-nafs-remedial-plan="1"' not in body:
            errors.append("plan marker missing")
        if "يتحقق الهدف إذا كانت إجابة البند البعدي" not in body:
            errors.append("success line missing")
        if "________" not in body:
            errors.append("blank score missing")
        if payload.get("post_id") is None and len(payload.get("exercises") or []) > 1:
            errors.append("post id missing")
    if packed and not packed.startswith(b"PK"):
        errors.append("zip header missing")
    after = _sha(LIVE)
    if after != before:
        errors.append("live db hash changed")
    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK", {"live_sha256": after, "exercises": len(payload.get("exercises") or [])})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
