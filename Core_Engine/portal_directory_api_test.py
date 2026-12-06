import os
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(tempfile.mkdtemp(prefix="1059-dir-test-"))
os.environ["DATABASE_PATH"] = str(_ROOT / "test.db")
os.environ["PORTAL_ALLOW_LOCAL_SECRET"] = "1"
os.environ.pop("PORTAL_REQUIRE_SECRET", None)

from fastapi import HTTPException

from Core_Engine.access import hash_password, mint_session_token, prepare_access, verify_password
from Core_Engine.database import connect
from Core_Engine.portal_directory import apply_roster, ensure_directory, find_by_mobile
from Core_Engine.portal_directory_api import (
    ClaimBody,
    ModeBody,
    OwnPasswordBody,
    ResetBody,
    portal_account_claim,
    portal_account_mode,
    portal_account_password,
    portal_account_reset,
    portal_student_file,
)
from Core_Engine.portal_games_api import ensure_on_boot as ensure_games
from Core_Engine.portal_games_api import presence_online

_ROSTER = [
    {"email": "a@example.com", "nid_raw": "1000000001", "mobile": "966500000001"},
    {"email": "b@example.com", "nid_raw": "1000000002", "mobile": "966500000001"},
    {"email": "c@example.com", "nid_raw": "1000000003", "mobile": "966500000003"},
    {"email": "bad@example.com", "nid_raw": "12345", "mobile": "966500000009"},
]


def _schema() -> None:
    connection = connect()
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS noor_students (
            national_id TEXT,
            name TEXT,
            grade TEXT,
            classroom TEXT,
            status TEXT,
            guardian_phone TEXT,
            birth_date TEXT,
            is_deleted INTEGER DEFAULT 0
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS teacher_remedial (
            id INTEGER PRIMARY KEY,
            student_id TEXT,
            subject TEXT,
            skill TEXT,
            status TEXT,
            follow_up_date TEXT
        )
        """
    )
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS teacher_enrichment (
            id INTEGER PRIMARY KEY,
            student_id TEXT,
            subject TEXT,
            program TEXT,
            activity TEXT,
            status TEXT
        );
        CREATE TABLE IF NOT EXISTS students_support (
            id INTEGER PRIMARY KEY,
            national_id TEXT,
            category TEXT,
            academic_year TEXT,
            status TEXT,
            support_type TEXT
        );
        """
    )
    connection.execute(
        "INSERT INTO noor_students(national_id, name, birth_date) VALUES ('1000000001','Alpha','01/02/2014')"
    )
    connection.execute(
        "INSERT INTO noor_students(national_id, name, birth_date) VALUES ('1000000002','Beta','03/04/2014')"
    )
    connection.execute(
        "INSERT INTO noor_students(national_id, name, birth_date) VALUES ('1000000003','Gamma','05/06/2014')"
    )
    prepare_access(connection)
    connection.execute(
        """
        INSERT INTO users(national_id, name, role, specialty, password_hash, failed_attempts, is_active)
        VALUES ('2000000001', 'Admin Test', 'مدير النظام', '', ?, 0, 1)
        """,
        (hash_password("staff-pass-1"),),
    )
    connection.commit()
    connection.close()


class DirectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _schema()

    def setUp(self):
        connection = connect()
        ensure_directory(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS portal_ssot_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            )
            """
        )
        connection.execute(
            "INSERT OR REPLACE INTO portal_ssot_meta(key, value) VALUES ('synced_at', '2099-01-01T00:00:00+00:00')"
        )
        connection.execute("DELETE FROM portal_credentials")
        apply_roster(connection, _ROSTER)
        connection.commit()
        connection.close()

    def test_link_rules(self):
        connection = connect()
        result = apply_roster(connection, _ROSTER)
        connection.commit()
        self.assertEqual(result["directory_rows"], 3)
        self.assertEqual(result["quarantine_nid_not_10_ascii"], 1)
        self.assertIsNone(find_by_mobile(connection, "966500000001"))
        linked = find_by_mobile(connection, "966500000003")
        self.assertEqual(linked["student_nid"], "1000000003")
        missing = connection.execute(
            "SELECT COUNT(*) FROM portal_directory WHERE student_nid = '12345'"
        ).fetchone()[0]
        self.assertEqual(missing, 0)
        connection.close()

    def test_mobile_confirms_the_mailbox_row(self):
        with self.assertRaises(HTTPException) as wrong:
            portal_account_claim(
                ClaimBody(
                    email="a@example.com",
                    mobile="966500000099",
                    password="password-9",
                    confirm="password-9",
                )
            )
        self.assertEqual(wrong.exception.status_code, 401)
        connection = connect()
        connection.execute(
            "UPDATE portal_directory SET mobile = '', mobile_standard = 0 WHERE ministry_email = 'c@example.com'"
        )
        connection.commit()
        connection.close()
        with self.assertRaises(HTTPException) as plain:
            portal_account_claim(
                ClaimBody(
                    email="c@example.com",
                    mobile="966500000003",
                    password="password-9",
                    confirm="password-9",
                )
            )
        self.assertEqual(plain.exception.status_code, 401)
        portal_account_claim(
            ClaimBody(
                email="a@example.com",
                mobile="٩٦٦٥٠٠٠٠٠٠٠١",
                password="password-1",
                confirm="password-1",
            )
        )
        connection = connect()
        own = connection.execute(
            "SELECT COUNT(*) FROM portal_credentials WHERE student_nid = '1000000001'"
        ).fetchone()[0]
        other = connection.execute(
            "SELECT COUNT(*) FROM portal_credentials WHERE student_nid = '1000000002'"
        ).fetchone()[0]
        connection.close()
        self.assertEqual(own, 1)
        self.assertEqual(other, 0)

    def test_existing_credential_uses_login_mode(self):
        portal_account_claim(
            ClaimBody(
                email="a@example.com",
                mobile="966500000001",
                password="password-1",
                confirm="password-1",
            )
        )
        connection = connect()
        before = connection.execute(
            "SELECT password_hash FROM portal_credentials WHERE student_nid = '1000000001'"
        ).fetchone()[0]
        connection.close()
        claimed = portal_account_mode(ModeBody(email="a@example.com"))
        fresh = portal_account_mode(ModeBody(email="c@example.com"))
        self.assertEqual(claimed["mode"], "login")
        self.assertEqual(fresh["mode"], "claim")
        self.assertNotIn("email", claimed)
        self.assertNotIn("mobile", claimed)
        connection = connect()
        after = connection.execute(
            "SELECT password_hash FROM portal_credentials WHERE student_nid = '1000000001'"
        ).fetchone()[0]
        connection.close()
        self.assertEqual(before, after)

    def test_claim_once_and_student_change_ignores_other_id(self):
        first = portal_account_claim(
            ClaimBody(
                email="a@example.com",
                mobile="966500000001",
                password="password-1",
                confirm="password-1",
            )
        )
        connection = connect()
        before = connection.execute(
            "SELECT password_hash FROM portal_credentials WHERE student_nid = '1000000001'"
        ).fetchone()[0]
        connection.close()
        with self.assertRaises(HTTPException) as raised:
            portal_account_claim(
                ClaimBody(
                    email="a@example.com",
                    mobile="966500000001",
                    password="password-2",
                    confirm="password-2",
                )
            )
        self.assertEqual(raised.exception.status_code, 401)
        connection = connect()
        after = connection.execute(
            "SELECT password_hash FROM portal_credentials WHERE student_nid = '1000000001'"
        ).fetchone()[0]
        connection.close()
        self.assertEqual(before, after)
        portal_account_password(
            OwnPasswordBody(
                current_password="password-1",
                password="password-3",
                confirm="password-3",
                student_nid="1000000002",
            ),
            x_portal_token=first["token"],
        )
        connection = connect()
        changed = connection.execute(
            "SELECT password_hash FROM portal_credentials WHERE student_nid = '1000000001'"
        ).fetchone()[0]
        other = connection.execute(
            "SELECT COUNT(*) FROM portal_credentials WHERE student_nid = '1000000002'"
        ).fetchone()[0]
        connection.close()
        self.assertTrue(verify_password("password-3", changed))
        self.assertEqual(other, 0)

    def test_portal_cannot_reset_staff_can(self):
        claimed = portal_account_claim(
            ClaimBody(
                email="b@example.com",
                mobile="966500000001",
                password="password-4",
                confirm="password-4",
            )
        )
        with self.assertRaises(HTTPException) as raised:
            portal_account_reset(
                ResetBody(student_nid="1000000002"),
                x_portal_token=claimed["token"],
            )
        self.assertEqual(raised.exception.status_code, 403)
        staff = mint_session_token("2000000001", limited=0)
        result = portal_account_reset(
            ResetBody(student_nid="1000000002"),
            x_session_token=staff,
            x_portal_token="",
        )
        self.assertTrue(result["ok"])
        connection = connect()
        gone = connection.execute(
            "SELECT COUNT(*) FROM portal_credentials WHERE student_nid = '1000000002'"
        ).fetchone()[0]
        connection.close()
        self.assertEqual(gone, 0)

    def test_file_algebra_and_presence(self):
        claimed = portal_account_claim(
            ClaimBody(
                email="c@example.com",
                mobile="966500000003",
                password="password-5",
                confirm="password-5",
            )
        )
        connection = connect()
        connection.execute(
            "INSERT INTO teacher_remedial(student_id, subject, skill, status) VALUES ('1000000003','رياضيات','قراءة','مفتوح')"
        )
        connection.commit()
        connection.close()
        payload = portal_student_file(x_portal_token=claimed["token"])
        self.assertNotIn("algebra", payload)
        connection = connect()
        connection.execute(
            "INSERT INTO teacher_remedial(student_id, subject, skill, status) VALUES ('1000000003','رياضيات','الجبر','مفتوح')"
        )
        connection.commit()
        connection.close()
        payload = portal_student_file(x_portal_token=claimed["token"])
        self.assertEqual(payload["algebra"]["skill"], "الجبر")
        with self.assertRaises(HTTPException) as raised:
            portal_student_file(student_nid="1000000001", x_portal_token=claimed["token"])
        self.assertEqual(raised.exception.status_code, 403)
        connection = connect()
        ensure_games(connection)
        connection.execute("DELETE FROM portal_presence")
        connection.execute(
            "INSERT INTO portal_presence(student_nid, display_name, grade, section, last_seen) VALUES ('1000000003','Alpha','1','أ','2099-01-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO portal_presence(student_nid, display_name, grade, section, last_seen) VALUES ('1000000001','Beta','2','ب','2099-01-01T00:00:00+00:00')"
        )
        connection.commit()
        connection.close()
        online = presence_online(claimed["token"])
        self.assertEqual(len(online["online"]), 1)
        self.assertNotIn("national_id", online["online"][0])
        self.assertNotIn("Beta", str(online))
        self.assertEqual(online["online"][0]["name"], "Alpha")


if __name__ == "__main__":
    unittest.main()
