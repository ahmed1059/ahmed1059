# دخول الطالب بالبريد الوزاري وكلمة المرور، وملف بياناته فقط.
from __future__ import annotations

import hashlib

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel

from .database import connect
from .portal_directory import (
    AUTH_FAIL,
    directory_by_email,
    ensure_directory,
    is_school_code,
    to_eastern,
    western_digits,
)

router = APIRouter(tags=["portal-directory"])


class ClaimBody(BaseModel):
    email: str = ""
    mobile: str = ""
    password: str = ""
    confirm: str = ""


class PasswordLoginBody(BaseModel):
    email: str = ""
    password: str = ""


class ModeBody(BaseModel):
    email: str = ""


class OwnPasswordBody(BaseModel):
    current_password: str = ""
    password: str = ""
    confirm: str = ""
    student_nid: str = ""


class ResetBody(BaseModel):
    student_nid: str = ""


def _fail() -> None:
    raise HTTPException(status_code=401, detail=AUTH_FAIL)


def _password_ok(password: str, confirm: str, student_nid: str) -> bool:
    secret = str(password or "")
    if len(secret) < 8 or secret != str(confirm or ""):
        return False
    digits = "".join(ch for ch in student_nid if ch.isdigit())
    if digits and secret == digits:
        return False
    return True


def _mobile_digits(value: str) -> str:
    return "".join(ch for ch in western_digits(value) if ch.isdigit())


def _mobile_confirms(row: dict, given: str) -> bool:
    """الجوال يؤكد صف البريد نفسه. لا يختار طالبًا آخر، ولا يقبل رقمًا غير معياري."""
    if int(row.get("mobile_standard") or 0) != 1:
        return False
    stored = _mobile_digits(row.get("mobile") or "")
    typed = _mobile_digits(given)
    return bool(stored) and stored == typed


def _credential_hash(connection, student_nid: str) -> str:
    row = connection.execute(
        "SELECT password_hash FROM portal_credentials WHERE student_nid = ?",
        (student_nid,),
    ).fetchone()
    return str(row[0] or "") if row else ""


@router.post("/api/portal/account/mode")
def portal_account_mode(body: ModeBody):
    """يميز أول تعيين عن الدخول اللاحق. لا يُرجع البريد ولا الجوال ولا كلمة المرور."""
    connection = connect()
    try:
        ensure_directory(connection)
        row = directory_by_email(connection, body.email)
        if not row or not _credential_hash(connection, row["student_nid"]):
            return {"mode": "claim"}
        return {"mode": "login"}
    finally:
        connection.close()


def _require_portal_login() -> None:
    """نفس بوابة دخول الطالب وولي الأمر: النشر يُغلق المسار ما لم يُفعَّل صراحة."""
    from .portal_session_api import _portal_login_enabled

    if not _portal_login_enabled():
        raise HTTPException(
            status_code=403,
            detail="دخول بوابة الطالب مغلق في بيئة النشر العامة.",
        )


@router.post("/api/portal/account/claim")
def portal_account_claim(body: ClaimBody):
    _require_portal_login()
    from .access import hash_password
    from .portal_session_api import (
        _create_session,
        _ensure,
        _iso,
        _portal_throttle_clear,
        _portal_throttle_fail,
        _portal_throttle_guard,
    )

    if is_school_code(body.email):
        _fail()
    connection = connect()
    try:
        ensure_directory(connection)
        _ensure(connection)
        row = directory_by_email(connection, body.email)
        throttle_key = "claim:" + hashlib.sha256(
            (body.email or "anon").strip().lower().encode("utf-8")
        ).hexdigest()[:24]
        _portal_throttle_guard(connection, throttle_key)
        if not row:
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            _fail()
        if not _mobile_confirms(row, body.mobile) or not _password_ok(
            body.password, body.confirm, row["student_nid"]
        ):
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            _fail()
        if _credential_hash(connection, row["student_nid"]):
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            _fail()
        stamp = _iso()
        inserted = connection.execute(
            """
            INSERT INTO portal_credentials(student_nid, password_hash, created_at, updated_at)
            SELECT ?, ?, ?, ?
            WHERE NOT EXISTS (
                SELECT 1 FROM portal_credentials WHERE student_nid = ?
            )
            """,
            (row["student_nid"], hash_password(body.password), stamp, stamp, row["student_nid"]),
        )
        if inserted.rowcount != 1:
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            _fail()
        _portal_throttle_clear(connection, throttle_key)
        session = _create_session(
            connection,
            "student",
            row["student_nid"],
            row["student_nid"],
            "",
            {},
        )
        connection.commit()
        return {
            "ok": True,
            "token": session["token"],
            "actor_type": "student",
            "expires_at": session["expires_at"],
            "redirect": "portal-student.html",
        }
    finally:
        connection.close()


@router.post("/api/portal/login/password")
def portal_login_password(body: PasswordLoginBody):
    _require_portal_login()
    from .access import verify_password
    from .portal_session_api import (
        _create_session,
        _ensure,
        _portal_throttle_clear,
        _portal_throttle_fail,
        _portal_throttle_guard,
    )

    if is_school_code(body.email):
        _fail()
    connection = connect()
    try:
        ensure_directory(connection)
        _ensure(connection)
        row = directory_by_email(connection, body.email)
        throttle_key = "login:" + hashlib.sha256(
            (body.email or "anon").strip().lower().encode("utf-8")
        ).hexdigest()[:24]
        _portal_throttle_guard(connection, throttle_key)
        stored = _credential_hash(connection, row["student_nid"]) if row else ""
        if not row or not stored or not verify_password(body.password, stored):
            _portal_throttle_fail(connection, throttle_key)
            connection.commit()
            _fail()
        _portal_throttle_clear(connection, throttle_key)
        session = _create_session(
            connection,
            "student",
            row["student_nid"],
            row["student_nid"],
            "",
            {},
        )
        connection.commit()
        return {
            "ok": True,
            "token": session["token"],
            "actor_type": "student",
            "expires_at": session["expires_at"],
            "redirect": "portal-student.html",
        }
    finally:
        connection.close()


@router.post("/api/portal/account/password")
def portal_account_password(body: OwnPasswordBody, x_portal_token: str = Header(default="")):
    from .access import hash_password, verify_password
    from .portal_session_api import _ensure, _iso, _require_portal

    session = _require_portal(x_portal_token, ("student",))
    target = session["student_nid"]
    connection = connect()
    try:
        ensure_directory(connection)
        _ensure(connection)
        stored = _credential_hash(connection, target)
        if not stored or not verify_password(body.current_password, stored):
            _fail()
        if not _password_ok(body.password, body.confirm, target):
            _fail()
        connection.execute(
            "UPDATE portal_credentials SET password_hash = ?, updated_at = ? WHERE student_nid = ?",
            (hash_password(body.password), _iso(), target),
        )
        connection.commit()
        return {"ok": True}
    finally:
        connection.close()


@router.post("/api/portal/account/reset")
def portal_account_reset(
    body: ResetBody,
    x_session_token: str = Header(default=""),
    x_portal_token: str = Header(default=""),
):
    from .access import require_principal
    from .portal_session_api import _require_portal

    portal_token = str(x_portal_token or "").strip()
    if portal_token:
        try:
            _require_portal(portal_token)
        except HTTPException:
            _fail()
        raise HTTPException(status_code=403, detail="صلاحية غير كافية")
    try:
        require_principal(str(x_session_token or "").strip())
    except PermissionError as error:
        message = str(error)
        status = 401 if message == "لا جلسة" else 403
        raise HTTPException(status_code=status, detail=message) from error
    nid = "".join(ch for ch in str(body.student_nid or "") if ch.isdigit())
    connection = connect()
    try:
        ensure_directory(connection)
        row = connection.execute(
            "SELECT student_nid FROM portal_directory WHERE student_nid = ?",
            (nid,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="غير موجود")
        connection.execute("DELETE FROM portal_credentials WHERE student_nid = ?", (nid,))
        connection.commit()
        return {"ok": True}
    finally:
        connection.close()


def _rows(connection, sql: str, nid: str) -> list[dict]:
    try:
        fetched = connection.execute(sql, (nid,)).fetchall()
    except Exception:
        return []
    return fetched


@router.get("/api/portal/student/file")
def portal_student_file(
    student_nid: str = Query(default=""),
    x_portal_token: str = Header(default=""),
):
    from .portal_session_api import _require_portal

    session = _require_portal(x_portal_token, ("student",))
    asked = "".join(ch for ch in str(student_nid or "") if ch.isdigit())
    if asked and asked != "".join(ch for ch in session["student_nid"] if ch.isdigit()):
        raise HTTPException(status_code=403, detail="صلاحية غير كافية")
    nid = session["student_nid"]
    connection = connect()
    try:
        remedial_raw = _rows(
            connection,
            """
            SELECT subject, skill, status, follow_up_date
            FROM teacher_remedial WHERE student_id = ? ORDER BY id DESC LIMIT 20
            """,
            nid,
        )
        enrich_raw = _rows(
            connection,
            """
            SELECT subject, program, activity, status
            FROM teacher_enrichment WHERE student_id = ? ORDER BY id DESC LIMIT 20
            """,
            nid,
        )
        support_raw = _rows(
            connection,
            """
            SELECT category, academic_year, status, support_type
            FROM students_support WHERE national_id = ? ORDER BY id DESC LIMIT 20
            """,
            nid,
        )
        remedial = [
            {
                "subject": r[0] or "",
                "skill": r[1] or "",
                "status": r[2] or "",
                "follow_up_date": r[3] or "",
                "follow_up_date_ar": to_eastern(r[3] or ""),
            }
            for r in remedial_raw
        ]
        enrichment = [
            {"subject": r[0] or "", "program": r[1] or "", "activity": r[2] or "", "status": r[3] or ""}
            for r in enrich_raw
        ]
        support = [
            {
                "category": r[0] or "",
                "academic_year": r[1] or "",
                "academic_year_ar": to_eastern(r[1] or ""),
                "status": r[2] or "",
                "support_type": r[3] or "",
            }
            for r in support_raw
        ]
        payload = {
            "ok": True,
            "remedial": remedial,
            "enrichment": enrichment,
            "support": support,
            "remedial_count": len(remedial),
            "remedial_count_ar": to_eastern(len(remedial)),
        }
        algebra = [item["skill"] for item in remedial if "الجبر" in str(item["skill"])]
        if algebra:
            payload["algebra"] = {"skill": algebra[0], "skill_ar": algebra[0]}
        return payload
    finally:
        connection.close()
