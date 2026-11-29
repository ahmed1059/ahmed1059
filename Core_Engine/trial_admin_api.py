# إدارة تجربة الدخول — قائمة طلاب من السجل الحقيقي + تصفير تجربة (قيادة فقط).
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .access import (
    normalize_national_id,
    require_principal,
    seed_trial_accounts,
    trial_password_for_runtime,
)
from .database import connect

router = APIRouter(tags=["trial-admin"])

_ROOT = Path(__file__).resolve().parent.parent
_SIGNATURES = _ROOT / "School_Data" / "signatures"


def _token(header: str) -> str:
    return str(header or "").strip()


def _iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _ensure_audit(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS portal_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_nid TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL DEFAULT '',
            detail_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT ''
        )
        """
    )


def _audit(connection: sqlite3.Connection, actor: str, action: str, detail: dict) -> None:
    _ensure_audit(connection)
    connection.execute(
        """
        INSERT INTO portal_audit_log (actor_nid, action, detail_json, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (actor, action, json.dumps(detail, ensure_ascii=False), _iso()),
    )


def _to_eastern_digits(value: str) -> str:
    eastern = "٠١٢٣٤٥٦٧٨٩"
    return "".join(eastern[int(ch)] if ch.isdigit() else ch for ch in str(value or ""))


class TrialResetBody(BaseModel):
    """تأكيد صريح لتصفير حالة التجربة."""

    confirm: str = Field(default="", min_length=1)


@router.get("/api/admin/trial/roster")
def trial_roster(x_session_token: str = Header(default="")):
    """ورقة تجربة للقيادة: منسوبون + طلاب من السجل الحقيقي فقط (جلسة مدير)."""
    try:
        user = require_principal(_token(x_session_token))
    except PermissionError as error:
        message = str(error)
        raise HTTPException(status_code=401 if message == "لا جلسة" else 403, detail=message) from error

    connection = connect()
    try:
        staff_rows = connection.execute(
            """
            SELECT national_id, name, role, specialty
            FROM noor_staff
            WHERE national_id IS NOT NULL AND trim(national_id) != ''
              AND COALESCE(is_deleted, 0) = 0
            ORDER BY role, name
            """
        ).fetchall()
    except sqlite3.OperationalError:
        staff_rows = connection.execute(
            """
            SELECT national_id, name, role, specialty
            FROM noor_staff
            WHERE national_id IS NOT NULL AND trim(national_id) != ''
            ORDER BY role, name
            """
        ).fetchall()
    try:
        student_cols = {row[1] for row in connection.execute("PRAGMA table_info(noor_students)")}
        section_col = "classroom" if "classroom" in student_cols else ("section" if "section" in student_cols else "")
        select_section = section_col if section_col else "''"
        where_del = "AND COALESCE(is_deleted, 0) = 0" if "is_deleted" in student_cols else ""
        order_bit = f"grade, {section_col}, name" if section_col else "grade, name"
        try:
            student_rows = connection.execute(
                f"""
                SELECT national_id, name, grade, {select_section}, guardian_phone
                FROM noor_students
                WHERE national_id IS NOT NULL AND trim(national_id) != ''
                  {where_del}
                ORDER BY {order_bit}
                LIMIT 60
                """
            ).fetchall()
        except sqlite3.OperationalError:
            student_rows = []

        bootstrap = trial_password_for_runtime()
        bootstrap_display = _to_eastern_digits(bootstrap) if bootstrap else ""
        staff = [
            {
                "national_id": normalize_national_id(row[0]),
                "national_id_display": _to_eastern_digits(normalize_national_id(row[0])),
                "name": row[1] or "",
                "role": row[2] or "",
                "specialty": row[3] or "",
                "login_hint": "منسوب",
                "initial_password_display": bootstrap_display,
            }
            for row in staff_rows
            if normalize_national_id(row[0])
        ]
        students = []
        for row in student_rows:
            nid = normalize_national_id(row[0])
            if not nid:
                continue
            phone = str(row[4] or "").strip()
            students.append(
                {
                    "national_id": nid,
                    "national_id_display": _to_eastern_digits(nid),
                    "name": row[1] or "",
                    "grade": row[2] or "",
                    "section": row[3] or "",
                    "guardian_phone": phone,
                    "guardian_phone_display": _to_eastern_digits(phone) if phone else "",
                    "login_hint": "طالب: هوية + جوال ولي · ولي: جوال + هوية الابن",
                }
            )
        _audit(
            connection,
            str(user.get("id") or ""),
            "trial_roster_view",
            {"staff": len(staff), "students": len(students)},
        )
        connection.commit()
        return {
            "ok": True,
            "bootstrap_password_display": bootstrap_display,
            "trial_password_configured": bool(bootstrap),
            "staff_count": len(staff),
            "student_count": len(students),
            "staff": staff,
            "students": students,
            "notes": [
                "كلمة المنسوبين الابتدائية من سر TRIAL_PASSWORD فقط، مع إلزام التغيير إلى ٨ أحرف فوراً.",
                "دخول الطالب وولي الأمر يبقى هوية + جوال بلا رمز إضافي.",
                "القائمة من سجل المنظومة فقط — بلا اختلاق.",
            ],
        }
    finally:
        connection.close()


@router.post("/api/admin/trial/reset")
def trial_reset(body: TrialResetBody, x_session_token: str = Header(default="")):
    """تصفير حالة التجربة: إعادة كلمات المنسوبين من TRIAL_PASSWORD، مسح الجلسات وتواقيع التجربة."""
    try:
        user = require_principal(_token(x_session_token))
    except PermissionError as error:
        message = str(error)
        raise HTTPException(status_code=401 if message == "لا جلسة" else 403, detail=message) from error

    confirm = str(body.confirm or "").strip()
    # قبول التأكيد بالهندية أو اللاتينية
    if confirm not in {"تصفير", "RESET", "reset"}:
        raise HTTPException(
            status_code=400,
            detail="للتأكيد اكتب: تصفير",
        )

    secret = trial_password_for_runtime()
    if not secret:
        raise HTTPException(
            status_code=400,
            detail="عيّن TRIAL_PASSWORD قوية (٨+ أحرف) في أسرار النشر قبل التصفير",
        )

    owner_nid = normalize_national_id(os.environ.get("PORTAL_OWNER_NID") or "")
    actor = normalize_national_id(str(user.get("id") or ""))
    connection = connect()
    try:
        try:
            from .session_signature_api import ensure_signature_column

            ensure_signature_column(connection)
        except Exception:
            pass
        seeded = seed_trial_accounts(
            connection,
            password=secret,
            overwrite=True,
        )
        connection.execute("DELETE FROM auth_sessions")
        for table in (
            "portal_sessions",
            "portal_login_throttle",
            "portal_qr_passes",
            "login_staff_picks",
        ):
            try:
                connection.execute(f"DELETE FROM {table}")
            except sqlite3.OperationalError:
                pass

        cleared_sigs = 0
        staff_ids = [
            normalize_national_id(row[0])
            for row in connection.execute(
                "SELECT national_id FROM noor_staff WHERE national_id IS NOT NULL"
            ).fetchall()
        ]
        for nid in staff_ids:
            if not nid or (owner_nid and nid == owner_nid):
                continue
            row = connection.execute(
                "SELECT signature_path FROM users WHERE national_id = ?",
                (nid,),
            ).fetchone()
            path_name = str(row[0] or "").strip() if row else ""
            connection.execute(
                "UPDATE users SET signature_path = '' WHERE national_id = ?",
                (nid,),
            )
            if path_name:
                candidate = _SIGNATURES / Path(path_name).name
                try:
                    if candidate.is_file() and candidate.name.startswith("sig_"):
                        candidate.unlink()
                        cleared_sigs += 1
                except OSError:
                    pass

        detail = {
            "seed": seeded,
            "signatures_cleared": cleared_sigs,
            "sessions_cleared": True,
        }
        _audit(connection, actor, "trial_reset", detail)
        connection.commit()
        return {"ok": True, "reset": detail}
    finally:
        connection.close()
