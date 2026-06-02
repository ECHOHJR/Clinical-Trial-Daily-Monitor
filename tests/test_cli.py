import pytest

from clinical_monitor.cli import build_parser


def test_build_parser_has_expected_commands() -> None:
    parser = build_parser()
    args = parser.parse_args(["init-db"])
    assert args.command == "init-db"

    args = parser.parse_args(["run-all", "--date", "2026-05-08"])
    assert args.command == "run-all"
    assert args.capture_date == "2026-05-08"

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
