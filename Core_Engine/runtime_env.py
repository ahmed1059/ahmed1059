"""تمييز بيئة النشر/السحابة عن التشغيل المحلي."""

from __future__ import annotations

import os
from contextvars import ContextVar

# تلميح طلب حالي: مضيف apps.grok.bot وما شابه (لا يعتمد على CURSOR_APP_URL وحده).
_request_published_hint: ContextVar[bool | None] = ContextVar(
    "saad_request_published_hint", default=None
)

_PUBLISHED_HOST_SUFFIXES = (
    ".apps.grok.bot",
    ".cursor.app",
)


def note_request_host(host: str | None) -> None:
    """يسجّل من رأس Host ما إذا كان الطلب على مضيف نشر Cursor Apps."""
    raw = str(host or "").strip().lower()
    if not raw:
        return
    hostname = raw.split("%", 1)[0].split(":", 1)[0].strip(".")
    if not hostname:
        return
    for suffix in _PUBLISHED_HOST_SUFFIXES:
        bare = suffix.lstrip(".")
        if hostname == bare or hostname.endswith(suffix):
            _request_published_hint.set(True)
            return


def clear_request_host_hint() -> None:
    """يمسح تلميح المضيف في نهاية الطلب."""
    _request_published_hint.set(None)


def published_or_remote_runtime() -> bool:
    """True في الاستضافة المنشورة — يفرض أسراراً ويمنع بذر بيانات شخصية."""
    if str(os.environ.get("PORTAL_REQUIRE_SECRET") or "").strip().lower() in {"1", "true", "yes"}:
        return True
    if str(os.environ.get("PORTAL_ALLOW_LOCAL_SECRET") or "").strip().lower() in {"1", "true", "yes"}:
        return False
    hint = _request_published_hint.get()
    if hint is True:
        return True
    for key in (
        "RAILWAY_ENVIRONMENT",
        "RAILWAY_STATIC_URL",
        "RENDER_SERVICE_ID",
        "FLY_APP_NAME",
        "CURSOR_APP_URL",
        "CURSOR_APP_NAME",
        "CURSOR_APP_ID",
        "K_SERVICE",
    ):
        if str(os.environ.get(key) or "").strip():
            return True
    return False
