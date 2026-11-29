# إقلاع النشر: لا يفشل الاستيراد عند غياب assets أو شجرة للقراءة فقط، وGET / بلا جلسة
# تشغيل: python3 -m Core_Engine.publish_host_start_fix_test
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _make_ro(path: Path) -> None:
    for item in [path, *path.rglob("*")]:
        try:
            os.chmod(item, 0o555 if item.is_dir() else 0o444)
        except OSError:
            pass


def _make_rw(path: Path) -> None:
    for item in [path, *path.rglob("*")]:
        try:
            os.chmod(item, 0o755 if item.is_dir() else 0o644)
        except OSError:
            pass


def _copy_tree(src: Path, dst: Path) -> None:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return
    shutil.copytree(
        src,
        dst,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", ".pytest_cache"),
    )


def _clear_modules() -> None:
    for key in list(sys.modules):
        if key == "Core_Engine" or key.startswith("Core_Engine."):
            del sys.modules[key]


async def _get_status(app, path: str) -> int | None:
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
    start = next((m for m in messages if m.get("type") == "http.response.start"), None)
    return start.get("status") if start else None


def _probe_pack(label: str, rels: tuple[str, ...], *, read_only: bool, drop_hmac: bool) -> list[str]:
    errors: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix=f"publish-boot-{label}-"))
    try:
        for rel in rels:
            src = ROOT / rel
            if src.exists():
                _copy_tree(src, tmp / rel)
        (tmp / "School_Data").mkdir(exist_ok=True)
        if read_only:
            _make_ro(tmp)

        os.environ["CURSOR_APP_URL"] = "https://saad-school-trial.example"
        os.environ["PORTAL_REQUIRE_SECRET"] = "1"
        os.environ.pop("PORTAL_ALLOW_LOCAL_SECRET", None)
        os.environ.pop("DATABASE_PATH", None)
        os.environ.pop("PORTAL_OWNER_NID", None)
        os.environ.pop("PORTAL_OWNER_NAME", None)
        os.environ.pop("TRIAL_PASSWORD", None)
        os.environ.pop("INITIAL_ADMIN_PASSWORD", None)
        if drop_hmac:
            os.environ.pop("PORTAL_HMAC_SECRET", None)
        else:
            os.environ["PORTAL_HMAC_SECRET"] = "unit-test-portal-secret-not-for-prod"

        sys.path.insert(0, str(tmp))
        _clear_modules()
        try:
            from Core_Engine.app import app, lifespan
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label}: import failed: {exc}")
            return errors

        async def run() -> None:
            async with lifespan(app):
                for path in ("/", "/health"):
                    status = await _get_status(app, path)
                    if status != 200:
                        errors.append(f"{label}: GET {path} status {status}")

        try:
            asyncio.run(run())
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label}: lifespan/GET failed: {exc}\n{traceback.format_exc()}")
    finally:
        if str(tmp) in sys.path:
            sys.path.remove(str(tmp))
        _make_rw(tmp)
        shutil.rmtree(tmp, ignore_errors=True)
        for key in (
            "CURSOR_APP_URL",
            "PORTAL_REQUIRE_SECRET",
            "PORTAL_HMAC_SECRET",
            "PORTAL_OWNER_NID",
            "PORTAL_OWNER_NAME",
        ):
            os.environ.pop(key, None)
    return errors


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")
    db_src = (ROOT / "Core_Engine" / "database.py").read_text(encoding="utf-8")
    if "def _static_dir" not in app_src:
        errors.append("app.py must define _static_dir for safe StaticFiles")
    if "def root_page" not in app_src:
        errors.append("app.py must define root_page for unauthenticated GET /")
    chunk = app_src[app_src.rfind("evidence") - 120 : app_src.rfind("evidence") + 220]
    if "except OSError" not in chunk:
        errors.append("evidence mkdir must soft-fail on OSError")
    if "_fallback_db_path" not in db_src:
        errors.append("database must provide writable fallback path")
    if "init_db skipped" not in app_src:
        errors.append("lifespan must soft-fail init_db")
    if "_boot_background" not in app_src:
        errors.append("lifespan must defer boot so GET / is not blocked")
    if (ROOT / "Core_Engine" / "1.py").exists():
        errors.append("invalid Core_Engine/1.py must be removed from publish pack")
    root_fn = app_src[app_src.index("def root_page") : app_src.index("def root_page") + 700]
    if "read_text" in root_fn:
        errors.append("root_page must not use read_text for HTML")
    if "FileResponse" not in root_fn:
        errors.append("root_page must prefer FileResponse")

    errors.extend(
        _probe_pack(
            "ro-full",
            ("Core_Engine", "Print_Canvas", "School_Data/assets", "pyproject.toml", "requirements.txt", "data"),
            read_only=True,
            drop_hmac=False,
        )
    )
    # السبب المؤكد: غياب School_Data/assets كان يسقط الاستيراد بـ RuntimeError
    errors.extend(
        _probe_pack(
            "no-assets",
            ("Core_Engine", "Print_Canvas", "pyproject.toml", "requirements.txt"),
            read_only=False,
            drop_hmac=True,
        )
    )

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK publish_host_start_fix_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
