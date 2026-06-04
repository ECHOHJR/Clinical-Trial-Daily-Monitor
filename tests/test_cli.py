import pytest

from clinical_monitor.cli import _build_source_result_payload, build_parser
from clinical_monitor.pipelines.run_all import SourceRunResult


def test_build_parser_has_expected_commands() -> None:
    parser = build_parser()
    args = parser.parse_args(["init-db"])
    assert args.command == "init-db"

    args = parser.parse_args(["run-all", "--date", "2026-05-08"])
    assert args.command == "run-all"
    assert args.capture_date == "2026-05-08"

    args = parser.parse_args(["run-all", "--date", "2026-05-08", "--skip-export"])
    assert args.command == "run-all"
    assert args.capture_date == "2026-05-08"
    assert args.skip_export is True

    args = parser.parse_args(["export-daily", "--date", "2026-05-11"])
    assert args.command == "export-daily"
    assert args.report_date == "2026-05-11"

    args = parser.parse_args(["run-source", "cde", "--date", "2026-05-08"])
    assert args.command == "run-source"
    assert args.source == "cde"
    assert args.capture_date == "2026-05-08"


def test_run_all_requires_date_argument() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["run-all"])


def test_build_source_result_payload_omits_empty_fields() -> None:
    payload = _build_source_result_payload(
        SourceRunResult(
            source="eu_ctis",
            status="completed",
            new_count=8,
            fetch_seconds=5.1,
            write_seconds=0.1,
            total_seconds=5.2,
            fetch_metrics={},
        )
    )

    assert payload == {
        "status": "completed",
        "new_count": 8,
        "fetch_seconds": 5.1,
        "write_seconds": 0.1,
        "total_seconds": 5.2,
    }


def test_build_source_result_payload_keeps_failure_fields() -> None:
    payload = _build_source_result_payload(
        SourceRunResult(
            source="fda",
            status="failed",
            failed_count=1,
            error="timeout",
            fetch_seconds=30.0,
            write_seconds=0.0,
            total_seconds=30.0,
            fetch_metrics={"attempts": 3},
        )
    )

    assert payload == {
        "status": "failed",
        "new_count": 0,
        "failed_count": 1,
        "error": "timeout",
        "fetch_seconds": 30.0,
        "write_seconds": 0.0,
        "total_seconds": 30.0,
        "fetch_metrics": {"attempts": 3},
    }
