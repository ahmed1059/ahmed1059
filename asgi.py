# مدخل مضيف النشر المعترف به (asgi.py) — GET / و /health وأصول عامة بلا استيراد Core_Engine.
# التطبيق الكامل يُحمَّل كسولاً؛ فشل التحميل لا يمنع جاهزية الجذر والتنسيق.
from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import unquote

_ROOT = Path(__file__).resolve().parent
# ضمان استيراد الحزمة على المضيف حتى لو لم يكن جذر المستودع في PYTHONPATH/cwd
_root_str = str(_ROOT)
if _root_str not in sys.path:
    sys.path.insert(0, _root_str)

_CANVAS = _ROOT / "Print_Canvas"
_ASSETS = _ROOT / "School_Data" / "assets"

_FALLBACK_HTML = (
    "<!doctype html><html lang=\"ar\" dir=\"rtl\"><head>"
    "<meta charset=\"utf-8\"><title>منظومة الخطط المدرسية</title></head>"
    "<body><p>المنظومة جاهزة.</p></body></html>"
).encode("utf-8")

# مسارات عامة تُخدم من القرص حتى لو فشل تحميل Core_Engine (تنسيق صفحة الدخول).
_PUBLIC_STATIC_ROOTS: tuple[tuple[str, Path], ...] = (
    ("/css/", _CANVAS / "css"),
    ("/js/", _CANVAS / "js"),
    ("/fonts/", _CANVAS / "fonts"),
    ("/assets/", _ASSETS),
)

# أنماط تُزال من رسالة خطأ التحميل قبل أي عرض للمشغّل (مسارات مطلقة / منازل).
_ABS_PATH_RE = re.compile(
    r"(?:/(?:home|Users|var|tmp|opt|mnt|data|app|workspace|agent|cursor)[^\s\"']+)|"
    r"(?:[A-Za-z]:\\[^\s\"']+)",
    re.IGNORECASE,
)
_SENSITIVE_ENV_RE = re.compile(
    r"(?i)(password|secret|token|api[_-]?key|hmac|authorization)\s*[=:]\s*\S+"
)


def _sanitize_load_error(exc: BaseException) -> str:
    """سبب فشل التحميل بلا مسارات مطلقة ولا قيم أسرار — للمشغّل فقط."""
    name = type(exc).__name__
    raw = f"{name}: {exc}"
    cleaned = _ABS_PATH_RE.sub("<path>", raw)
    cleaned = _SENSITIVE_ENV_RE.sub(r"\1=<redacted>", cleaned)
    # اقتصر الطول حتى لا يتسرّب أثر طويل
    if len(cleaned) > 240:
        cleaned = cleaned[:237] + "..."
    return cleaned


def _operator_diag_enabled() -> bool:
    """تشخيص التحميل في /health فقط عند وجود سر بيئة صريح للمشغّل."""
    flag = (os.environ.get("ASGI_LOAD_DIAG") or "").strip().lower()
    return flag in {"1", "true", "yes", "on"}


async def _send_http(
    send: Callable[..., Any],
    *,
    status: int,
    body: bytes,
    content_type: bytes,
) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", content_type),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _host_header_from_scope(scope: dict) -> str:
    for key, value in scope.get("headers") or ():
        if key == b"host":
            try:
                return value.decode("latin-1")
            except Exception:
                return ""
    return ""


def _health_payload(host: "_HostASGI", *, request_host: str = "") -> bytes:
    """صحة عامة دائماً.

    عند فشل التحميل يُعرض سبب مُعقَّم (بلا مسارات/أسرار) حتى يُشخَّص المضيف.
    ASGI_LOAD_DIAG=1 يُظهر الحقل أيضاً بعد نجاح التحميل (قيمة null).
    بعد نجاح التحميل: إشارات جاهزية أسرار المالك بلا قيم ولا أرقام هوية.
    """
    payload: dict[str, Any] = {
        "status": "ok",
        "core_loaded": host._app is not None,
    }
    if host._app is None and host._load_error:
        payload["load_error"] = host._load_error
    elif _operator_diag_enabled():
        payload["load_error"] = host._load_error
    if host._app is not None:
        try:
            from Core_Engine.access import owner_health_flags
            from Core_Engine.runtime_env import clear_request_host_hint, note_request_host

            note_request_host(request_host)
            try:
                payload.update(owner_health_flags())
            finally:
                clear_request_host_hint()
        except Exception:
            payload["owner_env_ready"] = False
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _root_payload() -> tuple[bytes, bytes]:
    # الجذر = صفحة الدخول المألوفة فقط — لا index.html (كان مقطع إعداد ترويسة).
    path = _CANVAS / "login.html"
    try:
        if path.is_file():
            return path.read_bytes(), b"text/html; charset=utf-8"
    except OSError:
        pass
    return _FALLBACK_HTML, b"text/html; charset=utf-8"


def _safe_file_under(base: Path, relative: str) -> Path | None:
    """يحل مساراً تحت base مع منع الخروج (path traversal)."""
    if not relative or relative.startswith("/") or "\\" in relative:
        return None
    # رفض أي مقطع .. أو فارغ بعد التقسيم
    parts = Path(relative).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return None
    try:
        base_resolved = base.resolve()
        candidate = (base / Path(*parts)).resolve()
    except OSError:
        return None
    try:
        candidate.relative_to(base_resolved)
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    return candidate


def _content_type_for(path: Path) -> bytes:
    guessed, _encoding = mimetypes.guess_type(str(path))
    if not guessed:
        return b"application/octet-stream"
    if guessed.startswith("text/") or guessed in {"application/javascript", "application/json"}:
        if "charset=" not in guessed:
            guessed = f"{guessed}; charset=utf-8"
    return guessed.encode("ascii", errors="ignore") or b"application/octet-stream"


def _public_static_response(path: str) -> tuple[int, bytes, bytes] | None:
    """إن طابق path أصلاً عاماً: (status, body, content_type) أو None إن لم يكن ضمن البادئات."""
    raw = unquote(path or "/")
    for prefix, base in _PUBLIC_STATIC_ROOTS:
        if not raw.startswith(prefix):
            continue
        relative = raw[len(prefix) :]
        # رفض الاستعلام داخل المسار إن وُجد (المضيف يفصل عادةً)
        if "?" in relative:
            relative = relative.split("?", 1)[0]
        file_path = _safe_file_under(base, relative)
        if file_path is None:
            return 404, b'{"detail":"not found"}', b"application/json; charset=utf-8"
        try:
            return 200, file_path.read_bytes(), _content_type_for(file_path)
        except OSError:
            return 404, b'{"detail":"not found"}', b"application/json; charset=utf-8"
    return None


class _HostASGI:
    """غلاف ASGI: صحة الجذر + أصول عامة أولاً، ثم التفويض للتطبيق الكامل عند الحاجة."""

    __slots__ = ("_app", "_lifespan_cm", "block_full_load", "_load_error", "_load_attempted")

    def __init__(self) -> None:
        self._app: Any = None
        self._lifespan_cm: Any = None
        self.block_full_load = False
        self._load_error: str | None = None
        self._load_attempted = False

    def _try_load(self) -> Any:
        if self.block_full_load:
            return None
        if self._app is not None:
            return self._app
        # أعد المحاولة في الطلبات اللاحقة إن فشل الإقلاع الأول (مثلاً سباق مسار الحزمة)
        try:
            # تأكيد مسار الجذر قبل كل محاولة
            if _root_str not in sys.path:
                sys.path.insert(0, _root_str)
            from Core_Engine.app import app as full_app

            self._app = full_app
            self._load_error = None
            self._load_attempted = True
            return self._app
        except Exception as error:  # noqa: BLE001 — المضيف يجب ألا يسقط عند فشل الاستيراد
            self._load_attempted = True
            self._load_error = _sanitize_load_error(error)
            print(f"asgi host: Core_Engine.app load skipped: {self._load_error}")
            return None

    async def _run_inner_lifespan_enter(self) -> None:
        app = self._try_load()
        if app is None:
            return
        context_factory: Optional[Callable[..., Any]] = None
        router = getattr(app, "router", None)
        if router is not None:
            context_factory = getattr(router, "lifespan_context", None)
        if context_factory is None:
            return
        try:
            self._lifespan_cm = context_factory(app)
            await self._lifespan_cm.__aenter__()
        except Exception as error:  # noqa: BLE001
            print(f"asgi host: inner lifespan skipped: {error}")
            self._lifespan_cm = None

    async def _run_inner_lifespan_exit(self) -> None:
        if self._lifespan_cm is None:
            return
        try:
            await self._lifespan_cm.__aexit__(None, None, None)
        except Exception as error:  # noqa: BLE001
            print(f"asgi host: inner lifespan exit skipped: {error}")
        finally:
            self._lifespan_cm = None

    async def _lifespan(self, receive: Callable[..., Any], send: Callable[..., Any]) -> None:
        while True:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "lifespan.startup":
                await self._run_inner_lifespan_enter()
                await send({"type": "lifespan.startup.complete"})
            elif msg_type == "lifespan.shutdown":
                await self._run_inner_lifespan_exit()
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def __call__(self, scope: dict, receive: Callable[..., Any], send: Callable[..., Any]) -> None:
        scope_type = scope.get("type")
        if scope_type == "lifespan":
            await self._lifespan(receive, send)
            return

        if scope_type == "http":
            path = scope.get("path") or "/"
            method = (scope.get("method") or "GET").upper()
            if method == "GET" and path == "/health":
                # محاولة تحميل واحدة للتشخيص إن لم يُحمَّل بعد (لا تمنع 200)
                if self._app is None and not self.block_full_load:
                    self._try_load()
                await _send_http(
                    send,
                    status=200,
                    body=_health_payload(self, request_host=_host_header_from_scope(scope)),
                    content_type=b"application/json; charset=utf-8",
                )
                return
            if method == "GET" and path == "/":
                body, content_type = _root_payload()
                await _send_http(send, status=200, body=body, content_type=content_type)
                return
            if method == "GET":
                static = _public_static_response(path)
                if static is not None:
                    status, body, content_type = static
                    await _send_http(send, status=status, body=body, content_type=content_type)
                    return

        app = self._app if self._app is not None else self._try_load()
        if app is None:
            await _send_http(
                send,
                status=503,
                body=b'{"detail":"service unavailable"}',
                content_type=b"application/json; charset=utf-8",
            )
            return
        await app(scope, receive, send)


app = _HostASGI()
