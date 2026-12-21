# مسار توقيع الجلسة — ملف جديد معزول (قرار قشرة الرحلة 2026-11-03)
# التخزين في School_Data/signatures (خارج Static لـ Print_Canvas).
# لا يُعدّل جداول غير users.signature_path، ولا يمس مسارات ERP القديمة.

from __future__ import annotations

import base64
import io
import re
import sqlite3
import tempfile
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .database import connect

_ROOT = Path(__file__).resolve().parent.parent
SCHOOL_DATA = _ROOT / "School_Data"
SIGNATURES_DIR = SCHOOL_DATA / "signatures"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_PNG_BYTES = 500 * 1024
DATA_URL_RE = re.compile(r"^data:image/png;base64,(.+)$", re.IGNORECASE | re.DOTALL)
_SAVE_FAILURE = {"detail": "تعذر حفظ التوقيع."}
_INK_BLUE = (0x1A, 0x56, 0xDB, 255)
_SIGNATURE_DPI = 300
# 45mm × 16mm عند 300 نقطة في البوصة. اللوحة شفافة والحبر يُلاءَم داخلها بلا مط.
_CANVAS_W = 531
_CANVAS_H = 189
_WORK_MAX = 1200

router = APIRouter(tags=["session-signature"])

_column_ready = False
_active_signatures_dir: Path | None = None


class SignatureBody(BaseModel):
    """توقيع المستخدم بصيغة PNG Base64 (مع أو بلا بادئة data URL)."""

    signature: str = Field(default="", min_length=1)


def _token(x_session_token: str) -> str:
    return str(x_session_token or "").strip()


def _is_readonly_error(error: BaseException) -> bool:
    message = str(error).lower()
    return "readonly" in message or "read-only" in message or "read only" in message


def ensure_signature_column(connection: sqlite3.Connection | None = None) -> None:
    """Migration بسيط: يضيف users.signature_path إن لم يوجد. آمن ضد التنفيذ المزدوج."""
    global _column_ready
    if _column_ready and connection is None:
        return
    own = connection is None
    if own:
        connection = connect()
    try:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(users)").fetchall()
        }
        if "signature_path" in columns:
            _column_ready = True
            return
        try:
            connection.execute("ALTER TABLE users ADD COLUMN signature_path TEXT")
            connection.commit()
        except sqlite3.OperationalError as error:
            # عمود موجود مسبقاً أو تنفيذ مزدوج متزامن أو قاعدة للقراءة فقط
            message = str(error).lower()
            if "duplicate column" in message or "already exists" in message:
                _column_ready = True
                return
            if _is_readonly_error(error):
                return
            raise
        _column_ready = True
    finally:
        if own:
            connection.close()


def get_user_signature_path(national_id: str) -> str:
    """يعيد اسم الملف المحفوظ أو الملف الموجود على القرص إن غاب المسار في القاعدة."""
    user_id = str(national_id or "").strip()
    if not user_id:
        return ""
    db_path = ""
    try:
        ensure_signature_column()
        connection = connect()
        try:
            row = connection.execute(
                "SELECT signature_path FROM users WHERE national_id = ?",
                (user_id,),
            ).fetchone()
        finally:
            connection.close()
        if row:
            db_path = str(row[0] or "").strip()
    except sqlite3.OperationalError:
        db_path = ""
    if db_path:
        return Path(db_path).name
    try:
        filename = _safe_filename(user_id)
    except ValueError:
        return ""
    if _find_signature_file(filename) is not None:
        return filename
    return ""


def _safe_filename(user_id: str) -> str:
    safe_id = re.sub(r"[^0-9A-Za-z_-]+", "", str(user_id))
    if not safe_id:
        raise ValueError("معرّف المستخدم غير صالح")
    return f"sig_{safe_id}.png"


def _try_writable_dir(directory: Path) -> Path | None:
    """يعيد المجلد إن قَبِل كتابة ملف، وإلا None. المجلد القائم للقراءة فقط يفشل عند الكتابة لا عند mkdir."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".write_probe"
        probe.write_bytes(b"")
        try:
            probe.unlink()
        except OSError:
            pass
        return directory
    except OSError:
        return None


def _isolated_db_signatures_dir() -> Path | None:
    """مجلد التوقيعات بجانب قاعدة معزولة — لا يكتب على School_Data/signatures أثناء الاختبار."""
    try:
        from .database import DB_PATH

        packaged = (SCHOOL_DATA / "school_1059.db").resolve()
        if DB_PATH.resolve() != packaged:
            return DB_PATH.parent / "signatures"
    except OSError:
        return None
    return None


def _candidate_signature_dirs() -> list[Path]:
    dirs: list[Path] = []
    if _active_signatures_dir is not None:
        dirs.append(_active_signatures_dir)
    isolated = _isolated_db_signatures_dir()
    if isolated is not None:
        dirs.append(isolated)
    dirs.append(SIGNATURES_DIR)
    dirs.append(Path(tempfile.gettempdir()) / "school_1059_signatures")
    dirs.append(_ROOT / "Print_Canvas" / "signatures")
    unique: list[Path] = []
    seen: set[str] = set()
    for directory in dirs:
        try:
            key = str(directory.resolve())
        except OSError:
            key = str(directory)
        if key in seen:
            continue
        seen.add(key)
        unique.append(directory)
    return unique


def _find_signature_file(filename: str) -> Path | None:
    name = Path(str(filename or "")).name
    if not name or not name.startswith("sig_") or not name.endswith(".png"):
        return None
    for directory in _candidate_signature_dirs():
        path = directory / name
        if path.is_file():
            return path
    return None


def writable_signatures_dir() -> Path:
    """قاعدة معزولة أولاً، ثم School_Data/signatures، وإلا مجلد مؤقت ثابت طوال عمر العملية."""
    global _active_signatures_dir
    if _active_signatures_dir is not None:
        return _active_signatures_dir
    for directory in _candidate_signature_dirs():
        if directory == (_ROOT / "Print_Canvas" / "signatures"):
            continue
        chosen = _try_writable_dir(directory)
        if chosen is not None:
            _active_signatures_dir = chosen
            return chosen
    raise OSError("تعذر حفظ التوقيع")


def _absolute_path(filename: str) -> Path:
    name = Path(str(filename or "")).name
    if not name or not name.startswith("sig_") or not name.endswith(".png"):
        raise ValueError("مسار التوقيع غير صالح")
    found = _find_signature_file(name)
    if found is not None:
        return found
    return writable_signatures_dir() / name


def _decode_png_base64(raw: str) -> bytes:
    text = str(raw or "").strip()
    if not text:
        raise ValueError("التوقيع مطلوب")
    match = DATA_URL_RE.match(text)
    payload = match.group(1) if match else text
    payload = re.sub(r"\s+", "", payload)
    try:
        binary = base64.b64decode(payload, validate=True)
    except Exception as error:
        raise ValueError("صيغة Base64 غير صالحة") from error
    if len(binary) > MAX_PNG_BYTES:
        raise ValueError("حجم التوقيع يتجاوز 500KB")
    if len(binary) < 8 or binary[:8] != PNG_MAGIC:
        raise ValueError("يُقبل توقيع PNG فقط")
    return binary


def _limit_work_size(image):
    """يصغّر الصورة الكبيرة قبل العزل. BOX يختزل البكسل الموجود ولا يرسم خطًا."""
    from PIL import Image

    width, height = image.size
    longest = max(width, height)
    if longest <= _WORK_MAX:
        return image
    scale = _WORK_MAX / longest
    return image.resize(
        (max(1, round(width * scale)), max(1, round(height * scale))),
        Image.Resampling.BOX,
    )


def _paper_color(pixels, width: int, height: int) -> tuple[int, int, int]:
    """وسيط لون الإطار، مع تجاهل الشفاف. إن خلا الإطار يُفترض ورق أبيض."""
    margin = max(2, int(0.08 * min(width, height)))
    margin = min(margin, max(1, width // 3), max(1, height // 3))
    reds: list[int] = []
    greens: list[int] = []
    blues: list[int] = []

    def add(x: int, y: int) -> None:
        red, green, blue, alpha = pixels[x, y]
        if alpha < 16:
            return
        reds.append(red)
        greens.append(green)
        blues.append(blue)

    for y in range(margin):
        for x in range(width):
            add(x, y)
            add(x, height - 1 - y)
    for y in range(margin, height - margin):
        for x in range(margin):
            add(x, y)
            add(width - 1 - x, y)
    if not reds:
        return (255, 255, 255)
    reds.sort()
    greens.sort()
    blues.sort()
    mid = len(reds) // 2
    return (reds[mid], greens[mid], blues[mid])


def _is_paper(red: int, green: int, blue: int, alpha: int, paper: tuple[int, int, int]) -> bool:
    """ورق أبيض أو أصفر أو ظل كاميرا رمادي. الحبر الداكن أو الملوّن يبقى كما هو."""
    if alpha < 16:
        return True
    luma = (2126 * red + 7152 * green + 722 * blue) // 10000
    if luma > 170:
        return True
    chroma = max(red, green, blue) - min(red, green, blue)
    if chroma < 22 and luma > 95:
        return True
    pr, pg, pb = paper
    distance = (red - pr) ** 2 + (green - pg) ** 2 + (blue - pb) ** 2
    return distance < 42 * 42


def _clear_specks(image, mask: bytearray) -> None:
    """يحذف المكوّنات الصغيرة فقط. أكبر مكوّن يبقى، ولا يُوصل فراغ ولا يُضاف خط."""
    width, height = image.size
    seen = bytearray(width * height)
    pixels = image.load()
    components: list[list[int]] = []
    for start, on in enumerate(mask):
        if not on or seen[start]:
            continue
        stack = [start]
        seen[start] = 1
        cells: list[int] = []
        while stack:
            current = stack.pop()
            cells.append(current)
            x = current % width
            y = current // width
            if x > 0:
                neighbor = current - 1
                if mask[neighbor] and not seen[neighbor]:
                    seen[neighbor] = 1
                    stack.append(neighbor)
            if x + 1 < width:
                neighbor = current + 1
                if mask[neighbor] and not seen[neighbor]:
                    seen[neighbor] = 1
                    stack.append(neighbor)
            if y > 0:
                neighbor = current - width
                if mask[neighbor] and not seen[neighbor]:
                    seen[neighbor] = 1
                    stack.append(neighbor)
            if y + 1 < height:
                neighbor = current + width
                if mask[neighbor] and not seen[neighbor]:
                    seen[neighbor] = 1
                    stack.append(neighbor)
        components.append(cells)
    if not components:
        raise ValueError("تعذر حفظ التوقيع")
    largest = max(len(cells) for cells in components)
    cutoff = max(12, largest // 100)
    for cells in components:
        if len(cells) == largest or len(cells) >= cutoff:
            continue
        for current in cells:
            pixels[current % width, current // width] = (0, 0, 0, 0)


def _isolate_ink(image) -> None:
    """يسقط لون الورق والظل، ويلوّن الحبر الباقي بالأزرق الثابت."""
    width, height = image.size
    pixels = image.load()
    paper = _paper_color(pixels, width, height)
    mask = bytearray(width * height)
    for y in range(height):
        row = y * width
        for x in range(width):
            red, green, blue, alpha = pixels[x, y]
            if _is_paper(red, green, blue, alpha, paper):
                pixels[x, y] = (0, 0, 0, 0)
                continue
            pixels[x, y] = _INK_BLUE
            mask[row + x] = 1
    _clear_specks(image, mask)


def _fit_signature_canvas(image):
    """يضع الحبر في لوحة شفافة واحدة 45×16 مم، بملاءمة منتظمة بلا مط."""
    from PIL import Image

    alpha = image.getchannel("A")
    bbox = alpha.getbbox()
    if not bbox:
        raise ValueError("تعذر حفظ التوقيع")
    crop = image.crop(bbox)
    crop_w, crop_h = crop.size
    scale = min(_CANVAS_W / crop_w, _CANVAS_H / crop_h)
    fitted_w = max(1, round(crop_w * scale))
    fitted_h = max(1, round(crop_h * scale))
    fitted = crop.resize((fitted_w, fitted_h), Image.Resampling.NEAREST)
    canvas = Image.new("RGBA", (_CANVAS_W, _CANVAS_H), (0, 0, 0, 0))
    canvas.paste(fitted, ((_CANVAS_W - fitted_w) // 2, (_CANVAS_H - fitted_h) // 2), fitted)
    return canvas


def _prepare_signature_png(binary: bytes) -> bytes:
    """يعزل الحبر على لوحة 45×16 مم. أي فشل يُترك للمستدعي ليعيد JSON الحفظ."""
    from PIL import Image

    image = _limit_work_size(Image.open(io.BytesIO(binary)).convert("RGBA"))
    _isolate_ink(image)
    canvas = _fit_signature_canvas(image)
    output = io.BytesIO()
    canvas.save(output, format="PNG", dpi=(_SIGNATURE_DPI, _SIGNATURE_DPI))
    prepared = output.getvalue()
    if len(prepared) < 8 or prepared[:8] != PNG_MAGIC:
        raise ValueError("تعذر حفظ التوقيع")
    return prepared


def _file_to_data_url(path: Path) -> str:
    if not path.is_file():
        return ""
    binary = path.read_bytes()
    if len(binary) < 8 or binary[:8] != PNG_MAGIC:
        return ""
    encoded = base64.b64encode(binary).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def read_user_signature_data_url(national_id: str) -> str:
    """يقرأ ملف التوقيع الخاص بالمستخدم فقط ويعيده كـ data URL."""
    filename = get_user_signature_path(national_id)
    if not filename:
        return ""
    try:
        return _file_to_data_url(_absolute_path(filename))
    except ValueError:
        return ""


def save_user_signature(national_id: str, signature_raw: str) -> dict:
    """يحفظ PNG في مجلد التوقيعات القابل للكتابة ويحدّث users.signature_path."""
    user_id = str(national_id or "").strip()
    if not user_id:
        raise ValueError("لا جلسة")
    binary = _prepare_signature_png(_decode_png_base64(signature_raw))
    filename = _safe_filename(user_id)
    directory = writable_signatures_dir()
    target = directory / filename
    target.write_bytes(binary)

    ensure_signature_column()
    connection = connect()
    try:
        try:
            existing = connection.execute(
                "SELECT national_id FROM users WHERE national_id = ?",
                (user_id,),
            ).fetchone()
        except sqlite3.OperationalError as error:
            if not _is_readonly_error(error):
                raise
            existing = (user_id,)
        if not existing:
            raise ValueError("المستخدم غير موجود")
        try:
            connection.execute(
                "UPDATE users SET signature_path = ? WHERE national_id = ?",
                (filename, user_id),
            )
            connection.commit()
        except sqlite3.OperationalError as error:
            if not _is_readonly_error(error):
                raise
    finally:
        connection.close()
    return {
        "ok": True,
        "signature_path": filename,
        "signature_data_url": _file_to_data_url(target),
        "bytes": len(binary),
    }


@router.get("/api/session/signatures")
def get_signatures_by_ids(ids: str = "", x_session_token: str = Header(default="")):
    """يعيد توقيعات الهويات المطلوبة من sig_{id}.png فقط. الغائب يبقى فارغاً. بلا احتياطي دور."""
    from .access import require_user

    try:
        require_user(_token(x_session_token))
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    images = {}
    seen = []
    for raw in str(ids or "").split(","):
        identity = re.sub(r"[^0-9]", "", str(raw or "").strip())
        if not identity or identity in seen:
            continue
        seen.append(identity)
        if len(seen) > 24:
            break
        try:
            path = _absolute_path(f"sig_{identity}.png")
        except (OSError, ValueError):
            continue
        if not path.is_file():
            continue
        data_url = _file_to_data_url(path)
        if data_url:
            images[identity] = data_url
    return {"signatures": images}


@router.get("/api/session/signature")
def get_session_signature(x_session_token: str = Header(default="")):
    """يعيد توقيع المستخدم الحالي فقط (data URL) — لا مسار static عام."""
    from .access import require_user

    try:
        user = require_user(_token(x_session_token))
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    path = get_user_signature_path(user["id"])
    data_url = read_user_signature_data_url(user["id"]) if path else ""
    return {
        "id": user["id"],
        "name": user.get("name") or "",
        "signature_path": path,
        "has_signature": bool(path and data_url),
        "signature_data_url": data_url,
    }


@router.post("/api/session/signature")
def post_session_signature(
    body: SignatureBody,
    x_session_token: str = Header(default=""),
):
    """يحفظ توقيع PNG للمستخدم الحالي من الجلسة فقط (لا يقبل هوية مستهدف أخرى)."""
    from .access import require_user

    try:
        user = require_user(_token(x_session_token))
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    try:
        result = save_user_signature(user["id"], body.signature)
    except Exception:
        return JSONResponse(status_code=500, content=_SAVE_FAILURE)
    return {
        "ok": True,
        "id": user["id"],
        "name": user.get("name") or "",
        "signature_path": result["signature_path"],
        "signature_data_url": result["signature_data_url"],
        "bytes": result["bytes"],
    }
