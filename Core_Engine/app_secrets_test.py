# اختبار محمّل أسرار التطبيق — تشغيل: python3 -m Core_Engine.app_secrets_test
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def main() -> int:
    errors: list[str] = []
    from Core_Engine.app_secrets import read_secret, secret_key_present

    os.environ.pop("UNIT_TEST_SECRET_A", None)
    os.environ.pop("UNIT_TEST_SECRET_B", None)
    if read_secret("UNIT_TEST_SECRET_A", "UNIT_TEST_SECRET_B"):
        errors.append("missing secrets must be empty")
    os.environ["UNIT_TEST_SECRET_B"] = " second "
    if read_secret("UNIT_TEST_SECRET_A", "UNIT_TEST_SECRET_B") != "second":
        errors.append("read_secret must prefer first non-empty and strip")
    if not secret_key_present("UNIT_TEST_SECRET_B"):
        errors.append("secret_key_present must be true for set env")

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "UNIT_TEST_SECRET_A"
        path.write_text("from-file\n", encoding="utf-8")
        os.environ["UNIT_TEST_SECRET_A_FILE"] = str(path)
        os.environ.pop("UNIT_TEST_SECRET_A", None)
        if read_secret("UNIT_TEST_SECRET_A") != "from-file":
            errors.append("read_secret must load *_FILE mount")
        os.environ.pop("UNIT_TEST_SECRET_A_FILE", None)

    os.environ.pop("UNIT_TEST_SECRET_B", None)
    if errors:
        print("FAIL app_secrets_test")
        for item in errors:
            print(" -", item)
        return 1
    print("OK app_secrets_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
