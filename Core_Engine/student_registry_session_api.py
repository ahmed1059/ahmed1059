# سجل طلاب المدرسة للعرض والطباعة. المصدر جدول noor_students. الملف المحفوظ لا يُحذف ولا يُعرض.

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from .database import connect

router = APIRouter(tags=["session-student-registry"])


def _token(value: str) -> str:
    return str(value or "").strip()


def _require_user(x_session_token: str) -> dict:
    from .access import require_user

    try:
        return require_user(_token(x_session_token))
    except PermissionError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


def _year() -> str:
    try:
        from .teacher_deliverables_api import stored_academic_year

        return stored_academic_year() or "1448-1449"
    except Exception:
        return "1448-1449"


def _ensure_guardian_name(connection) -> None:
    """اسم ولي الأمر الذي يكتبه المدير. ليس جوالاً ولا يُنشئ صفاً."""
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(noor_students)")}
    if "guardian_name" in columns:
        return
    connection.execute("ALTER TABLE noor_students ADD COLUMN guardian_name TEXT")
    connection.commit()


def active_student_rows(connection) -> list[dict]:
    _ensure_guardian_name(connection)
    rows = connection.execute(
        """
        SELECT national_id, name, grade, classroom, status, COALESCE(guardian_name, '')
        FROM noor_students
        WHERE COALESCE(is_deleted, 0) = 0
        ORDER BY grade, classroom, name
        """
    ).fetchall()
    students = []
    for row in rows:
        ident = str(row[0] or "").strip()
        name = str(row[1] or "").strip()
        if not ident and not name:
            continue
        students.append(
            {
                "national_id": ident,
                "name": name,
                "grade": str(row[2] or "").strip(),
                "section": str(row[3] or "").strip(),
                "status": str(row[4] or "").strip(),
                "guardian_name": str(row[5] or "").strip(),
            }
        )
    return students


@router.get("/api/session/student-registry")
def list_student_registry(x_session_token: str = Header(default="")):
    """يعيد طلاب جدول نور. لا يقرأ ملف السجل المنفصل."""
    _require_user(x_session_token)
    connection = connect()
    try:
        students = active_student_rows(connection)
    finally:
        connection.close()
    return {
        "year": _year(),
        "count": len(students),
        "source": "noor_students",
        "students": students,
    }


@router.get("/api/session/noor-students")
def list_noor_students(x_session_token: str = Header(default="")):
    """طلاب نور للبحث في قوائم الدعم. الاسم والصف والفصل والهوية."""
    _require_user(x_session_token)
    connection = connect()
    try:
        rows = connection.execute(
            """
            SELECT national_id, name, grade, classroom
            FROM noor_students
            WHERE COALESCE(is_deleted, 0) = 0
            ORDER BY grade, classroom, name
            """
        ).fetchall()
    finally:
        connection.close()
    students = [
        {
            "national_id": str(row[0] or "").strip(),
            "name": str(row[1] or "").strip(),
            "grade": str(row[2] or "").strip(),
            "classroom": str(row[3] or "").strip(),
        }
        for row in rows
        if str(row[0] or "").strip()
    ]
    return {"count": len(students), "students": students}


class StudentLabelBody(BaseModel):
    """اسم يكتبه المدير على صف موجود، واسم ولي الأمر. بلا جوال وبلا صف جديد."""

    national_id: str
    name: str = ""
    guardian_name: str = ""


@router.post("/api/session/student-registry/name")
def save_student_label(body: StudentLabelBody, x_session_token: str = Header(default="")):
    """يحدّث الاسم واسم ولي الأمر على صف موجود. لا يُنشئ صفاً ولا يكتب الجوال."""
    from .access import require_principal

    try:
        require_principal(_token(x_session_token))
    except PermissionError as error:
        message = str(error)
        status = 401 if message == "لا جلسة" else 403
        raise HTTPException(status_code=status, detail=message) from error
    key = _token(body.national_id)
    name = _token(body.name)
    guardian = _token(body.guardian_name)
    if not key or not name:
        raise HTTPException(status_code=400, detail="اكتب الاسم على صف موجود")
    connection = connect()
    try:
        _ensure_guardian_name(connection)
        existing = connection.execute(
            """
            SELECT grade, classroom
            FROM noor_students
            WHERE national_id = ? AND COALESCE(is_deleted, 0) = 0
            """,
            (key,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="الصف غير موجود في السجل")
        connection.execute(
            """
            UPDATE noor_students
            SET name = ?, guardian_name = ?
            WHERE national_id = ? AND COALESCE(is_deleted, 0) = 0
            """,
            (name, guardian, key),
        )
        connection.commit()
    finally:
        connection.close()
    return {
        "ok": True,
        "name": name,
        "guardian_name": guardian,
        "grade": str(existing[0] or "").strip(),
        "section": str(existing[1] or "").strip(),
    }
