"""تمييز بيئة النشر/السحابة عن التشغيل المحلي."""

from __future__ import annotations

import os


def published_or_remote_runtime() -> bool:
    """True في الاستضافة المنشورة — يفرض أسراراً ويمنع بذر بيانات شخصية."""
    if str(os.environ.get("PORTAL_REQUIRE_SECRET") or "").strip().lower() in {"1", "true", "yes"}:
        return True
    if str(os.environ.get("PORTAL_ALLOW_LOCAL_SECRET") or "").strip().lower() in {"1", "true", "yes"}:
        return False
    for key in (
        "RAILWAY_ENVIRONMENT",
        "RAILWAY_STATIC_URL",
        "RENDER_SERVICE_ID",
        "FLY_APP_NAME",
        "CURSOR_APP_URL",
        "K_SERVICE",
    ):
        if str(os.environ.get(key) or "").strip():
            return True
    return False
