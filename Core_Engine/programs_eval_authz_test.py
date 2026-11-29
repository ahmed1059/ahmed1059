# تحصين مسارات البرامج والتقويم: رفض الكتابة/الحذف بلا جلسة
# تشغيل: python3 -m Core_Engine.programs_eval_authz_test
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _fn(src: str, name: str, size: int = 450) -> str:
    marker = f"def {name}"
    idx = src.index(marker)
    return src[idx : idx + size]


def main() -> int:
    errors: list[str] = []
    app_src = (ROOT / "Core_Engine" / "app.py").read_text(encoding="utf-8")

    for name in (
        "school_programs",
        "save_program_phrase",
        "save_school_program",
        "evaluation_registry",
        "save_evaluation_cycle",
        "save_evaluation_indicator",
        "delete_evaluation_indicator",
    ):
        chunk = _fn(app_src, name)
        if "_auth_user" not in chunk and "_require_principal" not in chunk:
            errors.append(f"{name} must require session auth")

    audit = _fn(app_src, "binding_audit_api")
    if "_require_principal" not in audit:
        errors.append("binding_audit_api must require principal")

    # سلوك: رفض بلا توكن
    from Core_Engine.app import (
        ProgramPhraseBody,
        SchoolProgramBody,
        EvaluationIndicatorBody,
        EvaluationCycleBody,
        delete_evaluation_indicator,
        save_evaluation_cycle,
        save_evaluation_indicator,
        save_program_phrase,
        save_school_program,
        school_programs,
        evaluation_registry,
    )

    cases = [
        ("GET programs", lambda: school_programs(x_session_token="")),
        (
            "POST phrases",
            lambda: save_program_phrase(
                ProgramPhraseBody(template_key="x", field="title", phrase="تجربة"),
                x_session_token="",
            ),
        ),
        (
            "POST programs",
            lambda: save_school_program(
                SchoolProgramBody(program_name="برنامج اختبار"),
                x_session_token="",
            ),
        ),
        ("GET evaluation", lambda: evaluation_registry(x_session_token="")),
        (
            "POST evaluation cycle",
            lambda: save_evaluation_cycle(
                EvaluationCycleBody(title="دورة"),
                x_session_token="",
            ),
        ),
        (
            "POST evaluation indicator",
            lambda: save_evaluation_indicator(
                EvaluationIndicatorBody(
                    cycle_id=1,
                    code="1-1-1",
                    domain="مجال",
                    standard_name="معيار",
                    statement="نص",
                    level="تقدم",
                ),
                x_session_token="",
            ),
        ),
        ("DELETE indicator", lambda: delete_evaluation_indicator(1, x_session_token="")),
    ]

    for label, call in cases:
        try:
            call()
            errors.append(f"{label} must reject empty session")
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "status_code", None) not in (401, 403):
                errors.append(f"{label} unexpected: {exc}")

    if errors:
        print("FAIL")
        for item in errors:
            print(" -", item)
        return 1
    print("OK programs_eval_authz_test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
