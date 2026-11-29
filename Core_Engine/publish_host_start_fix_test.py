# إقلاع النشر: لا يفشل الاستيراد على شجرة للقراءة فقط، وGET / لا يرمي 500
# تشغيل: python3 -m Core_Engine.publish_host_start_fix_test
from __future__ import annotations

import asyncio
import os
import shutil
import stat
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _make_ro(path: Path) -> None:
    for item in [path, *path.rglob("*")]:
        try:
            mode = 0o555 if item.is_dir() else 0o444
            os.chmod(item, mode)
        except OSError:
            pass


def _make_rw(path: Path) -> None:
    for item in [path, *path.rglob("*")]:
        try:
            os.chmod(item, 0o755 if item.is_dir() else 0o644)
        except OSError:
            pass


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    db_src = (ROOT / "Core_Engine" / "database.py").read_text(encoding="utf-8")
    if '(_ROOT / "School_Data" / "evidence").mkdir' in app_src and "except OSError" not in app_src[
        app_src.index("School_Data") :
        app_src.index("School_Data") + 400
    ]:
        # narrow check around evidence mkdir
        chunk = app_src[app_src.rfind("evidence") - 120 : app_src.rfind("evidence") + 200]
        if "except OSError" not in chunk:
            errors.append("evidence mkdir must soft-fail on OSError")
    if "_fallback_db_path" not in db_src:
        errors.append("database must provide writable fallback path")
    if "init_db skipped" not in app_src:
        errors.append("lifespan must soft-fail init_db")

    tmp = Path(tempfile.mkdtemp(prefix="publish-host-start-"))
    try:
        for rel in (
            "Core_Engine",
            "Print_Canvas",
            "School_Data/assets",
            "pyproject.toml",
            "requirements.txt",
            "data",
        ):
            src = ROOT / rel
            dst = tmp / rel
            if src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            elif src.is_dir():
                shutil.copytree(
                    src,
                    dst,
                    dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", ".pytest_cache"),
                )
        (tmp / "School_Data").mkdir(exist_ok=True)
        _make_ro(tmp)

        os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
        os.environ["PORTAL_REQUIRE_SECRET"] = "1"
        os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-secret-not-for-prod"
        os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
        os.environ.pop("DATABASE_PATH", None)

        sys.path.insert(0, str(tmp))
        for key in list(sys.modules):
            if key == "Core_Engine" or key.startswith("Core_Engine."):
                del sys.modules[key]

        try:
            from Core_Engine.app import app, lifespan
        except Exception as exc:  # noqa: BLE001
            errors.append(f"import failed on read-only tree: {exc}")
            print("FAIL")
            for item in errors:
                print(" -", item)
            return 1

        async def probe() -> None:
            async with lifespan(app):
                for path in ("/", "/health"):
                    scope = {
                        "type": "http",
                        "asgi": {"version": "3.0"},
                        "http_version": "1.1",
                        "method": "GET",
                        "scheme": "https",
                        "path": path,
                        "raw_path": path.encode(),
                        "query_string": b"",
                        "headers": [],
                        "client": ("127.0.0.1", 123),
                        "server": ("test", 443),
                    }
                    messages: list[dict] = []

                    async def receive():
                        return {"type": "http.disconnect"}

                    async def send(message):
                        messages.append(message)

                    await app(scope, receive, send)
                    start = next(
                        (m for m in messages if m.get("type") == "http.response.start"),
                        None,
                    )
                    status = start.get("status") if start else None
                    if status != 200:
                        errors.append(f"GET {path} status {status}")

        try:
            asyncio.run(probe())
        except Exception as exc:  # noqa: BLE001
            errors.append(f"lifespan/GET failed: {exc}\n{traceback.format_exc()}")
    finally:
        _make_rw(tmp)
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("CURSOR_APP_URL", None)
        os.environ.pop("PORTAL_REQUIRE_SECRET", None)
        os.environ.pop("PORTAL_HMAC_SECRET", None)

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_host_start_fix_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
