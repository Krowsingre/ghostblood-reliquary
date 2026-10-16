from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _test_name(test: object) -> str:
    try:
        return str(test)
    except Exception:
        return repr(test)


def _issue_rows(rows: list[tuple[object, str]]) -> list[dict[str, str]]:
    return [{"test": _test_name(test), "detail": str(detail)} for test, detail in rows]


def run_strict(test_names: list[str], *, verbosity: int = 2) -> tuple[bool, dict[str, object]]:
    try:
        suite = unittest.defaultTestLoader.loadTestsFromNames(test_names)
    except unittest.SkipTest as exc:
        report: dict[str, object] = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "python": sys.version,
            "platform": platform.platform(),
            "tests": list(test_names),
            "tests_run": 0,
            "failures": [],
            "errors": [],
            "skipped": [{"test": "module import", "detail": str(exc)}],
            "expected_failures": [],
            "unexpected_successes": [],
            "strict_success": False,
        }
        return False, report
    runner = unittest.TextTestRunner(verbosity=verbosity)
    result = runner.run(suite)

    failures = _issue_rows(list(result.failures))
    errors = _issue_rows(list(result.errors))
    skipped = _issue_rows(list(result.skipped))
    expected_failures = _issue_rows(list(result.expectedFailures))
    unexpected_successes = [_test_name(test) for test in result.unexpectedSuccesses]
    success = bool(
        result.testsRun
        and result.wasSuccessful()
        and not skipped
        and not expected_failures
        and not unexpected_successes
    )
    report: dict[str, object] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "platform": platform.platform(),
        "tests": list(test_names),
        "tests_run": result.testsRun,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "expected_failures": expected_failures,
        "unexpected_successes": unexpected_successes,
        "strict_success": success,
    }
    return success, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run unittest targets and fail if any test fails, errors, or skips."
    )
    parser.add_argument("tests", nargs="+", help="unittest module/class/test names")
    parser.add_argument("--report", type=Path, help="optional JSON report path")
    parser.add_argument("--quiet", action="store_true", help="use unittest verbosity 1")
    args = parser.parse_args(argv)

    success, report = run_strict(args.tests, verbosity=1 if args.quiet else 2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if report["skipped"]:
        print("Strict validation failed because one or more required tests were skipped.", file=sys.stderr)
    if not report["tests_run"]:
        print("Strict validation failed because no tests ran.", file=sys.stderr)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
