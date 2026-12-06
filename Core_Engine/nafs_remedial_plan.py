# خطة علاجية لمفهوم مغلوط — قراءة فقط من المحفوظ، بلا commit.
from __future__ import annotations

import base64
import csv
import io
import os
import re
import zipfile
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response

from .database import connect
from .nafs_trap_bank_66 import ETEC, build_unique_trap_album

router = APIRouter(tags=["nafs-remedial-plan"])

EASTERN = "٠١٢٣٤٥٦٧٨٩"
SUCCESS = "يتحقق الهدف إذا كانت إجابة البند البعدي مطابقة للقاعدة المكتوبة في هذه الخطة."
GAP = "لا بند محفوظ لهذا المستوى"
NO_EVENTS = "لا أحداث طلاب مسجّلة"
NO_EXAMPLE = "لا مثال محفوظ لهذه القاعدة"
LEVELS = ("تهيئة", "تدريب", "تطبيق")
MONOMIAL_SKILL = "ضرب وحيدات الحد"
QUESTIONS_CSV = "nafs_questions.csv"
_IMAGE_NAME = re.compile(r"^q_[0-9a-fA-F]+\.png$")
_POWER = r"(?:[²³⁴⁵⁶⁷⁸⁹⁰¹]|[0-9٠-٩]\s*\^\s*[0-9٠-٩])"
_PRODUCT = re.compile(_POWER + r".{0,16}(?:\)\s*\(|[×xX*]).{0,16}" + _POWER)
_RUN_CHAR = r"()\[\]0-9٠-٩A-Za-zأ-يπΩµα²³⁴⁵⁶⁷⁸⁹⁰¹^+\-−×÷=<>≤≥←."
_RUN = re.compile(
    rf"(?:[{_RUN_CHAR}])+(?:\s+(?:[{_RUN_CHAR}])+)*"
)
_RUN_HAS_MATH = re.compile(r"[²³⁴⁵⁶⁷⁸⁹⁰¹^0-9٠-٩]")
_MATH_CHARS = re.compile(r"[سصع٠-٩0-9\s()\[\]^+\-−×÷=<>≤≥←→²³⁴⁵⁶⁷⁸⁹⁰¹.،٪%]")
_DEFAULT_EXPORTS = Path(r"C:\Users\Toshiba\Desktop\School_Governance_System_1059\exports")
CHOICE_AR = (("A", "أ"), ("B", "ب"), ("C", "ج"), ("D", "د"))


def _e(value) -> str:
    return "".join(
        EASTERN[ord(c) - 48] if "0" <= c <= "9" else ("٪" if c == "%" else c)
        for c in str(value)
    )


def _esc(value) -> str:
    return (
        str(value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _exports_dir() -> Path:
    raw = os.environ.get("NAFS_EXPORTS_DIR", "").strip()
    return Path(raw) if raw else _DEFAULT_EXPORTS


def _safe_image_name(name: str) -> str:
    raw = str(name or "").strip()
    if not raw or any(part in raw for part in ("..", "/", "\\", ":")):
        return ""
    if raw != Path(raw).name:
        return ""
    if not _IMAGE_NAME.fullmatch(raw):
        return ""
    return raw


def _image_path(name: str) -> Path | None:
    safe = _safe_image_name(name)
    if not safe:
        return None
    root = (_exports_dir() / "question_images").resolve()
    path = (root / safe).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path


def _product_stem(text: str) -> bool:
    return bool(_PRODUCT.search(str(text or "")))


def _pattern_for(trap: dict | None):
    if trap and trap.get("skill") == MONOMIAL_SKILL:
        return _product_stem
    return None


def _match_trap(domain: str, mistake: str) -> dict | None:
    text = str(mistake or "").strip()
    if not text:
        return None
    hits = []
    for trap in build_unique_trap_album():
        if trap.get("domain") != domain:
            continue
        needle = str(trap.get("common_mistake") or "").strip()
        if needle and text.startswith(needle):
            hits.append(trap)
    if len(hits) != 1:
        return None
    return hits[0]


def _steps(trap: dict) -> list[str]:
    wrong = str(trap.get("wrong_example") or "")
    right = str(trap.get("correct_example") or "")
    rule = str(trap.get("golden_rule") or "")
    if trap.get("skill") == MONOMIAL_SKILL and "=" in right:
        left = right.split("=", 1)[0].strip()
        return [
            "اكتب حاصل الضرب كما هو: " + left,
            "اضرب المعاملات، ثم اجمع الأسس.",
            "ضرب الأسس بدل جمعها يعطي الناتج الخاطئ المحفوظ: " + wrong,
            "الصواب المحفوظ: " + right,
        ]
    return [
        "القاعدة المحفوظة: " + rule,
        "مثال الخطأ المحفوظ: " + wrong,
        "مثال الصواب المحفوظ: " + right,
    ]


_SUP_TRANS = str.maketrans("¹²³⁴⁵⁶⁷⁸⁹⁰", "1234567890")
_POWER_BASE = r"([0-9٠-٩۰-۹]*[أ-يA-Za-zπΩµα])"
_CARET_POWER = re.compile(_POWER_BASE + r"\s*\^\s*([0-9٠-٩۰-۹]+)")
_UNI_POWER = re.compile(_POWER_BASE + r"([²³⁴⁵⁶⁷⁸⁹⁰¹]+)")
_NUM_BASE = r"((?:[0-9٠-٩۰-۹]+\s*[×xX*]\s*)?[0-9٠-٩۰-۹]+)"
_NUM_CARET = re.compile(_NUM_BASE + r"\s*\^\s*([0-9٠-٩۰-۹]+)")
_NUM_UNI = re.compile(_NUM_BASE + r"([²³⁴⁵⁶⁷⁸⁹⁰¹]+)")


def _power_atom(base: str, exp: str) -> str:
    return '<span class="math-atom" dir="ltr">' + _e(base) + "<sup>" + _e(exp) + "</sup></span>"


def _raise_powers(text: str) -> str:
    """نفس math-sup.js: المعامل داخل الذرة، ثم الحرف، ثم <sup>."""

    def caret(match: re.Match[str]) -> str:
        return _power_atom(match.group(1), match.group(2))

    def uni(match: re.Match[str]) -> str:
        return _power_atom(match.group(1), match.group(2).translate(_SUP_TRANS))

    raised = _UNI_POWER.sub(uni, _CARET_POWER.sub(caret, text))
    return _NUM_UNI.sub(uni, _NUM_CARET.sub(caret, raised))


def _math_span(chunk: str) -> str:
    escaped = _e(_esc(chunk))
    raised = _raise_powers(escaped)
    if raised != escaped:
        return raised
    return '<span class="math-atom" dir="ltr">' + escaped + "</span>"


def _inline(text: str) -> str:
    raw = str(text or "")
    if not raw:
        return ""
    leftover = _MATH_CHARS.sub("", raw)
    if raw and not leftover:
        return _math_span(raw)
    parts: list[str] = []
    pos = 0
    for match in _RUN.finditer(raw):
        chunk = match.group(0)
        if not _RUN_HAS_MATH.search(chunk):
            continue
        parts.append(_e(_esc(raw[pos:match.start()])))
        parts.append(_math_span(chunk))
        pos = match.end()
    parts.append(_e(_esc(raw[pos:])))
    return "".join(parts)


def _skill_row(connection, domain: str, skill: str):
    return connection.execute(
        """
        SELECT common_mistake, golden_rule, grade_root, COUNT(*)
        FROM nafs_question_bank
        WHERE domain = ? AND skill = ? AND COALESCE(active, 1) = 1
        GROUP BY common_mistake, golden_rule, grade_root
        ORDER BY COUNT(*) DESC
        LIMIT 1
        """,
        (domain, skill),
    ).fetchone()


def _event_count(connection, domain: str, skill: str | None) -> int:
    try:
        if skill is None:
            row = connection.execute(
                "SELECT COUNT(*) FROM portal_misconception_events WHERE domain = ?",
                (domain,),
            ).fetchone()
        else:
            row = connection.execute(
                """
                SELECT COUNT(*) FROM portal_misconception_events
                WHERE domain = ? AND skill = ?
                """,
                (domain, skill),
            ).fetchone()
    except Exception:
        return 0
    return int(row[0] or 0) if row else 0


def _school(connection) -> dict:
    try:
        row = connection.execute(
            """
            SELECT school_name, statistical_number, education_administration
            FROM school_settings LIMIT 1
            """
        ).fetchone()
    except Exception:
        row = None
    if not row:
        return {"name": "", "statistical_number": "", "administration": ""}
    return {
        "name": row[0] or "",
        "statistical_number": row[1] or "",
        "administration": row[2] or "",
    }


def _card(connection):
    try:
        row = connection.execute(
            """
            SELECT grade, enrolled, tested, reading_score, science_score,
                   math_score, weakest_skill, weakest_score
            FROM nafs_cards ORDER BY id LIMIT 1
            """
        ).fetchone()
    except Exception:
        return None
    if not row:
        return None
    return {
        "grade": row[0] or "",
        "enrolled": row[1],
        "tested": row[2],
        "reading": row[3],
        "science": row[4],
        "math": row[5],
        "weakest_skill": row[6] or "",
        "weakest_score": row[7],
    }


def _bank_exercises(connection, domain: str, skill: str, predicate) -> list[dict]:
    rows = connection.execute(
        """
        SELECT id, stem, choice_a, choice_b, choice_c, choice_d, correct
        FROM nafs_question_bank
        WHERE domain = ? AND skill = ? AND COALESCE(active, 1) = 1
          AND COALESCE(student_ready, 0) = 1
        ORDER BY id
        """,
        (domain, skill),
    ).fetchall()
    found = []
    for row in rows:
        stem = row[1] or ""
        if predicate and not predicate(stem):
            continue
        choices = {"A": row[2] or "", "B": row[3] or "", "C": row[4] or "", "D": row[5] or ""}
        found.append(
            {
                "level": "",
                "source": "bank",
                "id": int(row[0]),
                "stem": stem,
                "choices": choices,
                "options_text": "",
                "correct": (row[6] or "").strip().upper()[:1],
                "image": "",
                "image_data": "",
            }
        )
    return found


def _export_exercises(predicate) -> list[dict]:
    if predicate is None:
        return []
    csv_path = _exports_dir() / QUESTIONS_CSV
    if not csv_path.is_file():
        return []
    found = []
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            stem = row.get("question") or ""
            if not predicate(stem):
                continue
            image = _safe_image_name(row.get("image_file") or "")
            path = _image_path(image) if image else None
            if path is None:
                continue
            blob = path.read_bytes()
            if not blob or len(blob) > 2_000_000:
                continue
            found.append(
                {
                    "level": "",
                    "source": "exports",
                    "id": row.get("question_id") or "",
                    "stem": stem,
                    "choices": {},
                    "options_text": row.get("options") or "",
                    "correct": "",
                    "image": image,
                    "image_data": "data:image/png;base64," + base64.b64encode(blob).decode("ascii"),
                }
            )
    return found


def _user(token: str) -> dict:
    from .access import require_user

    try:
        return require_user(str(token or "").strip())
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


def build_plan(connection, domain: str, skill: str) -> dict:
    domain = str(domain or "").strip().lower()
    skill = str(skill or "").strip()
    if domain not in ETEC:
        raise HTTPException(status_code=400, detail="مجال غير محفوظ.")
    if not skill:
        raise HTTPException(status_code=400, detail="المهارة مطلوبة.")
    row = _skill_row(connection, domain, skill)
    if not row:
        raise HTTPException(status_code=404, detail="لا مهارة محفوظة بهذا الاسم.")
    mistake, rule, root, _count = row
    mistake = mistake or ""
    rule = rule or ""
    root = root or ""
    trap = _match_trap(domain, mistake)
    predicate = _pattern_for(trap)
    exercises = _bank_exercises(connection, domain, skill, predicate)
    exercises.extend(_export_exercises(predicate))
    exercises = exercises[: len(LEVELS)]
    for item, level in zip(exercises, LEVELS):
        item["level"] = level
    gaps = [GAP for _level in LEVELS[len(exercises):]]
    events_count = _event_count(connection, domain, skill)
    events = {"count": events_count}
    if events_count == 0:
        events["notice"] = NO_EVENTS
    else:
        total = _event_count(connection, domain, None)
        # النسبة من أحداث الطلاب فقط، عند وجودها.
        if total:
            events["pct"] = round(100.0 * events_count / total, 1)
    indicator = {
        "domain": domain,
        "code": ETEC[domain]["code"],
        "code_ar": ETEC[domain]["code_ar"],
        "label": ETEC[domain]["label"],
        "skill": skill,
        "grade_root": root,
        "golden_rule": rule,
        "common_mistake": mistake,
    }
    worked = None
    if trap:
        worked = {
            "wrong": trap.get("wrong_example") or "",
            "right": trap.get("correct_example") or "",
            "steps": _steps(trap),
        }
    objective = "أن يتقن الطالب مهارة " + skill + " بتطبيق القاعدة: " + rule
    cause = "يظهر هذا الخطأ عندما يُطبَّق الإجراء التالي: " + mistake
    if trap and trap.get("wrong_example"):
        cause += " مثال الخطأ المحفوظ: " + str(trap.get("wrong_example") or "")
    images = [item["image"] for item in exercises if item.get("image")]
    plan = {
        "ok": True,
        "school": _school(connection),
        "indicator": indicator,
        "events": events,
        "card": _card(connection),
        "objective": objective,
        "error_cause": cause,
        "worked_example": worked,
        "exercises": [
            {key: item[key] for key in item if key != "image_data"}
            for item in exercises
        ],
        "gaps": gaps,
        "pre_id": exercises[0]["id"] if exercises else None,
        "post_id": exercises[1]["id"] if len(exercises) > 1 else None,
        "success": SUCCESS,
        "images": images,
    }
    plan["body_html"] = render_body(plan, exercises)
    return plan


def _choice_html(item: dict) -> str:
    chunks = []
    for key, label in CHOICE_AR:
        text = (item.get("choices") or {}).get(key) or ""
        if not str(text).strip():
            continue
        chunks.append("<li><span class=\"nrp-label\">" + label + "</span> " + _inline(text) + "</li>")
    if chunks:
        return "<ul class=\"nrp-choices\">" + "".join(chunks) + "</ul>"
    if item.get("options_text"):
        return "<p>" + _inline(item["options_text"]) + "</p>"
    return ""


def _figure_html(item: dict) -> str:
    data = item.get("image_data") or ""
    if not data:
        return ""
    return (
        "<figure class=\"nrp-figure\"><img alt=\"سؤال محفوظ\" src=\""
        + data
        + "\"></figure>"
    )


def _exercise_html(item: dict) -> str:
    correct = ""
    if item.get("correct"):
        letter = dict(CHOICE_AR).get(item["correct"], "")
        if letter:
            correct = "<p class=\"nrp-key\">مفتاح التصحيح المحفوظ: " + letter + "</p>"
    return (
        "<article class=\"nrp-exercise nrp-block\">"
        "<h3>" + _esc(item.get("level") or "") + "</h3>"
        "<p>" + _inline(item.get("stem") or "") + "</p>"
        + _choice_html(item)
        + _figure_html(item)
        + correct
        + "</article>"
    )


def _card_html(card: dict | None) -> str:
    if not card:
        return "<p>لا بطاقة نافس محفوظة.</p>"
    rows = (
        ("الصف", _inline(card.get("grade") or "")),
        ("المقيدون", _e(card.get("enrolled"))),
        ("المختبرون", _e(card.get("tested"))),
        ("القراءة", _e(card.get("reading"))),
        ("العلوم", _e(card.get("science"))),
        ("الرياضيات", _e(card.get("math"))),
        ("أضعف مهارة", _esc(card.get("weakest_skill") or "")),
        ("درجة المهارة الأضعف", _e(card.get("weakest_score"))),
    )
    cells = "".join(
        "<li><span class=\"nrp-label\">" + label + "</span> " + value + "</li>"
        for label, value in rows
        if value
    )
    return "<p class=\"nrp-label\">من بطاقة نافس المحفوظة</p><ul class=\"nrp-card\">" + cells + "</ul>"


def _measure_html(title: str, item: dict | None) -> str:
    if not item:
        return (
            "<article class=\"nrp-block\"><h3>" + _esc(title) + "</h3>"
            "<p>لا بند محفوظ.</p>"
            "<p class=\"nrp-score\"><span class=\"nrp-label\">الدرجة</span> ________</p></article>"
        )
    return (
        "<article class=\"nrp-block\"><h3>" + _esc(title) + "</h3>"
        "<p>" + _inline(item.get("stem") or "") + "</p>"
        + _choice_html(item)
        + "<p class=\"nrp-score\"><span class=\"nrp-label\">الدرجة</span> ________</p></article>"
    )


def render_body(plan: dict, exercises: list[dict]) -> str:
    indicator = plan["indicator"]
    school = plan["school"]
    images = ",".join(plan.get("images") or [])
    worked = plan.get("worked_example")
    if worked:
        steps = "".join("<li>" + _inline(step) + "</li>" for step in worked.get("steps") or [])
        worked_html = "<ol class=\"nrp-steps\">" + steps + "</ol>"
    else:
        worked_html = (
            "<p>" + NO_EXAMPLE + "</p><p>" + _inline(indicator.get("golden_rule") or "") + "</p>"
        )
    gaps = "".join("<p class=\"nrp-gap\">" + GAP + "</p>" for _gap in plan.get("gaps") or [])
    pre = exercises[0] if exercises else None
    post = exercises[1] if len(exercises) > 1 else None
    notice = ""
    if plan["events"].get("notice"):
        notice = "<p>" + _esc(plan["events"]["notice"]) + "</p>"
    number = school.get("statistical_number") or ""
    number_html = ""
    if number:
        number_html = '<span class="math-atom" dir="ltr">' + _esc(number) + "</span>"
    parts = [
        '<div class="nafs-remedial-plan" data-nafs-remedial-plan="1" data-images="' + _esc(images) + '">',
        '<section class="nrp-block"><h2>المؤشر والمهارة المستهدفة</h2>',
        "<p>" + _esc(school.get("name") or "") + " " + number_html + "</p>",
        "<p>" + _esc(school.get("administration") or "") + "</p>",
        '<p><span class="nrp-label">المؤشر</span> '
        + '<span class="math-atom etec-code" dir="ltr">' + _esc(indicator.get("code_ar") or "") + "</span>"
        + " — " + _esc(indicator.get("label") or "") + "</p>",
        '<p><span class="nrp-label">المهارة</span> ' + _esc(indicator.get("skill") or "")
        + ' <span class="nrp-label">الجذر</span> ' + _esc(indicator.get("grade_root") or "") + "</p>",
        '<p><span class="nrp-label">القاعدة المحفوظة</span> ' + _inline(indicator.get("golden_rule") or "") + "</p>",
        notice,
        _card_html(plan.get("card")),
        "</section>",
        '<section class="nrp-block"><h2>الهدف العلاجي وسبب الخطأ</h2>',
        "<p>" + _inline(plan.get("objective") or "") + "</p>",
        "<p>" + _inline(plan.get("error_cause") or "") + "</p></section>",
        '<section class="nrp-block"><h2>مثال محلول خطوة بخطوة</h2>',
        worked_html,
        "</section>",
        "<section><h2>تدريبات متدرجة</h2>",
        "".join(_exercise_html(item) for item in exercises),
        gaps,
        "</section>",
        "<section><h2>القياس القبلي والبعدي ومؤشر التحقق</h2>",
        _measure_html("القياس القبلي", pre),
        _measure_html("القياس البعدي", post),
        '<p class="nrp-success">' + _esc(plan.get("success") or "") + "</p>",
        '<p><span class="nrp-label">تاريخ الاعتماد</span> ________</p>',
        '<p class="nrp-label">الاعتماد في أسفل الوثيقة.</p></section>',
        "</div>",
    ]
    return "".join(parts)


def build_zip(names: str) -> bytes:
    raw_names = [part.strip() for part in str(names or "").split(",") if part.strip()]
    if not raw_names:
        raise HTTPException(status_code=400, detail="لا مرفقات صور لهذه الخطة.")
    if len(raw_names) > 10:
        raise HTTPException(status_code=400, detail="عدد المرفقات أكبر من المحفوظ في الخطة.")
    paths = []
    for name in raw_names:
        if not _safe_image_name(name):
            raise HTTPException(status_code=400, detail="اسم مرفق غير مقبول.")
        path = _image_path(name)
        if path is not None:
            paths.append((name, path))
    if not paths:
        raise HTTPException(status_code=404, detail="هذه الخطة بلا مرفقات صور.")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in paths:
            archive.write(path, arcname=name)
    return buffer.getvalue()


@router.get("/api/session/nafs/remedial-plan")
def remedial_plan(domain: str = "", skill: str = "", x_session_token: str = Header(default="")):
    _user(x_session_token)
    connection = connect()
    try:
        connection.execute("PRAGMA query_only = ON")
        return build_plan(connection, domain, skill)
    finally:
        connection.close()


@router.get("/api/session/nafs/remedial-plan/attachments")
def remedial_attachments(names: str = "", x_session_token: str = Header(default="")):
    _user(x_session_token)
    payload = build_zip(names)
    disposition = "attachment; filename=\"remedial-plan-images.zip\"; filename*=UTF-8''" + quote(
        "خطة_علاجية_مرفقات.zip"
    )
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": disposition},
    )
