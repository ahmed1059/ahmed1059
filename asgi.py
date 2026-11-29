# مدخل مضيف النشر المعترف به (asgi.py) — GET / و /health بلا استيراد Core_Engine.
# التطبيق الكامل يُحمَّل كسولاً؛ فشل التحميل لا يمنع جاهزية الجذر.
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

_ROOT = Path(__file__).resolve().parent
_CANVAS = _ROOT / "Print_Canvas"

_FALLBACK_HTML = (
    "<!doctype html><html lang=\"ar\" dir=\"rtl\"><head>"
    "<meta charset=\"utf-8\"><title>منظومة الخطط المدرسية</title></head>"
    "<body><p>المنظومة جاهزة.</p></body></html>"
).encode("utf-8")

_HEALTH_JSON = b'{"status":"ok"}'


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


def _root_payload() -> tuple[bytes, bytes]:
    # الجذر = صفحة الدخول المألوفة فقط — لا index.html (كان مقطع إعداد ترويسة).
    path = _CANVAS / "login.html"
    try:
        if path.is_file():
            return path.read_bytes(), b"text/html; charset=utf-8"
    except OSError:
        pass
    return _FALLBACK_HTML, b"text/html; charset=utf-8"


class _HostASGI:
    """غلاف ASGI: صحة الجذر أولاً، ثم التفويض للتطبيق الكامل عند الحاجة."""

    __slots__ = ("_app", "_lifespan_cm", "block_full_load")

    def __init__(self) -> None:
        self._app: Any = None
        self._lifespan_cm: Any = None
        self.block_full_load = False

    def _try_load(self) -> Any:
        if self.block_full_load:
            return None
        if self._app is not None:
            return self._app
        try:
            from Core_Engine.app import app as full_app

            self._app = full_app
            return self._app
        except Exception as error:  # noqa: BLE001 — المضيف يجب ألا يسقط عند فشل الاستيراد
            print(f"asgi host: Core_Engine.app load skipped: {error}")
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
                await _send_http(
                    send,
                    status=200,
                    body=_HEALTH_JSON,
                    content_type=b"application/json; charset=utf-8",
                )
                return
            if method == "GET" and path == "/":
                body, content_type = _root_payload()
                await _send_http(send, status=200, body=body, content_type=content_type)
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
