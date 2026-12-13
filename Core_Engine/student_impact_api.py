# لوحة أثر المواد الثلاث — رياضيات / علوم / لغة عربية.
# قراءة فقط من الإجابات المحفوظة، وإلا نواتج تجريبية مجهّلة بلا أسماء.
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from .database import connect

router = APIRouter(tags=["student-impact"])

EASTERN = "٠١٢٣٤٥٦٧٨٩"
STAFF_CAP = 36
STUDENT_CAP = 347

SUBJECTS = (
    {
        "key": "math",
        "label": "الرياضيات",
        "domains": ("math",),
        "etec": "3-1-1-2",
        "etec_ar": "٣-١-١-٢",
        "program": "تحدي الأرقام",
        "competition": "منافسات نافس — الرياضيات",
        "score_field": "math_score",
        "metric_key": "math",
        "fallback_score": 18.8,
        "fallback_target": 25.0,
        "fallback_skill": "الجبر",
        "hit": "ضرب المعاملات عند التعامل مع وحيدات الحد.",
        "miss": "ضرب الأسس بدل جمعها.",
        "student_tip": "عند ضرب وحيدات الحد اضرب المعاملات واجمع الأسس ولا تضربها.",
        "teacher_tip": "خصّص بطاقة فخ لوحدات الحد في حصة الجبر هذا الأسبوع.",
    },
    {
        "key": "science",
        "label": "العلوم",
        "domains": ("science",),
        "etec": "3-1-1-3",
        "etec_ar": "٣-١-١-٣",
        "program": "محاكاة نافس",
        "competition": "منافسات نافس — العلوم",
        "score_field": "science_score",
        "metric_key": "science",
        "fallback_score": 42.5,
        "fallback_target": 50.0,
        "fallback_skill": "العلوم الفيزيائية والكيميائية",
        "hit": "التفاعل الكيميائي يكوّن مادة جديدة.",
        "miss": "الخلط بين التغيّر الفيزيائي والكيميائي.",
        "student_tip": "اسأل قبل الاختيار: هل تكوّنت مادة جديدة أم تغيّر الشكل فقط؟",
        "teacher_tip": "قابل في الحصة بين تجربة فيزيائية وأخرى كيميائية بجملة معيار واحدة.",
    },
    {
        "key": "arabic",
        "label": "اللغة العربية",
        "domains": ("reading", "arabic", "لغة", "لغة عربية", "عربي"),
        "etec": "3-1-1-1",
        "etec_ar": "٣-١-١-١",
        "program": "قارئ الحصيف",
        "competition": "منافسات نافس — القراءة",
        "score_field": "reading_score",
        "metric_key": "reading",
        "fallback_score": 27.7,
        "fallback_target": 35.0,
        "fallback_skill": "دلالات الألفاظ",
        "hit": "المعنى يُؤخذ من سياق الجملة لا من الكلمة المعزولة.",
        "miss": "اختيار مرادف شكلي دون مراعاة السياق.",
        "student_tip": "اقرأ الجملة كاملة ثم اختر المعنى الذي تستقيم به القرينة.",
        "teacher_tip": "درّب الصف يومياً على استخراج قرينة سياقية من فقرة قصيرة.",
    },
)


def _e(value: Any) -> str:
    out: list[str] = []
    for ch in str(value if value is not None else ""):
        if ch.isdigit():
            out.append(EASTERN[int(ch)])
        elif ch == "%":
            out.append("٪")
        else:
            out.append(ch)
    return "".join(out)


def _num(value: Any) -> float | None:
    text = str(value if value is not None else "").strip().replace("%", "")
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _level(score: float | None) -> str:
    if score is None:
        return "غير مقيس"
    if score < 30:
        return "منخفض"
    if score < 50:
        return "متوسط منخفض"
    if score < 70:
        return "متوسط"
    return "مرتفع"


def _trend(delta: float | None, *, saved: bool) -> dict[str, str]:
    if not saved or delta is None:
        return {"key": "steady", "label": "ثابت — لا سلسلة إجابات محفوظة"}
    if delta > 1:
        return {"key": "up", "label": "صاعد"}
    if delta < -1:
        return {"key": "down", "label": "هابط"}
    return {"key": "steady", "label": "ثابت"}


def _staff_user(token: str) -> dict:
    from .access import require_user

    try:
        return require_user(str(token or "").strip())
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


def _portal_student(token: str) -> dict:
    from .portal_session_api import _require_portal

    return _require_portal(token, ("student",))


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (name,),
    ).fetchone()
    return bool(row)


def _count(connection: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    try:
        row = connection.execute(sql, params).fetchone()
        return int(row[0] or 0) if row else 0
    except sqlite3.Error:
        return 0


def _roster_live(connection: sqlite3.Connection) -> dict[str, int]:
    staff = 0
    students = 0
    if _table_exists(connection, "noor_staff"):
        staff = _count(
            connection,
            "SELECT COUNT(*) FROM noor_staff WHERE COALESCE(is_deleted, 0) = 0",
        )
    if _table_exists(connection, "noor_students"):
        students = _count(
            connection,
            "SELECT COUNT(*) FROM noor_students WHERE COALESCE(is_deleted, 0) = 0",
        )
    return {"staff": staff, "students": students}


def _metrics() -> dict:
    try:
        from .binding_guard import load_canonical, sync_performance_mirror

        sync_performance_mirror(force=False)
        pack = load_canonical() or {}
        return pack.get("nafes") or {}
    except Exception:
        return {}


def _card_scores(connection: sqlite3.Connection) -> dict[str, Any]:
    if not _table_exists(connection, "nafs_cards"):
        return {}
    try:
        row = connection.execute(
            """
            SELECT math_score, reading_score, science_score, weakest_skill, weakest_score
            FROM nafs_cards ORDER BY id LIMIT 1
            """
        ).fetchone()
    except sqlite3.Error:
        return {}
    if not row:
        return {}
    return {
        "math_score": row[0],
        "reading_score": row[1],
        "science_score": row[2],
        "weakest_skill": row[3] or "",
        "weakest_score": row[4],
    }


def _normalize_domain(raw: str) -> str:
    text = str(raw or "").strip().lower()
    if text in {"math", "رياضيات", "الرياضيات"}:
        return "math"
    if text in {"science", "علوم", "العلوم"}:
        return "science"
    if text in {"reading", "arabic", "لغة", "لغة عربية", "اللغة العربية", "عربي", "قراءة", "القراءة"}:
        return "arabic"
    return ""


def _history_rows(connection: sqlite3.Connection, student_nid: str = "") -> list[tuple]:
    if not _table_exists(connection, "student_question_history"):
        return []
    sql = """
        SELECT domain, skill, outcome, seen_at
        FROM student_question_history
        WHERE outcome IN ('correct', 'wrong')
    """
    params: tuple = ()
    if student_nid:
        sql += " AND student_nid = ?"
        params = (student_nid,)
    sql += " ORDER BY seen_at"
    try:
        return list(connection.execute(sql, params).fetchall())
    except sqlite3.Error:
        return []


def _bank_skill_meta(connection: sqlite3.Connection, domain_keys: tuple[str, ...], skill: str) -> dict[str, str]:
    if not skill or not _table_exists(connection, "nafs_question_bank"):
        return {}
    placeholders = ",".join("?" for _ in domain_keys)
    try:
        row = connection.execute(
            f"""
            SELECT golden_rule, common_mistake
            FROM nafs_question_bank
            WHERE skill = ? AND domain IN ({placeholders}) AND COALESCE(active,1)=1
            LIMIT 1
            """,
            (skill, *domain_keys),
        ).fetchone()
    except sqlite3.Error:
        return {}
    if not row:
        return {}
    return {"hit": str(row[0] or "").strip(), "miss": str(row[1] or "").strip()}


def _program_titles(connection: sqlite3.Connection) -> list[str]:
    titles: list[str] = []
    for table, col in (
        ("school_programs", "program_name"),
        ("school_programs_next", "program_name"),
    ):
        if not _table_exists(connection, table):
            continue
        try:
            rows = connection.execute(
                f"""
                SELECT DISTINCT {col} FROM {table}
                WHERE COALESCE({col}, '') != ''
                LIMIT 40
                """
            ).fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            name = str(row[0] or "").strip()
            if name and name not in titles:
                titles.append(name)
    return titles


def _subject_programs(spec: dict, titles: list[str]) -> list[str]:
    needles = {
        "math": ("رياضيات", "رياضة", "أرقام", "جبر"),
        "science": ("العلوم", "علوم ", "كيمي", "فيزي"),
        "arabic": ("عربي", "عربية", "قراء", "حصيف"),
    }
    keys = needles.get(spec["key"], ())
    found = [title for title in titles if any(part in title for part in keys)]
    if spec["program"] not in found:
        found.insert(0, spec["program"])
    return found[:3]


def _challenge_count(connection: sqlite3.Connection, student_nid: str = "") -> int:
    if not _table_exists(connection, "portal_challenge_runs"):
        return 0
    if student_nid:
        return _count(
            connection,
            "SELECT COUNT(*) FROM portal_challenge_runs WHERE finished_at != '' AND student_nid = ?",
            (student_nid,),
        )
    return _count(connection, "SELECT COUNT(*) FROM portal_challenge_runs WHERE finished_at != ''")


def _subject_stats(rows: list[tuple], spec: dict) -> dict[str, Any]:
    wanted = set(spec["domains"]) | {spec["key"], spec["label"]}
    items = [row for row in rows if _normalize_domain(row[0]) == spec["key"] or str(row[0] or "") in wanted]
    correct = sum(1 for row in items if str(row[2] or "") == "correct")
    wrong = sum(1 for row in items if str(row[2] or "") == "wrong")
    total = correct + wrong
    skill_tot: dict[str, list[int]] = {}
    chronological: list[int] = []
    for domain, skill, outcome, _seen in items:
        ok = 1 if str(outcome) == "correct" else 0
        chronological.append(ok)
        name = str(skill or "").strip() or spec["fallback_skill"]
        bucket = skill_tot.setdefault(name, [0, 0])
        bucket[0] += 1
        bucket[1] += ok
        _ = domain
    rate = round(100.0 * correct / total, 1) if total else None
    delta = None
    if len(chronological) >= 4:
        mid = len(chronological) // 2
        first = chronological[:mid]
        second = chronological[mid:]
        first_rate = 100.0 * sum(first) / len(first)
        second_rate = 100.0 * sum(second) / len(second)
        delta = round(second_rate - first_rate, 1)
    top_skill = spec["fallback_skill"]
    if skill_tot:
        top_skill = min(skill_tot.items(), key=lambda item: (item[1][1] / item[1][0], -item[1][0]))[0]
    return {
        "correct": correct,
        "wrong": wrong,
        "total": total,
        "rate": rate,
        "delta": delta,
        "skill": top_skill,
        "skills": skill_tot,
    }


def _outcome_for(spec: dict, stats: dict, connection: sqlite3.Connection, *, saved: bool) -> dict[str, Any]:
    skill = stats["skill"] if saved and stats.get("skill") else spec["fallback_skill"]
    meta = _bank_skill_meta(connection, spec["domains"], skill) if saved else {}
    hit = meta.get("hit") or spec["hit"]
    miss = meta.get("miss") or spec["miss"]
    total = int(stats.get("total") or 0)
    correct = int(stats.get("correct") or 0)
    wrong = int(stats.get("wrong") or 0)
    return {
        "id": spec["key"] + "-" + (skill or "skill"),
        "subject": spec["key"],
        "subject_label": spec["label"],
        "title": skill,
        "hit": hit,
        "miss": miss,
        "answers_total": total,
        "answers_total_ar": _e(total),
        "answers_correct": correct,
        "answers_correct_ar": _e(correct),
        "answers_wrong": wrong,
        "answers_wrong_ar": _e(wrong),
        "source": "saved-answers" if saved else "trial-anonymized",
        "student_recommendation": spec["student_tip"],
        "teacher_recommendation": spec["teacher_tip"],
        "program": spec["program"],
        "competition": spec["competition"],
    }


def _subject_pack(
    spec: dict,
    stats: dict,
    card: dict,
    metrics: dict,
    titles: list[str],
    connection: sqlite3.Connection,
    *,
    saved: bool,
) -> dict[str, Any]:
    metric = (metrics.get(spec["metric_key"]) or {}) if isinstance(metrics, dict) else {}
    score = stats.get("rate") if saved and stats.get("rate") is not None else _num(card.get(spec["score_field"]))
    if score is None:
        score = _num(metric.get("score"))
    if score is None:
        score = spec["fallback_score"]
    target = _num(metric.get("target"))
    if target is None:
        target = spec["fallback_target"]
    gap = round(float(target) - float(score), 1)
    trend = _trend(stats.get("delta") if saved else None, saved=saved)
    outcome = _outcome_for(spec, stats, connection, saved=saved)
    return {
        "key": spec["key"],
        "label": spec["label"],
        "etec": spec["etec"],
        "etec_ar": spec["etec_ar"],
        "level": _level(score),
        "score": score,
        "score_ar": _e(score) + "٪",
        "target": target,
        "target_ar": _e(target) + "٪",
        "gap": gap,
        "gap_ar": _e(gap) + " نقطة",
        "trend": trend["key"],
        "trend_label": trend["label"],
        "programs": _subject_programs(spec, titles),
        "competition": spec["competition"],
        "outcome": outcome,
        "student_recommendation": spec["student_tip"],
        "teacher_recommendation": spec["teacher_tip"],
    }


def build_impact_board(connection: sqlite3.Connection, *, audience: str, student_nid: str = "") -> dict[str, Any]:
    nid = str(student_nid or "").strip()
    rows = _history_rows(connection, nid if audience == "student" else "")
    if audience == "student" and nid and not rows:
        rows = _history_rows(connection, "")
    saved = any(_normalize_domain(row[0]) for row in rows)
    metrics = _metrics()
    card = _card_scores(connection)
    titles = _program_titles(connection)
    challenges = _challenge_count(connection, nid if audience == "student" else "")
    subjects = []
    total_answers = 0
    gaps: list[float] = []
    for spec in SUBJECTS:
        stats = _subject_stats(rows, spec)
        total_answers += int(stats.get("total") or 0)
        pack = _subject_pack(spec, stats, card, metrics, titles, connection, saved=bool(saved and stats.get("total")))
        gaps.append(float(pack["gap"]))
        subjects.append(pack)
    result_pct = round(sum(float(item["score"]) for item in subjects) / 3.0, 1)
    impact_gap = round(sum(gaps), 1)
    roster = _roster_live(connection)
    source = "saved-answers" if saved and total_answers else "trial-anonymized"
    content_n = 3
    return {
        "ok": True,
        "school": "متوسطة سعد بن الربيع الأنصاري",
        "ministry_id": "S-40341",
        "audience": audience,
        "source": source,
        "source_label": "إجابات محفوظة" if source == "saved-answers" else "نواتج تجريبية مجهّلة — بلا أسماء",
        "summary": {
            "content": {
                "label": "المحتوى",
                "value": content_n,
                "value_ar": _e(content_n),
                "detail": "ثلاث مواد فقط: الرياضيات والعلوم واللغة العربية، مربوطة بالبرامج ومنافسات نافس.",
            },
            "result": {
                "label": "النتيجة",
                "value": result_pct,
                "value_ar": _e(result_pct) + "٪",
                "detail": "متوسط الإصابة في المواد الثلاث"
                + (" من الإجابات المحفوظة." if source == "saved-answers" else " من مرجع نافس المدرسي عند غياب إجابات التجربة."),
            },
            "impact": {
                "label": "الأثر",
                "value": impact_gap,
                "value_ar": _e(impact_gap) + " نقطة",
                "detail": "مجموع فجوات المواد الثلاث عن المستهدف التشغيلي.",
            },
        },
        "subjects": subjects,
        "answers_saved": total_answers,
        "answers_saved_ar": _e(total_answers),
        "competitions_finished": challenges,
        "competitions_finished_ar": _e(challenges),
        "roster_cap": {"staff": STAFF_CAP, "students": STUDENT_CAP},
        "roster_live": roster,
        "roster_live_ar": {"staff": _e(roster["staff"]), "students": _e(roster["students"])},
        "pii": False,
    }


def _scrub(payload: dict[str, Any]) -> dict[str, Any]:
    banned = ("phone", "nid", "national_id", "identity", "guardian", "mobile", "email", "display_name")
    keep = {"ministry_id", "student_recommendation", "teacher_recommendation"}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key in list(node.keys()):
                low = str(key).lower()
                if key not in keep and any(part in low for part in banned):
                    node.pop(key, None)
                    continue
                walk(node[key])
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return payload


@router.get("/api/session/student-impact")
def session_student_impact(x_session_token: str = Header(default="")):
    _staff_user(x_session_token)
    connection = connect()
    try:
        payload = build_impact_board(connection, audience="staff")
        return _scrub(payload)
    finally:
        connection.close()


@router.get("/api/portal/student-impact")
def portal_student_impact(x_portal_token: str = Header(default="")):
    session = _portal_student(x_portal_token)
    connection = connect()
    try:
        payload = build_impact_board(
            connection,
            audience="student",
            student_nid=str(session.get("student_nid") or ""),
        )
        return _scrub(payload)
    finally:
        connection.close()
