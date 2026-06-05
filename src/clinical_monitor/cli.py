from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import date
from datetime import datetime
import json
import logging
from pathlib import Path
import sys
import traceback

from clinical_monitor.config import load_settings
from clinical_monitor.exporters import export_daily_report, summarize_daily_report
from clinical_monitor.pipelines import run_all_sources, run_single_source
from clinical_monitor.storage import Database


def _build_source_result_payload(result) -> dict:
    payload = {
        "status": result.status,
        "new_count": result.new_count,
        "fetch_seconds": result.fetch_seconds,
        "write_seconds": result.write_seconds,
        "total_seconds": result.total_seconds,
    }
    if result.failed_count:
        payload["failed_count"] = result.failed_count
    if result.error is not None:
        payload["error"] = result.error
    if result.fetch_metrics:
        payload["fetch_metrics"] = result.fetch_metrics
    return payload


def _emit_json(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def _failure_dir_from_settings(settings) -> Path:
    return settings.translation_cache_path.parent / "failures"


def _fallback_failure_dir() -> Path:
    return Path.cwd() / "_local" / "failures"


def _write_failure_artifacts(
    settings,
    *,
    command: str | None,
    result_payload: dict,
    stderr_text: str,
    exit_code: int,
    failed_sources: dict[str, dict] | None = None,
) -> Path:
    base_dir = _failure_dir_from_settings(settings) if settings is not None else _fallback_failure_dir()
    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    command_label = (command or "command").replace("_", "-")
    target_dir = base_dir / f"{timestamp}_{command_label}"
    target_dir.mkdir(parents=True, exist_ok=False)

    (target_dir / "result.json").write_text(
        json.dumps(result_payload, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    (target_dir / "stderr.txt").write_text(stderr_text, encoding="utf-8")
    (target_dir / "exit.txt").write_text(f"{exit_code}\n", encoding="utf-8")

    for source_name, payload in (failed_sources or {}).items():
        context_payload = payload.get("failure_context")
        if context_payload:
            context_path = target_dir / f"{source_name}.context.json"
            context_path.write_text(
                json.dumps(context_payload, ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )

    return target_dir


def _build_failed_sources_payload(results: dict[str, object]) -> dict[str, dict]:
    failed_sources: dict[str, dict] = {}
    for source_name, result in results.items():
        if result.status == "completed":
            continue
        payload = _build_source_result_payload(result)
        if getattr(result, "failure_context", None):
            payload["failure_context"] = result.failure_context
        failed_sources[source_name] = payload
    return failed_sources


def _build_failure_stderr_text(command: str, failed_sources: dict[str, dict]) -> str:
    lines = [f"{command} completed with failures."]
    for source_name, payload in failed_sources.items():
        lines.append(f"[{source_name}] {payload.get('error') or 'unknown error'}")
    return "\n".join(lines) + "\n"


def _configure_logging() -> None:
    logging.basicConfig(
        level=logging.WARNING,
        format="%(message)s",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Clinical Trial Daily Monitor")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init-db", help="Initialize the SQLite database")
    run_all_parser = subparsers.add_parser("run-all", help="Run all configured sources")
    run_all_parser.add_argument(
        "--date",
        dest="capture_date",
        required=True,
        help="Published date to capture in YYYY-MM-DD format.",
    )
    run_all_parser.add_argument(
        "--skip-export",
        action="store_true",
        help="Fetch all configured sources without exporting the daily report.",
    )
    export_daily_parser = subparsers.add_parser(
        "export-daily",
        help="Export records for a single published date as XLSX",
    )
    export_daily_parser.add_argument(
        "--date",
        dest="report_date",
        help="Published date to export in YYYY-MM-DD format. Defaults to today.",
    )
    summarize_daily_parser = subparsers.add_parser(
        "summarize-daily",
        help="Summarize captured and exported record counts for a single published date",
    )
    summarize_daily_parser.add_argument(
        "--date",
        dest="report_date",
        help="Published date to summarize in YYYY-MM-DD format. Defaults to today.",
    )

    run_source_parser = subparsers.add_parser("run-source", help="Run a single source")
    run_source_parser.add_argument("source", help="Source name to run")
    run_source_parser.add_argument(
        "--date",
        dest="capture_date",
        help="Published date to capture in YYYY-MM-DD format. Defaults to the latest 1-day window.",
    )
    return parser


def main() -> None:
    _configure_logging()
    args = build_parser().parse_args()
    settings = None
    try:
        settings = load_settings()
        if getattr(args, "capture_date", None):
            target_date = date.fromisoformat(args.capture_date)
            settings = replace(
                settings,
                capture_start_date=target_date,
                capture_end_date=target_date,
            )

        if args.command == "init-db":
            database = Database(settings.db_path)
            database.initialize()
            _emit_json({
                "status": "completed",
                "command": args.command,
                "db_path": str(settings.db_path),
            })
            return

        if args.command == "run-all":
            run_result = run_all_sources(settings, export_after_run=not args.skip_export)
            failed_sources = _build_failed_sources_payload(run_result.results)
            payload = {
                "status": "completed_with_failures" if failed_sources else "completed",
                "command": args.command,
                "report_date": run_result.report_date.isoformat(),
                "export_performed": run_result.export_performed,
                "translation_seconds": run_result.translation_seconds,
                "export_seconds": run_result.export_seconds,
                "total_seconds": run_result.total_seconds,
                "results": {
                    source_name: _build_source_result_payload(result)
                    for source_name, result in run_result.results.items()
                },
            }
            if run_result.xlsx_path is not None:
                payload["xlsx_path"] = str(run_result.xlsx_path)
            if failed_sources:
                payload["failed_sources"] = failed_sources
                _write_failure_artifacts(
                    settings,
                    command=args.command,
                    result_payload=payload,
                    stderr_text=_build_failure_stderr_text(args.command, failed_sources),
                    exit_code=0,
                    failed_sources=failed_sources,
                )
            _emit_json(payload)
            return

        if args.command == "export-daily":
            report_date = date.fromisoformat(args.report_date) if args.report_date else None
            report = export_daily_report(settings, report_date)
            payload = {
                "status": "completed",
                "command": args.command,
                "report_date": report.report_date.isoformat(),
                "record_count": report.record_count,
                "translation_seconds": report.translation_seconds,
                "xlsx_path": str(report.xlsx_path),
            }
            if report.csv_path is not None:
                payload["csv_path"] = str(report.csv_path)
            _emit_json(payload)
            return

        if args.command == "summarize-daily":
            report_date = date.fromisoformat(args.report_date) if args.report_date else None
            summary = summarize_daily_report(settings, report_date)
            _emit_json(
                {
                    "status": "completed",
                    "command": args.command,
                    "report_date": summary.report_date.isoformat(),
                    "total_captured_count": summary.total_captured_count,
                    "total_exported_count": summary.total_exported_count,
                    "sources": [
                        {
                            "source": item.source,
                            "captured_count": item.captured_count,
                            "exported_count": item.exported_count,
                        }
                        for item in summary.sources
                    ],
                }
            )
            return

        if args.command == "run-source":
            result = run_single_source(settings, args.source)
            _emit_json(
                {
                    "status": "completed",
                    "command": args.command,
                    "source": args.source,
                    "new_count": result,
                }
            )
            return

        raise SystemExit(f"Unsupported command: {args.command}")
    except Exception as exc:
        failure_payload = {
            "status": "failed",
            "command": getattr(args, "command", None),
            "error": str(exc),
        }
        stderr_text = (
            json.dumps(
                failure_payload,
                ensure_ascii=True,
            )
            + "\n"
            + traceback.format_exc()
        )
        _write_failure_artifacts(
            settings,
            command=getattr(args, "command", None),
            result_payload=failure_payload,
            stderr_text=stderr_text,
            exit_code=1,
        )
        sys.stderr.write(stderr_text)
        sys.stderr.flush()
        raise


if __name__ == "__main__":
    main()
