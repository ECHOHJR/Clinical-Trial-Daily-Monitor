from datetime import date
import json
from pathlib import Path

import pytest

from clinical_monitor.cli import _build_source_result_payload, build_parser, main
from clinical_monitor.config import Settings
from clinical_monitor.pipelines.run_all import RunAllResult, SourceRunResult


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


def test_main_run_all_writes_failure_artifacts_for_partial_failures(monkeypatch, tmp_path, capsys) -> None:
    settings = Settings(
        db_path=tmp_path / "data" / "db" / "clinical_monitor.db",
        export_dir=tmp_path / "data" / "exports",
        translation_cache_path=tmp_path / "_local" / "title_translation_cache.json",
    )

    def fake_run_all_sources(settings_arg, *, export_after_run):
        assert settings_arg.db_path == settings.db_path
        assert settings_arg.export_dir == settings.export_dir
        assert settings_arg.translation_cache_path == settings.translation_cache_path
        assert settings_arg.capture_start_date == date(2026, 5, 8)
        assert settings_arg.capture_end_date == date(2026, 5, 8)
        assert export_after_run is True
        return RunAllResult(
            results={
                "nmpa_approval": SourceRunResult(
                    source="nmpa_approval",
                    status="failed",
                    failed_count=1,
                    error="blocked",
                    failure_context={"stage": "page_load", "url": "https://example.test"},
                    fetch_seconds=1.2,
                    total_seconds=1.2,
                    fetch_metrics={"detail_pages": 1},
                )
            },
            report_date=date(2026, 5, 8),
            export_performed=True,
            xlsx_path=tmp_path / "data" / "exports" / "daily_records_2026-05-08(1).xlsx",
            total_seconds=1.2,
        )

    monkeypatch.setattr("clinical_monitor.cli.load_settings", lambda: settings)
    monkeypatch.setattr("clinical_monitor.cli.run_all_sources", fake_run_all_sources)
    monkeypatch.setattr("sys.argv", ["clinical-monitor", "run-all", "--date", "2026-05-08"])

    main()

    failures_dir = settings.translation_cache_path.parent / "failures"
    run_dirs = list(failures_dir.iterdir())
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    assert json.loads((run_dir / "result.json").read_text(encoding="utf-8"))["status"] == "completed_with_failures"
    assert "nmpa_approval" in (run_dir / "stderr.txt").read_text(encoding="utf-8")
    assert (run_dir / "exit.txt").read_text(encoding="utf-8") == "0\n"
    context_payload = json.loads((run_dir / "nmpa_approval.context.json").read_text(encoding="utf-8"))
    assert context_payload["stage"] == "page_load"

    captured = capsys.readouterr()
    assert '"status": "completed_with_failures"' in captured.out
    assert 'daily_records_2026-05-08(1).xlsx' in captured.out


def test_main_writes_failure_artifacts_for_command_exception(monkeypatch, tmp_path, capsys) -> None:
    settings = Settings(
        db_path=tmp_path / "data" / "db" / "clinical_monitor.db",
        export_dir=tmp_path / "data" / "exports",
        translation_cache_path=tmp_path / "_local" / "title_translation_cache.json",
    )

    monkeypatch.setattr("clinical_monitor.cli.load_settings", lambda: settings)
    monkeypatch.setattr("clinical_monitor.cli.run_single_source", lambda settings_arg, source_name: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr("sys.argv", ["clinical-monitor", "run-source", "cde"])

    with pytest.raises(RuntimeError, match="boom"):
        main()

    failures_dir = settings.translation_cache_path.parent / "failures"
    run_dirs = list(failures_dir.iterdir())
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    assert json.loads((run_dir / "result.json").read_text(encoding="utf-8"))["status"] == "failed"
    stderr_text = (run_dir / "stderr.txt").read_text(encoding="utf-8")
    assert "RuntimeError: boom" in stderr_text
    assert (run_dir / "exit.txt").read_text(encoding="utf-8") == "1\n"

    captured = capsys.readouterr()
    assert '"status": "failed"' in captured.err
