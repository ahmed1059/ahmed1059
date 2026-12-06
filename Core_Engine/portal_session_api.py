# بوابة الطالب وولي الأمر — جلسات مقفلة + تحدي نافس + XP + صدارة (الوحدة 3-ج-1).
from __future__ import annotations

import hashlib
import hmac
import json
import random
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .database import connect
from .portal_ssot import (
    children_by_phone,
    find_student,
    normalize_phone,
    phone_last4,
    sync_student_ssot,
    western_digits,
)

PORTAL_LOGIN_MAX_FAILURES = 5
PORTAL_LOGIN_LOCK_MINUTES = 15

router = APIRouter(tags=["portal"])

PORTAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS portal_sessions (
    token TEXT PRIMARY KEY,
    actor_type TEXT NOT NULL,
    actor_key TEXT NOT NULL,
    student_nid TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_portal_sessions_actor ON portal_sessions(actor_type, actor_key);

CREATE TABLE IF NOT EXISTS portal_challenge_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_nid TEXT NOT NULL,
    mode TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT '',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    total_questions INTEGER NOT NULL DEFAULT 0,
    correct_count INTEGER NOT NULL DEFAULT 0,
    score_pct REAL NOT NULL DEFAULT 0,
    xp_earned INTEGER NOT NULL DEFAULT 0,
    streak_best INTEGER NOT NULL DEFAULT 0,
    domain_focus TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    active INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS ix_portal_runs_student ON portal_challenge_runs(student_nid, finished_at);

CREATE TABLE IF NOT EXISTS portal_xp_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_nid TEXT NOT NULL,
    event_type TEXT NOT NULL,
    xp INTEGER NOT NULL DEFAULT 0,
    meta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_portal_xp_student ON portal_xp_ledger(student_nid, created_at);

CREATE TABLE IF NOT EXISTS portal_powerup_uses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_nid TEXT NOT NULL,
    run_id INTEGER NOT NULL,
    powerup TEXT NOT NULL,
    used_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portal_counseling (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_nid TEXT NOT NULL,
    student_name TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL,
    counselor_note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS portal_behavior_points (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_nid TEXT NOT NULL,
    program TEXT NOT NULL,
    points INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portal_qr_passes (
    student_nid TEXT PRIMARY KEY,
    pass_code TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS portal_cafeteria_vouchers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_nid TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT 'قسيمة مقصف',
    points_cost INTEGER NOT NULL DEFAULT 5,
    status TEXT NOT NULL DEFAULT 'available',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_portal_cafeteria_student ON portal_cafeteria_vouchers(student_nid, status);

CREATE TABLE IF NOT EXISTS portal_login_throttle (
    throttle_key TEXT PRIMARY KEY,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT NOT NULL DEFAULT ''
);
"""

MODE_DAILY = "daily"
MODE_MOCK = "mock"
MODE_RESCUE = "rescue"
MODE_DUEL = "duel"
MODE_NATIONAL = "national"
MODE_PURGE = "purge"
MODE_CONFIG = {
    MODE_DAILY: {"label": "تحدي اليوم السريع", "count": 10, "seconds": 600, "xp_mult": 1},
    MODE_MOCK: {"label": "الاختبار المحاكي الشامل", "count": 20, "seconds": 1200, "xp_mult": 1},
    MODE_RESCUE: {"label": "تحدي إنقاذ المهارة الأضعف", "count": 8, "seconds": 480, "xp_mult": 2},
    MODE_DUEL: {"label": "مبارزة زميل (١ ضد ١)", "count": 8, "seconds": 480, "xp_mult": 2},
    MODE_NATIONAL: {
        "label": "المحاكاة الوطنية الشاملة (٦٦ سؤالاً)",
        "count": 66,
        "seconds": 5400,
        "xp_mult": 2,
        "balanced_domains": True,
    },
    MODE_PURGE: {
        "label": "تحدي تصفية الأخطاء",
        "count": 8,
        "seconds": 480,
        "xp_mult": 2,
    },
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _now()).replace(microsecond=0).isoformat()


def _ensure(connection) -> None:
    connection.executescript(PORTAL_SCHEMA)
    try:
        from .portal_radar_api import ensure_radar_tables

        ensure_radar_tables(connection)
    except Exception:
        pass
    sync_student_ssot(connection, force=False)


_WEAK_PORTAL_DEFAULTS = frozenset({"", "portal-1059"})
_local_ephemeral_secret: str | None = None


def _published_or_remote_runtime() -> bool:
    from .runtime_env import published_or_remote_runtime

    return published_or_remote_runtime()


def _portal_login_enabled() -> bool:
    """في النشر العام يُغلق دخول البوابة ما لم يُفعَّل صراحة عبر البيئة."""
    import os

    flag = str(os.environ.get("PORTAL_LOGIN_ENABLED") or "").strip().lower()
    if flag in {"1", "true", "yes"}:
        return True
    if flag in {"0", "false", "no"}:
        return False
    return not _published_or_remote_runtime()


def _secret() -> str:
    """مفتاح توقيع بطاقة QR — من PORTAL_HMAC_SECRET فقط على النشر؛ بلا مشاركة كلمة المدير."""
    import os

    global _local_ephemeral_secret
    hmac_secret = str(os.environ.get("PORTAL_HMAC_SECRET") or "").strip()
    if hmac_secret and hmac_secret not in _WEAK_PORTAL_DEFAULTS:
        return hmac_secret
    if hmac_secret in _WEAK_PORTAL_DEFAULTS - {""}:
        raise RuntimeError("مفتاح بوابة الطالب الافتراضي مرفوض. عيّن PORTAL_HMAC_SECRET.")
    if _published_or_remote_runtime():
        raise RuntimeError("PORTAL_HMAC_SECRET مطلوب في بيئة النشر.")
    # محلياً فقط: إن غاب HMAC يُسمح بكلمة المدير للاختبار، وإلا مفتاح عشوائي للجلسة.
    local_fallback = str(os.environ.get("INITIAL_ADMIN_PASSWORD") or "").strip()
    if local_fallback and local_fallback not in _WEAK_PORTAL_DEFAULTS:
        return local_fallback
    if _local_ephemeral_secret is None:
        _local_ephemeral_secret = secrets.token_urlsafe(32)
    return _local_ephemeral_secret


def _qr_code_for(student_nid: str) -> str:
    digest = hmac.new(
        _secret().encode("utf-8"),
        f"qrpass:{student_nid}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:12].upper()
    return f"NAFS-{student_nid[-4:]}-{digest}"


def _parse_lock_until(value: str | None) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _portal_throttle_guard(connection, throttle_key: str) -> None:
    key = str(throttle_key or "").strip() or "unknown"
    row = connection.execute(
        "SELECT failed_attempts, locked_until FROM portal_login_throttle WHERE throttle_key = ?",
        (key,),
    ).fetchone()
    if not row:
        return
    locked = _parse_lock_until(row[1])
    if locked and locked > _now():
        raise HTTPException(
            status_code=429,
            detail="محاولات متكررة. أعد المحاولة لاحقاً.",
        )


def _portal_throttle_fail(connection, throttle_key: str) -> None:
    key = str(throttle_key or "").strip() or "unknown"
    row = connection.execute(
        "SELECT failed_attempts FROM portal_login_throttle WHERE throttle_key = ?",
        (key,),
    ).fetchone()
    fails = int(row[0] or 0) + 1 if row else 1
    locked = ""
    if fails >= PORTAL_LOGIN_MAX_FAILURES:
        locked = (_now() + timedelta(minutes=PORTAL_LOGIN_LOCK_MINUTES)).replace(microsecond=0).isoformat()
        fails = 0
    connection.execute(
        """
        INSERT INTO portal_login_throttle(throttle_key, failed_attempts, locked_until)
        VALUES (?, ?, ?)
        ON CONFLICT(throttle_key) DO UPDATE SET
            failed_attempts = excluded.failed_attempts,
            locked_until = excluded.locked_until
        """,
        (key, fails, locked),
    )


def _portal_throttle_clear(connection, throttle_key: str) -> None:
    key = str(throttle_key or "").strip()
    if not key:
        return
    connection.execute(
        "UPDATE portal_login_throttle SET failed_attempts = 0, locked_until = '' WHERE throttle_key = ?",
        (key,),
    )


def ensure_on_boot(connection) -> dict:
    _ensure(connection)
    return sync_student_ssot(connection, force=True)


class StudentLoginBody(BaseModel):
    national_id: str = ""
    guardian_phone: str = ""
    phone_last4: str = ""
    qr_code: str = ""


class ParentLoginBody(BaseModel):
    phone: str = ""
    student_national_id: str = ""
    student_nid_tail: str = ""
    family_pin: str = ""


class StartChallengeBody(BaseModel):
    mode: str = MODE_DAILY
    domain: str = ""


class AnswerBody(BaseModel):
    run_id: int
    question_id: int
    choice: str
    elapsed_sec: float = 0
    streak: int = 0


class CheckAnswerBody(BaseModel):
    run_id: int
    question_id: int
    choice: str = ""


class PowerupBody(BaseModel):
    run_id: int
    powerup: str
    question_id: int = 0


class FinishBody(BaseModel):
    run_id: int
    answers: list[dict[str, Any]] = Field(default_factory=list)


class CounselBody(BaseModel):
    message: str = ""


def _require_portal(token: str, actor_types: tuple[str, ...] | None = None) -> dict:
    tok = str(token or "").strip()
    if not tok:
        raise HTTPException(status_code=401, detail="جلسة البوابة مطلوبة.")
    connection = connect()
    try:
        _ensure(connection)
        row = connection.execute(
            """
            SELECT token, actor_type, actor_key, student_nid, display_name, payload_json, expires_at
            FROM portal_sessions WHERE token = ? LIMIT 1
            """,
            (tok,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="جلسة البوابة غير صالحة.")
        expires = datetime.fromisoformat(str(row[6]))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires < _now():
            connection.execute("DELETE FROM portal_sessions WHERE token = ?", (tok,))
            connection.commit()
            raise HTTPException(status_code=401, detail="انتهت جلسة البوابة.")
        actor_type = row[1]
        if actor_types and actor_type not in actor_types:
            raise HTTPException(status_code=403, detail="صلاحية البوابة غير كافية.")
        payload = {}
        try:
            payload = json.loads(row[5] or "{}")
        except json.JSONDecodeError:
            payload = {}
        return {
            "token": row[0],
            "actor_type": actor_type,
            "actor_key": row[2],
            "student_nid": row[3] or "",
            "display_name": row[4] or "",
            "payload": payload,
        }
    finally:
        connection.close()


def portal_token_active(token: str) -> bool:
    """للبوابة المحيطية: True فقط إن وُجدت جلسة بوابة سارية في portal_sessions."""
    try:
        _require_portal(token)
        return True
    except HTTPException:
        return False
    except Exception:
        return False


def _create_session(connection, actor_type: str, actor_key: str, student_nid: str, display_name: str, payload: dict) -> dict:
    token = secrets.token_urlsafe(24)
    created = _now()
    expires = created + timedelta(hours=8)
    connection.execute(
        """
        INSERT INTO portal_sessions(token, actor_type, actor_key, student_nid, display_name, payload_json, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            token,
            actor_type,
            actor_key,
            student_nid,
            display_name,
            json.dumps(payload, ensure_ascii=False),
            _iso(created),
            _iso(expires),
        ),
    )
    return {
        "token": token,
        "actor_type": actor_type,
        "student_nid": student_nid,
        "name": display_name,
        "expires_at": _iso(expires),
        "payload": payload,
    }


def _badge_for(score_pct: float, prev_best: float | None = None) -> str:
    if score_pct >= 90:
        return "فارس نافس الذهبي"
    if score_pct >= 80:
        return "فارس نافس الفضي"
    if prev_best is not None and (score_pct - prev_best) >= 20:
        return "فارس التطور"
    return ""


def _xp_total(connection, student_nid: str) -> int:
    row = connection.execute(
        "SELECT COALESCE(SUM(xp),0) FROM portal_xp_ledger WHERE student_nid = ?",
        (student_nid,),
    ).fetchone()
    return int(row[0] or 0)


def _section_key(grade: str, section: str) -> str:
    g = (grade or "").strip()
    s = (section or "").strip()
    return f"{g} / {s}".strip(" /")


def _pick_ghost(connection, student_nid: str, question_count: int, seconds: int) -> dict:
    """خصم شبح من جولة سابقة (أو نظير اصطناعي) لعرض شريط تقدم المبارزة."""
    from .portal_owner_api import mask_nid

    row = connection.execute(
        """
        SELECT r.student_nid, COALESCE(s.name, ''), r.score_pct, r.duration_sec, r.correct_count, r.total_questions
        FROM portal_challenge_runs r
        LEFT JOIN noor_students s ON s.national_id = r.student_nid
        WHERE r.finished_at != '' AND r.student_nid != ?
        ORDER BY RANDOM()
        LIMIT 1
        """,
        (student_nid,),
    ).fetchone()
    if row:
        name = (row[1] or "زميل الصف").strip() or "زميل الصف"
        # إخفاء اللقب الكامل — الاسم الأول فقط للخصوصية
        short = name.split()[0] if name else "زميل"
        target = float(row[2] or 70)
        duration = max(60, int(row[3] or seconds))
    else:
        short = "زميل الصف"
        name = short
        target = float(random.randint(65, 88))
        duration = max(90, int(seconds * 0.85))
        row = ("", name, target, duration, 0, question_count)
    # وتيرة إجابة الشبح عبر الأسئلة
    pace = []
    cursor = 0.0
    step = duration / max(question_count, 1)
    for i in range(question_count):
        jitter = random.uniform(0.65, 1.25)
        cursor += step * jitter
        pace.append(round(min(duration - 1, cursor), 1))
    expected_correct = max(1, int(round(question_count * target / 100.0)))
    return {
        "ghost_name": short,
        "ghost_nid_masked": mask_nid(row[0]) if row[0] else "***",
        "ghost_target_score": round(target, 1),
        "ghost_pace_sec": pace,
        "ghost_expected_correct": expected_correct,
        "ghost_duration_sec": duration,
    }


def _behavior_totals(connection, student_nid: str) -> dict:
    rows = connection.execute(
        """
        SELECT program, COALESCE(SUM(points),0)
        FROM portal_behavior_points
        WHERE student_nid = ?
        GROUP BY program
        """,
        (student_nid,),
    ).fetchall()
    totals = {"قدوة": 0, "رفق": 0}
    for program, points in rows:
        key = str(program or "").strip() or "أخرى"
        totals[key] = int(points or 0)
    totals["total"] = sum(int(v) for k, v in totals.items() if k != "total")
    return totals


def _ensure_cafeteria_voucher(connection, student_nid: str, behavior_total: int) -> dict | None:
    """قسيمة مقصف لكل ٥ نقاط سلوك إيجابي (مرة واحدة لكل عتبة)."""
    if behavior_total < 5:
        return None
    tiers = behavior_total // 5
    existing = connection.execute(
        "SELECT COUNT(*) FROM portal_cafeteria_vouchers WHERE student_nid = ?",
        (student_nid,),
    ).fetchone()[0]
    if int(existing or 0) >= tiers:
        return None
    connection.execute(
        """
        INSERT INTO portal_cafeteria_vouchers(student_nid, title, points_cost, status, created_at)
        VALUES (?, 'قسيمة مقصف مستحقة', 5, 'available', ?)
        """,
        (student_nid, _iso()),
    )
    return {"title": "قسيمة مقصف مستحقة", "status": "available"}


def _row_to_question(row) -> dict:
    q = {
        "id": int(row[0]),
        "domain": row[1] or "",
        "skill": row[2] or "",
        "stem": row[3] or "",
        "choices": {
            "A": row[4] or "",
            "B": row[5] or "",
            "C": row[6] or "",
            "D": row[7] or "",
        },
        "correct": (row[8] or "A").upper(),
        "rationale": row[9] or "",
        "passage_id": row[10] or "",
        "passage_title": row[11] or "",
        "passage_text": row[12] or "",
        "common_mistake": (row[13] if len(row) > 13 else "") or "",
        "grade_root": (row[14] if len(row) > 14 else "") or "",
        "golden_rule": (row[15] if len(row) > 15 else "") or "",
        "diagram_svg": (row[16] if len(row) > 16 else "") or "",
        "diagram_alt": (row[17] if len(row) > 17 else "") or "",
        "student_ready": int(row[18]) if len(row) > 18 and row[18] is not None else 1,
        "parametric": False,
    }
    return q


def _pick_questions(connection, mode: str, domain: str, count: int, student_nid: str = "") -> list[dict]:
    from .nafs_question_bank_seed import ensure_nafs_question_bank
    from .portal_parametric import generate_parametric_batch

    ensure_nafs_question_bank(connection)
    try:
        from .nafs_misconception_lab import ensure_question_columns, enrich_question_traps

        ensure_question_columns(connection)
        enrich_question_traps(connection)
    except Exception:
        pass

    select_sql = """
        SELECT id, domain, skill, stem, choice_a, choice_b, choice_c, choice_d,
               correct, rationale, passage_id, passage_title, passage_text,
               COALESCE(common_mistake,''), COALESCE(grade_root,''), COALESCE(golden_rule,''),
               COALESCE(diagram_svg,''), COALESCE(diagram_alt,''), COALESCE(student_ready,1)
        FROM nafs_question_bank
    """
    ready_clause = " AND COALESCE(student_ready,1)=1"

    def _run_select(sql: str, params: tuple):
        try:
            return connection.execute(sql, params).fetchall()
        except Exception:
            basic = """
                SELECT id, domain, skill, stem, choice_a, choice_b, choice_c, choice_d,
                       correct, rationale, passage_id, passage_title, passage_text,
                       COALESCE(common_mistake,''), COALESCE(grade_root,''), COALESCE(golden_rule,'')
                FROM nafs_question_bank
            """
            fb = sql.replace(select_sql.strip(), basic.strip()).replace(ready_clause, "")
            return connection.execute(fb, params).fetchall()

    # المحاكاة الوطنية: ٢٢ لكل مجال بلا نظائر عشوائية
    if mode == MODE_NATIONAL:
        out: list[dict] = []
        for dom in ("math", "science", "reading"):
            rows = _run_select(
                select_sql
                + " WHERE COALESCE(active,1)=1"
                + ready_clause
                + " AND domain = ? ORDER BY RANDOM() LIMIT 22",
                (dom,),
            )
            out.extend(_row_to_question(r) for r in rows)
        try:
            from .nafs_visual_integrity import filter_student_questions

            out = filter_student_questions(out)
        except Exception:
            pass
        random.shuffle(out)
        return out[:66]

    # نظائر مهارية: نحو ٣٠٪ من الجولة (على الأقل سؤالان إن أمكن)
    parametric_n = min(max(2, count // 3), max(0, count - 1)) if count >= 3 else (1 if count > 1 else 0)
    if domain == "reading":
        parametric_n = 0
    bank_n = max(0, count - parametric_n)
    params: list[Any] = []
    where = "WHERE COALESCE(active,1)=1" + ready_clause
    if domain in ("math", "reading", "science"):
        where += " AND domain = ?"
        params.append(domain)
    elif mode == MODE_RESCUE:
        skill = ""
        if student_nid:
            try:
                saved = connection.execute(
                    """
                    SELECT skill FROM teacher_remedial
                    WHERE student_id = ? AND trim(skill) != ''
                    ORDER BY id DESC LIMIT 1
                    """,
                    (student_nid,),
                ).fetchone()
                skill = str(saved[0] or "") if saved else ""
            except Exception:
                skill = ""
        if skill:
            where += " AND skill LIKE ?"
            params.append(f"%{skill}%")
    rows = _run_select(
        f"{select_sql} {where} ORDER BY RANDOM() LIMIT ?",
        tuple(params + [bank_n or count]),
    )
    if len(rows) < bank_n:
        rows = _run_select(
            f"{select_sql} WHERE COALESCE(active,1)=1{ready_clause} ORDER BY RANDOM() LIMIT ?",
            (bank_n or count,),
        )
    out = [_row_to_question(row) for row in rows]
    try:
        from .nafs_visual_integrity import filter_student_questions

        out = filter_student_questions(out)
    except Exception:
        pass
    if parametric_n:
        domains = [domain] if domain in ("math", "science") else ["math", "science"]
        generated = generate_parametric_batch(parametric_n, domains=domains)
        # معرفات سالبة فريدة داخل الجولة
        base = -1000 - random.randint(0, 5000)
        for i, q in enumerate(generated):
            q["id"] = base - i
            q.setdefault("student_ready", 1)
            out.append(q)
    random.shuffle(out)
    return out[:count]


def _public_question(q: dict) -> dict:
    try:
        from .nafs_visual_integrity import prepare_public_question

        q = prepare_public_question(q)
    except Exception:
        pass
    out = {
        "id": q["id"],
        "domain": q["domain"],
        "skill": q["skill"],
        "stem": q["stem"],
        "choices": q["choices"],
        "passage_title": q.get("passage_title") or "",
        "passage_text": q.get("passage_text") or "",
    }
    if q.get("diagram_svg"):
        try:
            from .nafs_visual_integrity import sanitize_diagram_svg

            safe_svg = sanitize_diagram_svg(q.get("diagram_svg") or "")
        except Exception:
            safe_svg = ""
        if safe_svg:
            out["diagram_svg"] = safe_svg
            out["diagram_alt"] = q.get("diagram_alt") or "شكل توضيحي للسؤال"
    if q.get("grade_root"):
        out["grade_root"] = q.get("grade_root")
    if q.get("rescue"):
        out["rescue"] = True
        out["half_xp"] = bool(q.get("half_xp"))
    return out


@router.post("/api/portal/sync-students")
def portal_sync_students(x_session_token: str = Header(default="")):
    """مزامنة SSOT للطلاب — للمدير فقط."""
    from .access import require_principal

    try:
        require_principal(str(x_session_token or "").strip())
    except PermissionError as error:
        message = str(error)
        status = 401 if message == "لا جلسة" else 403
        raise HTTPException(status_code=status, detail=message) from error
    connection = connect()
    try:
        result = sync_student_ssot(connection, force=True)
        connection.commit()
        return result
    finally:
        connection.close()


@router.get("/api/portal/ssot-report")
def portal_ssot_report(x_session_token: str = Header(default="")):
    from .access import require_user

    try:
        require_user(str(x_session_token or "").strip())
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    connection = connect()
    try:
        _ensure(connection)
        row = connection.execute(
            "SELECT value FROM portal_ssot_meta WHERE key = 'diff_report' LIMIT 1"
        ).fetchone()
        report = json.loads(row[0]) if row and row[0] else {}
        total = connection.execute(
            "SELECT COUNT(*) FROM noor_students WHERE COALESCE(is_deleted,0)=0"
        ).fetchone()[0]
        phones = connection.execute("SELECT COUNT(*) FROM portal_guardian_index").fetchone()[0]
        return {"students": total, "guardian_links": phones, "report": report}
    finally:
        connection.close()


@router.post("/api/portal/login/student")
def portal_login_student(body: StudentLoginBody):
    """دخول الطالب: هوية وطنية + جوال ولي الأمر الكامل (مطابقة نور). QR لا يغني عن الجوال."""
    if not _portal_login_enabled():
        raise HTTPException(
            status_code=403,
            detail="دخول بوابة الطالب مغلق في بيئة النشر العامة.",
        )
    connection = connect()
    try:
        _ensure(connection)
        nid = western_digits(body.national_id)
        qr = str(body.qr_code or "").strip().upper()
        phone_norm = normalize_phone(body.guardian_phone or "")
        # توافق خلفي: إن وُجدت آخر ٤ فقط بلا جوال كامل تُرفض في النشر وتُقبل محلياً مع الهوية
        last4 = western_digits(body.phone_last4)[-4:]
        throttle_key = f"student:{nid or qr or phone_norm or 'anon'}"
        _portal_throttle_guard(connection, throttle_key)

        student = None
        if qr:
            # فهرس QR فقط — بلا مسح جدول الطلاب كاملاً (منع استنزاف الموارد بـ QR مزوّر)
            row = connection.execute(
                "SELECT student_nid FROM portal_qr_passes WHERE UPPER(pass_code) = ? LIMIT 1",
                (qr,),
            ).fetchone()
            if row:
                student = find_student(connection, row[0])
            if student and nid and western_digits(student["national_id"]) != nid:
                student = None
        elif nid:
            student = find_student(connection, nid)

        stored_phone = normalize_phone((student or {}).get("guardian_phone") or "")
        phone_ok = bool(phone_norm) and bool(stored_phone) and phone_norm == stored_phone
        if not phone_ok and not _published_or_remote_runtime():
            # محلي فقط: السماح بآخر ٤ مع الهوية إن طابقت
            phone_ok = bool(student) and len(last4) == 4 and last4 == western_digits(
                (student or {}).get("phone_last4") or ""
            )

        published = _published_or_remote_runtime()
        identity_ok = bool(western_digits(body.national_id)) if published else bool(nid or qr)
        if not student or not phone_ok or not identity_ok:
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            raise HTTPException(status_code=401, detail="بيانات الدخول غير صحيحة.")
        if published and nid and western_digits(student["national_id"]) != nid:
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            raise HTTPException(status_code=401, detail="بيانات الدخول غير صحيحة.")

        throttle_key = f"student:{student['national_id']}"
        _portal_throttle_clear(connection, throttle_key)
        code = _qr_code_for(student["national_id"])
        connection.execute(
            """
            INSERT INTO portal_qr_passes(student_nid, pass_code, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(student_nid) DO UPDATE SET pass_code = excluded.pass_code
            """,
            (student["national_id"], code, _iso()),
        )
        session = _create_session(
            connection,
            "student",
            student["national_id"],
            student["national_id"],
            student["name"],
            {
                "grade": student.get("grade") or "",
                "section": student.get("section") or "",
                "qr_code": code,
            },
        )
        connection.commit()
        from .portal_owner_api import mask_nid

        student_payload = {
            "national_id_masked": mask_nid(student["national_id"]),
            "name": student["name"],
            "grade": student.get("grade") or "",
            "section": student.get("section") or "",
            "qr_code": code,
        }
        if not published:
            student_payload["national_id"] = student["national_id"]
        return {
            "ok": True,
            "token": session["token"],
            "actor_type": "student",
            "student": student_payload,
            "expires_at": session["expires_at"],
            "redirect": "portal-student.html",
        }
    finally:
        connection.close()


def _family_pin_ok(presented: str) -> bool:
    """على النشر العام يلزم PORTAL_FAMILY_PIN (≥٦)؛ محلياً يُقبل غيابه."""
    from .app_secrets import FAMILY_PIN_KEYS, read_secret

    expected = str(read_secret(*FAMILY_PIN_KEYS) or "").strip()
    attempt = str(presented or "").strip()
    if _published_or_remote_runtime():
        if len(expected) < 6:
            return False
        if len(attempt) != len(expected):
            return False
        try:
            return secrets.compare_digest(attempt, expected)
        except (TypeError, ValueError):
            return False
    if not expected:
        return True
    if len(attempt) != len(expected):
        return False
    try:
        return secrets.compare_digest(attempt, expected)
    except (TypeError, ValueError):
        return False


@router.post("/api/portal/login/parent")
def portal_login_parent(body: ParentLoginBody):
    """دخول ولي الأمر: جوال + هوية ابن كاملة (≥١٠) + رمز أسرة على النشر العام."""
    if not _portal_login_enabled():
        raise HTTPException(
            status_code=403,
            detail="دخول بوابة ولي الأمر مغلق في بيئة النشر العامة.",
        )
    connection = connect()
    try:
        _ensure(connection)
        phone_norm = normalize_phone(body.phone)
        child_nid = western_digits(body.student_national_id)
        nid_tail = western_digits(body.student_nid_tail)[-4:]
        throttle_key = f"parent:{phone_norm or child_nid or 'anon'}"
        _portal_throttle_guard(connection, throttle_key)

        if not _family_pin_ok(body.family_pin):
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            raise HTTPException(status_code=401, detail="بيانات الدخول غير صحيحة.")

        kids = children_by_phone(connection, body.phone)
        matched = [kid for kid in kids if western_digits(kid.get("national_id") or "") == child_nid]
        # هوية الابن ≥١٠؛ آخر ٤ اختيارية للتأكيد فقط ولا تكفي وحدها
        nid_ok = len(child_nid) >= 10
        tail_ok = True
        if nid_tail:
            tail_ok = len(nid_tail) == 4 and child_nid.endswith(nid_tail)
        if not phone_norm or not nid_ok or not matched or not tail_ok:
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            raise HTTPException(status_code=401, detail="بيانات الدخول غير صحيحة.")

        _portal_throttle_clear(connection, throttle_key)
        from .portal_owner_api import mask_nid

        safe_kids = []
        for kid in kids:
            item = dict(kid)
            item["national_id_masked"] = mask_nid(item.get("national_id") or "")
            # لا تُرجع الهوية الكاملة لولي الأمر في الاستجابة العامة
            if _published_or_remote_runtime():
                item.pop("national_id", None)
            safe_kids.append(item)
        session = _create_session(
            connection,
            "parent",
            phone_norm,
            matched[0]["national_id"],
            "ولي أمر",
            {
                "children": kids,
                "phone_norm": phone_norm,
                "verified_child": matched[0]["national_id"],
            },
        )
        connection.commit()
        return {
            "ok": True,
            "token": session["token"],
            "actor_type": "parent",
            "children": safe_kids,
            "expires_at": session["expires_at"],
            "redirect": "portal-parent.html",
        }
    finally:
        connection.close()


def _safe_student_view(student: dict) -> dict:
    """في النشر العام: اسم أول فقط + هوية مقنّعة بلا جوال كامل."""
    from .portal_owner_api import mask_nid

    published = _published_or_remote_runtime()
    name = str(student.get("name") or "").strip()
    if published and name:
        name = name.split()[0]
    out = {
        "national_id_masked": mask_nid(student.get("national_id") or ""),
        "name": name,
        "grade": student.get("grade") or "",
        "section": student.get("section") or student.get("classroom") or "",
        "status": student.get("status") or "",
    }
    if not published:
        out["national_id"] = student.get("national_id") or ""
        out["guardian_phone"] = student.get("guardian_phone") or ""
        out["phone_last4"] = student.get("phone_last4") or ""
    return out


@router.get("/api/portal/me")
def portal_me(x_portal_token: str = Header(default="")):
    session = _require_portal(x_portal_token)
    connection = connect()
    try:
        _ensure(connection)
        if session["actor_type"] == "student":
            student = find_student(connection, session["student_nid"]) or {}
            xp = _xp_total(connection, session["student_nid"])
            return {
                "actor_type": "student",
                "student": _safe_student_view(student),
                "xp": xp,
                "payload": session.get("payload") or {},
            }
        kids = (session.get("payload") or {}).get("children") or []
        if _published_or_remote_runtime():
            from .portal_owner_api import mask_nid

            safe_kids = []
            for kid in kids:
                item = dict(kid) if isinstance(kid, dict) else {}
                full_name = str(item.get("name") or item.get("student_name") or "").strip()
                item["name"] = full_name.split()[0] if full_name else ""
                item["national_id_masked"] = mask_nid(item.get("national_id") or "")
                item.pop("national_id", None)
                safe_kids.append(item)
            kids = safe_kids
        return {
            "actor_type": "parent",
            "children": kids,
            "payload": session.get("payload") or {},
        }
    finally:
        connection.close()


@router.post("/api/portal/logout")
def portal_logout(x_portal_token: str = Header(default="")):
    tok = str(x_portal_token or "").strip()
    if not tok:
        return {"ok": True}
    connection = connect()
    try:
        connection.execute("DELETE FROM portal_sessions WHERE token = ?", (tok,))
        connection.commit()
        return {"ok": True}
    finally:
        connection.close()


@router.get("/api/portal/student/home")
def portal_student_home(x_portal_token: str = Header(default="")):
    session = _require_portal(x_portal_token, ("student",))
    nid = session["student_nid"]
    connection = connect()
    try:
        _ensure(connection)
        student = find_student(connection, nid) or {}
        xp = _xp_total(connection, nid)
        recent = connection.execute(
            """
            SELECT mode, score_pct, xp_earned, finished_at, badge
            FROM (
              SELECT mode, score_pct, xp_earned, finished_at,
                     '' AS badge
              FROM portal_challenge_runs
              WHERE student_nid = ? AND finished_at != ''
              ORDER BY id DESC
              LIMIT 5
            )
            """,
            (nid,),
        ).fetchall()
        # enrich badges from detail_json
        runs = []
        for row in connection.execute(
            """
            SELECT mode, score_pct, xp_earned, finished_at, detail_json
            FROM portal_challenge_runs
            WHERE student_nid = ? AND finished_at != ''
            ORDER BY id DESC LIMIT 5
            """,
            (nid,),
        ):
            detail = {}
            try:
                detail = json.loads(row[4] or "{}")
            except json.JSONDecodeError:
                detail = {}
            runs.append(
                {
                    "mode": row[0],
                    "label": MODE_CONFIG.get(row[0], {}).get("label", row[0]),
                    "score_pct": row[1],
                    "xp_earned": row[2],
                    "finished_at": row[3],
                    "badge": detail.get("badge") or "",
                }
            )
        remedial = [
            {
                "subject": r[0],
                "skill": r[1],
                "plan": r[2],
                "status": r[3],
                "follow_up_date": r[4],
            }
            for r in connection.execute(
                """
                SELECT subject, skill, plan, status, follow_up_date
                FROM teacher_remedial
                WHERE student_id = ?
                ORDER BY id DESC LIMIT 10
                """,
                (nid,),
            )
        ]
        behavior = [
            {"program": r[0], "points": r[1], "note": r[2], "created_at": r[3]}
            for r in connection.execute(
                """
                SELECT program, points, note, created_at
                FROM portal_behavior_points
                WHERE student_nid = ?
                ORDER BY id DESC LIMIT 20
                """,
                (nid,),
            )
        ]
        behavior_totals = _behavior_totals(connection, nid)
        behavior_explain = None
        try:
            from .nafs_counsel_boost import student_boost_explain

            behavior_explain = student_boost_explain()
        except Exception:
            behavior_explain = None
        vouchers = [
            {"id": r[0], "title": r[1], "points_cost": r[2], "status": r[3], "created_at": r[4]}
            for r in connection.execute(
                """
                SELECT id, title, points_cost, status, created_at
                FROM portal_cafeteria_vouchers
                WHERE student_nid = ?
                ORDER BY id DESC LIMIT 10
                """,
                (nid,),
            )
        ]
        talent = connection.execute(
            "SELECT best_score, status FROM portal_talent_candidates WHERE student_nid = ?",
            (nid,),
        ).fetchone()
        try:
            from .portal_games_api import get_player_profile

            player = get_player_profile(connection, nid)
        except Exception:
            player = {"nickname": "", "avatar_id": "a1", "theme": "royal", "avatars": []}
        vault = None
        mastery = None
        history_n = 0
        finished_n = 0
        try:
            history_n = int(
                connection.execute(
                    "SELECT COUNT(*) FROM student_question_history WHERE student_nid = ?",
                    (nid,),
                ).fetchone()[0]
                or 0
            )
        except Exception:
            history_n = 0
        try:
            finished_n = int(
                connection.execute(
                    """
                    SELECT COUNT(*) FROM portal_challenge_runs
                    WHERE student_nid = ? AND finished_at != ''
                    """,
                    (nid,),
                ).fetchone()[0]
                or 0
            )
        except Exception:
            finished_n = 0
        try:
            from .nafs_adaptive_engine import vault_summary, mastery_index

            vault = vault_summary(connection, nid)
            if history_n or finished_n:
                mastery = mastery_index(connection, nid)
        except Exception:
            vault = None
            mastery = None
        week_goal = None
        try:
            from .nafs_weekly_etec import build_week_goal

            wg = build_week_goal(connection)
            week_goal = {
                "current_week": wg["current_week"],
                "current_week_ar": wg["current_week_ar"],
                "student_goal": wg["student_goal"],
                "teacher_goal": wg["teacher_goal"],
                "focus": (wg.get("current") or {}).get("focus") or "",
                "barcode": (wg.get("current") or {}).get("barcode") or "",
                "mock_label": (wg.get("current") or {}).get("mock_label") or "",
            }
        except Exception:
            week_goal = None
        program_noms = []
        try:
            from .nafs_enrich_bridge import ensure_enrich_bridge

            ensure_enrich_bridge(connection)
            program_noms = [
                {
                    "track_key": r[0],
                    "track_label": r[1],
                    "program_name": r[2],
                    "reason": r[3],
                    "etec_code": r[4],
                }
                for r in connection.execute(
                    """
                    SELECT track_key, track_label, program_name, reason, etec_code
                    FROM portal_program_nominations
                    WHERE student_nid = ? AND status = 'nominated'
                    ORDER BY score DESC
                    """,
                    (nid,),
                )
            ]
        except Exception:
            program_noms = []
        return {
            "student": _safe_student_view(student),
            "xp": xp,
            "player": player,
            "error_vault": vault,
            "mastery": mastery,
            "week_goal": week_goal,
            "program_nominations": program_noms,
            "modes": MODE_CONFIG,
            "recent_runs": runs,
            "remedial": remedial,
            "behavior": behavior,
            "behavior_totals": behavior_totals,
            "behavior_explain": behavior_explain,
            "cafeteria_vouchers": vouchers,
            "talent": (
                {"nominated": True, "best_score": talent[0], "status": talent[1]}
                if talent
                else {"nominated": False}
            ),
            "powerups": [
                {"id": "fifty", "label": "حذف إجابتين (٥٠:٥٠)", "per_run": 1},
                {"id": "hint", "label": "تلميح المعلم", "per_run": 1},
                {"id": "freeze", "label": "تجميد الوقت +١٥ ث", "per_run": 1},
            ],
        }
    finally:
        connection.close()


@router.post("/api/portal/challenge/start")
def portal_challenge_start(body: StartChallengeBody, x_portal_token: str = Header(default="")):
    session = _require_portal(x_portal_token, ("student",))
    mode = str(body.mode or MODE_DAILY).strip().lower()
    if mode not in MODE_CONFIG:
        raise HTTPException(status_code=400, detail="نمط التحدي غير معروف.")
    cfg = MODE_CONFIG[mode]
    connection = connect()
    try:
        _ensure(connection)
        try:
            from .nafs_adaptive_engine import ensure_on_boot as ensure_adaptive, smart_pick_questions

            ensure_adaptive(connection)
            student_nid = session["student_nid"]

            def _picker(connection, picked_mode, picked_domain, picked_count, _nid=student_nid):
                return _pick_questions(connection, picked_mode, picked_domain, picked_count, _nid)

            questions = smart_pick_questions(
                connection,
                student_nid,
                mode,
                str(body.domain or "").strip().lower(),
                cfg["count"],
                _picker,
            )
        except Exception:
            questions = _pick_questions(
                connection,
                mode,
                str(body.domain or "").strip().lower(),
                cfg["count"],
                session["student_nid"],
            )
        if not questions:
            raise HTTPException(status_code=404, detail="بنك الأسئلة فارغ.")
        started = _iso()
        detail: dict[str, Any] = {
            "question_ids": [q["id"] for q in questions],
            "correct_map": {str(q["id"]): q["correct"] for q in questions},
            "questions_full": {
                str(q["id"]): {
                    "stem": q.get("stem") or "",
                    "rationale": q.get("rationale") or "",
                    "choices": q.get("choices") or {},
                    "parametric": bool(q.get("parametric")),
                    "domain": q.get("domain") or "",
                    "skill": q.get("skill") or "",
                    "common_mistake": q.get("common_mistake") or "",
                    "grade_root": q.get("grade_root") or "",
                    "golden_rule": q.get("golden_rule") or "",
                    "wrong_example": q.get("wrong_example") or "",
                    "correct_example": q.get("correct_example") or "",
                }
                for q in questions
            },
            "seconds": cfg["seconds"],
            "xp_mult": cfg["xp_mult"],
            "powerups_left": {"fifty": 1, "hint": 1, "freeze": 1},
        }
        ghost = None
        if mode == MODE_DUEL:
            ghost = _pick_ghost(connection, session["student_nid"], len(questions), cfg["seconds"])
            detail["ghost"] = ghost
        cur = connection.execute(
            """
            INSERT INTO portal_challenge_runs
            (student_nid, mode, started_at, total_questions, domain_focus, detail_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                session["student_nid"],
                mode,
                started,
                len(questions),
                str(body.domain or ""),
                json.dumps(detail, ensure_ascii=False),
            ),
        )
        run_id = int(cur.lastrowid)
        connection.commit()
        payload = {
            "run_id": run_id,
            "mode": mode,
            "label": cfg["label"],
            "seconds": cfg["seconds"],
            "xp_mult": cfg["xp_mult"],
            "questions": [_public_question(q) for q in questions],
            "powerups_left": {"fifty": 1, "hint": 1, "freeze": 1},
        }
        if ghost:
            payload["ghost"] = ghost
            payload["duel"] = True
        return payload
    finally:
        connection.close()


@router.post("/api/portal/challenge/check")
def portal_challenge_check(body: CheckAnswerBody, x_portal_token: str = Header(default="")):
    """تحقق فوري مع بطاقة «احذر الفخ» عند الخطأ."""
    session = _require_portal(x_portal_token, ("student",))
    connection = connect()
    try:
        _ensure(connection)
        row = connection.execute(
            "SELECT student_nid, detail_json FROM portal_challenge_runs WHERE id = ? AND finished_at = ''",
            (body.run_id,),
        ).fetchone()
        if not row or row[0] != session["student_nid"]:
            raise HTTPException(status_code=404, detail="جولة غير موجودة.")
        detail = json.loads(row[1] or "{}")
        qid = str(body.question_id)
        expected = str((detail.get("correct_map") or {}).get(qid) or "").upper()
        choice = str(body.choice or "").upper()
        ok = bool(expected) and choice == expected
        q_full = (detail.get("questions_full") or {}).get(qid) or {}
        payload = {
            "ok": ok,
            "question_id": body.question_id,
            "choice": choice,
        }
        if not ok:
            from .nafs_misconception_lab import SKILL_ROOTS, SKILL_TRAPS, ETEC_INDICATORS

            skill = q_full.get("skill") or ""
            domain = q_full.get("domain") or ""
            trap = SKILL_TRAPS.get(skill) or (
                q_full.get("golden_rule") or "راجع القاعدة الذهبية للمهارة.",
                q_full.get("common_mistake") or "خطأ شائع في هذه المهارة.",
            )
            rule, mistake = trap
            mistake = q_full.get("common_mistake") or mistake
            rule = q_full.get("golden_rule") or rule
            root = q_full.get("grade_root") or SKILL_ROOTS.get(skill, "٣م")
            wrong_ex = q_full.get("wrong_example") or mistake
            correct_ex = q_full.get("correct_example") or rule
            if root in ("١م", "1م", "١", "1"):
                remedial_hint = "الجذر من الصف الأول متوسط — تمرّن أولاً على أساسيات المهارة ثم عد للسؤال."
                remedial_label = "تمرين علاجي على جذر ١م"
            elif root in ("٢م", "2م", "٢", "2"):
                remedial_hint = "الجذر من الصف الثاني متوسط — راجع المهارة السابقة بنظير مبسّط."
                remedial_label = "تمرين علاجي على جذر ٢م"
            else:
                remedial_hint = "ثبّت القاعدة الذهبية ثم أجب عن نظير رقمي لاستعادة نصف النقاط."
                remedial_label = "سؤال إنقاذ فوري"
            try:
                from .nafs_misconception_lab import SCHEMA_EXTRA

                connection.executescript(SCHEMA_EXTRA)
            except Exception:
                pass
            connection.execute(
                """
                INSERT INTO portal_misconception_events(
                  student_nid, question_id, domain, skill, chosen, correct, trap_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session["student_nid"],
                    body.question_id,
                    domain,
                    skill,
                    choice,
                    expected,
                    skill or domain,
                    _iso(),
                ),
            )
            visual = None
            try:
                from .nafs_adaptive_engine import upsert_error_vault, _visual_card

                q_full_local = dict(q_full)
                q_full_local["id"] = body.question_id
                q_full_local["domain"] = domain
                q_full_local["skill"] = skill
                q_full_local["common_mistake"] = mistake
                q_full_local["golden_rule"] = rule
                q_full_local["grade_root"] = root
                q_full_local["wrong_example"] = wrong_ex
                q_full_local["correct_example"] = correct_ex
                upsert_error_vault(connection, session["student_nid"], q_full_local, choice, expected, False)
                visual = _visual_card(domain, mistake, rule, wrong_ex, correct_ex)
            except Exception:
                visual = None
            connection.commit()
            etec = ETEC_INDICATORS.get(domain, {}) or {}
            payload["trap"] = {
                "title": "احذر الفخ!",
                "common_mistake": mistake,
                "golden_rule": rule,
                "grade_root": root,
                "domain": domain,
                "skill": skill,
                "etec": etec,
                "etec_code_ar": etec.get("code_ar") or etec.get("code") or "",
                "rationale": q_full.get("rationale") or "",
                "wrong_example": wrong_ex,
                "correct_example": correct_ex,
                "remedial_hint": remedial_hint,
                "remedial_label": remedial_label,
                "visual": visual,
            }
        else:
            try:
                from .nafs_adaptive_engine import upsert_error_vault

                q_full_ok = dict(q_full)
                q_full_ok["id"] = body.question_id
                upsert_error_vault(connection, session["student_nid"], q_full_ok, choice, expected, True)
            except Exception:
                pass
            connection.commit()
        return payload
    finally:
        connection.close()


@router.get("/api/portal/challenge/duel-progress")
def portal_duel_progress(run_id: int, elapsed_sec: float = 0, answered: int = 0, x_portal_token: str = Header(default="")):
    """شريط تقدم الخصم الشبح في المبارزة حسب الزمن المنقضي."""
    session = _require_portal(x_portal_token, ("student",))
    connection = connect()
    try:
        _ensure(connection)
        row = connection.execute(
            "SELECT student_nid, mode, detail_json, total_questions FROM portal_challenge_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if not row or row[0] != session["student_nid"]:
            raise HTTPException(status_code=404, detail="جولة غير موجودة.")
        detail = json.loads(row[2] or "{}")
        ghost = detail.get("ghost") or {}
        pace = ghost.get("ghost_pace_sec") or []
        ghost_answered = sum(1 for t in pace if float(elapsed_sec) >= float(t))
        total = max(int(row[3] or len(pace) or 1), 1)
        return {
            "run_id": run_id,
            "you_answered": int(answered),
            "you_pct": round(100.0 * int(answered) / total, 1),
            "ghost_name": ghost.get("ghost_name") or "زميل",
            "ghost_answered": min(ghost_answered, total),
            "ghost_pct": round(100.0 * min(ghost_answered, total) / total, 1),
            "ghost_target_score": ghost.get("ghost_target_score"),
        }
    finally:
        connection.close()


@router.post("/api/portal/challenge/powerup")
def portal_challenge_powerup(body: PowerupBody, x_portal_token: str = Header(default="")):
    session = _require_portal(x_portal_token, ("student",))
    connection = connect()
    try:
        _ensure(connection)
        row = connection.execute(
            "SELECT student_nid, detail_json FROM portal_challenge_runs WHERE id = ? AND finished_at = ''",
            (body.run_id,),
        ).fetchone()
        if not row or row[0] != session["student_nid"]:
            raise HTTPException(status_code=404, detail="جولة غير موجودة.")
        detail = json.loads(row[1] or "{}")
        left = detail.get("powerups_left") or {}
        key = str(body.powerup or "").strip().lower()
        if key not in ("fifty", "hint", "freeze"):
            raise HTTPException(status_code=400, detail="بطاقة مساعدة غير معروفة.")
        if int(left.get(key) or 0) <= 0:
            raise HTTPException(status_code=400, detail="استُهلكت هذه البطاقة في الجولة.")
        left[key] = int(left.get(key) or 0) - 1
        detail["powerups_left"] = left
        result: dict[str, Any] = {"powerup": key, "powerups_left": left}
        qid = int(body.question_id or 0)
        if key == "fifty" and qid:
            cmap = detail.get("correct_map") or {}
            correct = str(cmap.get(str(qid)) or "A").upper()
            options = [c for c in ("A", "B", "C", "D") if c != correct]
            random.shuffle(options)
            result["remove"] = options[:2]
            result["keep"] = [correct, options[2]]
        elif key == "hint" and qid:
            q_full = (detail.get("questions_full") or {}).get(str(qid)) or {}
            if q_full.get("rationale") or q_full.get("skill"):
                text = str(q_full.get("rationale") or q_full.get("skill") or "")
                result["hint"] = text[:48] + ("…" if len(text) > 48 else "")
            else:
                qrow = connection.execute(
                    "SELECT rationale, skill FROM nafs_question_bank WHERE id = ?",
                    (qid,),
                ).fetchone()
                result["hint"] = (qrow[1] if qrow else "") or "راجع المهارة المستهدفة ثم استبعد الخيارات البعيدة."
                if qrow and qrow[0]:
                    # تلميح جزئي بلا كشف الإجابة كاملة
                    text = str(qrow[0])
                    result["hint"] = text[:48] + ("…" if len(text) > 48 else "")
        elif key == "freeze":
            result["extra_seconds"] = 15
        connection.execute(
            "UPDATE portal_challenge_runs SET detail_json = ? WHERE id = ?",
            (json.dumps(detail, ensure_ascii=False), body.run_id),
        )
        connection.execute(
            """
            INSERT INTO portal_powerup_uses(student_nid, run_id, powerup, used_at)
            VALUES (?, ?, ?, ?)
            """,
            (session["student_nid"], body.run_id, key, _iso()),
        )
        connection.commit()
        return result
    finally:
        connection.close()


@router.post("/api/portal/challenge/finish")
def portal_challenge_finish(body: FinishBody, x_portal_token: str = Header(default="")):
    session = _require_portal(x_portal_token, ("student",))
    connection = connect()
    try:
        _ensure(connection)
        row = connection.execute(
            """
            SELECT student_nid, mode, started_at, total_questions, detail_json
            FROM portal_challenge_runs WHERE id = ? AND finished_at = ''
            """,
            (body.run_id,),
        ).fetchone()
        if not row or row[0] != session["student_nid"]:
            raise HTTPException(status_code=404, detail="جولة غير موجودة.")
        detail = json.loads(row[4] or "{}")
        correct_map = detail.get("correct_map") or {}
        xp_mult = int(detail.get("xp_mult") or MODE_CONFIG.get(row[1], {}).get("xp_mult") or 1)
        answers = body.answers or []
        correct_count = 0
        xp = 0
        streak = 0
        best_streak = 0
        for ans in answers:
            qid = str(ans.get("question_id") or "")
            choice = str(ans.get("choice") or "").upper()
            elapsed = float(ans.get("elapsed_sec") or 0)
            expected = str(correct_map.get(qid) or "").upper()
            is_ok = bool(expected) and choice == expected
            if is_ok:
                correct_count += 1
                streak += 1
                best_streak = max(best_streak, streak)
                gain = 10
                if elapsed and elapsed <= 12:
                    gain += 5
                if streak >= 3:
                    gain *= 2
                gain *= xp_mult
                xp += gain
            else:
                streak = 0
        from .nafs_endround_review import review_from_challenge_answers

        def _lookup_bank(qid_int: int):
            return connection.execute(
                "SELECT stem, rationale, choice_a, choice_b, choice_c, choice_d FROM nafs_question_bank WHERE id = ?",
                (qid_int,),
            ).fetchone()

        review_pack = review_from_challenge_answers(
            answers,
            correct_map=correct_map,
            questions_full=detail.get("questions_full") or {},
            lookup_row=_lookup_bank,
        )
        reviewed = review_pack.get("items") or []
        total = max(int(row[3] or len(answers) or 1), 1)
        score_pct = round(100.0 * correct_count / total, 1)
        prev = connection.execute(
            """
            SELECT score_pct FROM portal_challenge_runs
            WHERE student_nid = ? AND finished_at != '' AND id != ?
            ORDER BY id DESC LIMIT 1
            """,
            (session["student_nid"], body.run_id),
        ).fetchone()
        prev_best = float(prev[0]) if prev and prev[0] is not None else None
        badge = _badge_for(score_pct, prev_best)
        detail["badge"] = badge
        detail["review"] = reviewed
        detail["review_summary"] = {
            "total": review_pack.get("total"),
            "correct_count": review_pack.get("correct_count"),
            "wrong_count": review_pack.get("wrong_count"),
            "total_ar": review_pack.get("total_ar"),
            "correct_count_ar": review_pack.get("correct_count_ar"),
            "wrong_count_ar": review_pack.get("wrong_count_ar"),
        }
        ghost = detail.get("ghost") or {}
        duel_result = None
        if row[1] == MODE_DUEL and ghost:
            duel_result = {
                "ghost_name": ghost.get("ghost_name") or "زميل",
                "ghost_target_score": ghost.get("ghost_target_score"),
                "you_score": score_pct,
                "won": score_pct >= float(ghost.get("ghost_target_score") or 0),
            }
            detail["duel_result"] = duel_result
        finished = _iso()
        started = datetime.fromisoformat(str(row[2]))
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        duration = max(0, int((_now() - started).total_seconds()))
        connection.execute(
            """
            UPDATE portal_challenge_runs
            SET finished_at = ?, duration_sec = ?, correct_count = ?, score_pct = ?,
                xp_earned = ?, streak_best = ?, detail_json = ?
            WHERE id = ?
            """,
            (finished, duration, correct_count, score_pct, xp, best_streak, json.dumps(detail, ensure_ascii=False), body.run_id),
        )
        if xp:
            connection.execute(
                """
                INSERT INTO portal_xp_ledger(student_nid, event_type, xp, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    session["student_nid"],
                    f"challenge:{row[1]}",
                    xp,
                    json.dumps({"run_id": body.run_id, "score_pct": score_pct}, ensure_ascii=False),
                    finished,
                ),
            )
        talent_flag = None
        risk_flag = None
        try:
            from .portal_radar_api import (
                ensure_radar_tables,
                evaluate_performance_risk,
                maybe_nominate_talent,
            )

            ensure_radar_tables(connection)
            talent_flag = maybe_nominate_talent(connection, session["student_nid"], score_pct, body.run_id)
            risk_flag = evaluate_performance_risk(connection, session["student_nid"])
        except Exception:
            talent_flag = None
            risk_flag = None
        mastery_pack = None
        vault_pack = None
        try:
            from .nafs_adaptive_engine import apply_run_outcomes, mastery_index, vault_summary

            apply_run_outcomes(
                connection,
                session["student_nid"],
                str(row[1] or ""),
                reviewed,
                detail.get("questions_full") or {},
            )
            mastery_pack = mastery_index(connection, session["student_nid"])
            vault_pack = vault_summary(connection, session["student_nid"])
        except Exception:
            mastery_pack = None
            vault_pack = None
        # المرحلة ٤: تحفيز موحّد (قدوة/رفق/نخبة/مقصف) بعد تحديث المخزن
        boost_pack = None
        try:
            from .nafs_counsel_boost import apply_challenge_boosts

            boost_pack = apply_challenge_boosts(
                connection,
                session["student_nid"],
                mode=str(row[1] or ""),
                score_pct=score_pct,
                best_streak=best_streak,
                run_id=body.run_id,
            )
        except Exception:
            boost_pack = None
        if boost_pack:
            behavior_totals = boost_pack.get("behavior_totals") or _behavior_totals(
                connection, session["student_nid"]
            )
            voucher = boost_pack.get("cafeteria_voucher")
        else:
            behavior_totals = _behavior_totals(connection, session["student_nid"])
            voucher = _ensure_cafeteria_voucher(
                connection, session["student_nid"], int(behavior_totals.get("total") or 0)
            )
        program_noms = []
        try:
            from .nafs_enrich_bridge import sync_student_programs

            program_noms = sync_student_programs(connection, session["student_nid"])
        except Exception:
            program_noms = []
        # المرحلة ٤ ختام التحدي: أعمدة التقدّم + أسطورة نافس من السجلات الحقيقية
        pulse = None
        endround_ctx = None
        tier_pack = None
        coach_pack = None
        try:
            from .nafs_challenge_tiers import coaching_from_round, resolve_tier
            from .nafs_endround_legend import build_endround_context
            from .nafs_endround_progress import build_progress_pulse, fetch_challenge_runs

            mode_key = str(row[1] or "")
            tier_pack = resolve_tier(mode=mode_key)
            detail["tier"] = tier_pack.get("id") or ""
            connection.execute(
                "UPDATE portal_challenge_runs SET detail_json = ? WHERE id = ?",
                (json.dumps(detail, ensure_ascii=False), body.run_id),
            )
            pulse = build_progress_pulse(
                fetch_challenge_runs(connection, session["student_nid"], mode=mode_key or None),
                limit=7,
            )
            coach_pack = coaching_from_round(
                score=correct_count,
                total=total,
                combo_best=best_streak,
                elapsed_sec=float(duration or 0),
                tier_label=tier_pack.get("label") or "",
            )
            endround_ctx = build_endround_context(
                connection,
                student_nid=session["student_nid"],
                game="challenges",
                accuracy_pct=score_pct,
                attempts_asc=pulse.get("attempts") or [],
                period_start=_period_start("week"),
            )
        except Exception:
            pulse = None
            endround_ctx = None
            tier_pack = None
            coach_pack = None
        connection.commit()
        return {
            "run_id": body.run_id,
            "correct_count": correct_count,
            "total": total,
            "score_pct": score_pct,
            "xp_earned": xp,
            "xp_total": _xp_total(connection, session["student_nid"]),
            "streak_best": best_streak,
            "badge": badge,
            "review": reviewed,
            "review_summary": detail.get("review_summary") or {
                "total": total,
                "correct_count": correct_count,
                "wrong_count": max(0, total - correct_count),
            },
            "mastery": mastery_pack,
            "error_vault": vault_pack,
            "duel": duel_result,
            "behavior_totals": behavior_totals,
            "cafeteria_voucher": voucher,
            "behavior_awards": (boost_pack or {}).get("awards") or [],
            "elite": (boost_pack or {}).get("elite"),
            "talent": talent_flag,
            "risk_alert": risk_flag,
            "program_nominations": [
                {
                    "track_key": p["track_key"],
                    "track_label": p["track_label"],
                    "program_name": p["program_name"],
                }
                for p in (program_noms or [])
            ],
            "tier": tier_pack,
            "coaching": coach_pack,
            "progress_pulse": pulse,
            "endround": endround_ctx,
            "etec": "3-1-1-3",
            "etec_ar": "٣-١-١-٣",
        }
    finally:
        connection.close()


def _period_start(kind: str) -> str:
    now = _now()
    if kind == "day":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif kind == "week":
        start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return _iso(start)


@router.get("/api/portal/leaderboards")
def portal_leaderboards(x_portal_token: str = Header(default="")):
    _require_portal(x_portal_token)
    connection = connect()
    try:
        _ensure(connection)

        def board(kind: str) -> list[dict]:
            start = _period_start(kind)
            rows = connection.execute(
                """
                SELECT r.student_nid, s.name, s.grade, s.classroom,
                       SUM(r.xp_earned) AS xp, AVG(r.score_pct) AS avg_score, COUNT(*) AS runs
                FROM portal_challenge_runs r
                LEFT JOIN noor_students s ON s.national_id = r.student_nid
                WHERE r.finished_at >= ? AND r.finished_at != ''
                GROUP BY r.student_nid
                ORDER BY xp DESC, avg_score DESC
                LIMIT 20
                """,
                (start,),
            ).fetchall()
            try:
                from .portal_games_api import player_display_name
            except Exception:
                player_display_name = None
            out = []
            for i, row in enumerate(rows):
                formal = row[1] or ""
                shown = (
                    player_display_name(connection, row[0], formal)
                    if player_display_name
                    else (formal.split()[0] if formal else "")
                )
                from .portal_owner_api import mask_nid

                entry = {
                    "rank": i + 1,
                    "national_id_masked": mask_nid(row[0]),
                    "name": shown,
                    "grade": row[2] or "",
                    "section": row[3] or "",
                    "xp": int(row[4] or 0),
                    "avg_score": round(float(row[5] or 0), 1),
                    "runs": int(row[6] or 0),
                    "_nid": row[0],
                }
                # الاسم الكامل لا يُعاد في النشر العام
                if not _published_or_remote_runtime():
                    entry["formal_name"] = formal
                out.append(entry)
            return out

        class_rows = connection.execute(
            """
            SELECT s.grade, s.classroom, SUM(r.xp_earned) AS xp, COUNT(DISTINCT r.student_nid) AS students
            FROM portal_challenge_runs r
            JOIN noor_students s ON s.national_id = r.student_nid
            WHERE r.finished_at >= ? AND r.finished_at != ''
            GROUP BY s.grade, s.classroom
            ORDER BY xp DESC
            """,
            (_period_start("week"),),
        ).fetchall()
        classes = [
            {
                "rank": i + 1,
                "label": _section_key(row[0] or "", row[1] or ""),
                "grade": row[0] or "",
                "section": row[1] or "",
                "xp": int(row[2] or 0),
                "students": int(row[3] or 0),
            }
            for i, row in enumerate(class_rows)
            if (row[0] or row[1])
        ]
        # شارات برامج من جسر الإثراء (إن وُجدت) — بلا قاعدة موازية
        program_map: dict[str, list[str]] = {}
        try:
            from .nafs_enrich_bridge import ensure_enrich_bridge

            ensure_enrich_bridge(connection)
            for pr in connection.execute(
                """
                SELECT student_nid, track_label FROM portal_program_nominations
                WHERE status = 'nominated'
                """
            ):
                program_map.setdefault(pr[0], [])
                if pr[1] and pr[1] not in program_map[pr[0]]:
                    program_map[pr[0]].append(pr[1])
        except Exception:
            program_map = {}

        def attach(rows: list[dict]) -> list[dict]:
            cleaned = []
            for row in rows:
                nid = row.pop("_nid", "") or ""
                row["programs"] = program_map.get(nid, [])
                row.pop("national_id", None)
                cleaned.append(row)
            return cleaned

        return {
            "day": attach(board("day")),
            "week": attach(board("week")),
            "month": attach(board("month")),
            "classes_week": classes,
            "programs_legend": ["موهبة", "إثراء", "قارئ الحصيف", "تحدي الأرقام"],
        }
    finally:
        connection.close()


@router.post("/api/portal/counseling")
def portal_counseling(body: CounselBody, x_portal_token: str = Header(default="")):
    session = _require_portal(x_portal_token, ("student",))
    msg = str(body.message or "").strip()
    if len(msg) < 5:
        raise HTTPException(status_code=400, detail="نص الاستشارة قصير جداً.")
    connection = connect()
    try:
        _ensure(connection)
        student = find_student(connection, session["student_nid"]) or {}
        connection.execute(
            """
            INSERT INTO portal_counseling(student_nid, student_name, message, status, created_at)
            VALUES (?, ?, ?, 'new', ?)
            """,
            (session["student_nid"], student.get("name") or session.get("display_name") or "", msg, _iso()),
        )
        connection.commit()
        return {"ok": True, "message": "وُجّهت استشارتك بسرية إلى الموجه الطلابي."}
    finally:
        connection.close()


@router.get("/api/portal/parent/home")
def portal_parent_home(x_portal_token: str = Header(default="")):
    """منزل ولي الأمر — يُثرى بحزمة إغلاق الحلقة الأسرية (المرحلة ٣) عند التوفر."""
    session = _require_portal(x_portal_token, ("parent",))
    children = (session.get("payload") or {}).get("children") or []
    phone = (session.get("payload") or {}).get("phone_norm") or session.get("actor_key") or ""
    connection = connect()
    try:
        _ensure(connection)
        try:
            from .nafs_family_loop import build_child_loop, ensure_family_loop

            ensure_family_loop(connection)
            use_loop = True
        except Exception:
            use_loop = False
        out = []
        for child in children:
            nid = child.get("national_id") or ""
            runs = connection.execute(
                """
                SELECT mode, score_pct, xp_earned, finished_at
                FROM portal_challenge_runs
                WHERE student_nid = ? AND finished_at != ''
                ORDER BY id DESC LIMIT 8
                """,
                (nid,),
            ).fetchall()
            run_rows = [
                {
                    "mode": r[0],
                    "label": MODE_CONFIG.get(r[0], {}).get("label", r[0]),
                    "score_pct": r[1],
                    "xp_earned": r[2],
                    "finished_at": r[3],
                }
                for r in runs
            ]
            if use_loop:
                pack = build_child_loop(
                    connection,
                    phone,
                    child,
                    xp=_xp_total(connection, nid),
                    runs=run_rows,
                )
                out.append(pack)
                continue
            remedial = connection.execute(
                """
                SELECT subject, skill, status, follow_up_date
                FROM teacher_remedial WHERE student_id = ? ORDER BY id DESC LIMIT 8
                """,
                (nid,),
            ).fetchall()
            out.append(
                {
                    "student": child,
                    "xp": _xp_total(connection, nid),
                    "runs": run_rows,
                    "remedial": [
                        {"subject": r[0], "skill": r[1], "status": r[2], "follow_up_date": r[3]}
                        for r in remedial
                    ],
                }
            )
        return {
            "children": out,
            "evidence_code": "1-3-1-2",
            "evidence_code_ar": "١-٣-١-٢",
        }
    finally:
        connection.close()
