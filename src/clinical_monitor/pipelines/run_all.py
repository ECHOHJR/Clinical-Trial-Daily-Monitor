from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date
from datetime import datetime

from clinical_monitor.config import Settings
from clinical_monitor.exporters import export_daily_report
from clinical_monitor.models import RunLog
from clinical_monitor.sources.nmpa_approval import NMPAApprovalSource
from clinical_monitor.sources.base import build_source_registry
from clinical_monitor.storage import Database


@dataclass(frozen=True)
class SourceRunResult:
    source: str
    status: str
    new_count: int = 0
    failed_count: int = 0
    error: str | None = None


def run_all_sources(
    settings: Settings,
    *,
    max_workers: int | None = None,
) -> dict[str, SourceRunResult]:
    """Fetch all sources concurrently using a thread pool.

    Each source runs in its own thread so HTTP/browser waits don't block
    other sources.  The database write is still serialized inside each
    thread (SQLite is thread-safe in WAL mode).
    """
    database = Database(settings.db_path)
    database.initialize()

    registry = build_source_registry(settings)
    results: dict[str, SourceRunResult] = {}
    nmpa_source_names = [
        source_name
        for source_name, source in registry.items()
        if isinstance(source, NMPAApprovalSource)
    ]
    concurrent_registry = {
        source_name: source
        for source_name, source in registry.items()
        if source_name not in nmpa_source_names
    }

    # Default to number of sources, but cap at a sensible limit so we don't
    # overwhelm local resources (e.g. each browser-based source eats memory).
    if max_workers is None:
        max_workers = min(len(concurrent_registry), 8) if concurrent_registry else 1

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_source = {
            executor.submit(
                _run_source,
                database,
                source_name,
                source,
                raise_on_error=False,
            ): source_name
            for source_name, source in concurrent_registry.items()
        }

        for future in as_completed(future_to_source):
            source_name = future_to_source[future]
            try:
                results[source_name] = future.result()
            except Exception as exc:
                results[source_name] = SourceRunResult(
                    source=source_name,
                    status="failed",
                    failed_count=1,
                    error=str(exc),
                )

    if nmpa_source_names:
        primary_source = registry[nmpa_source_names[0]]
        with primary_source._open_driver() as shared_driver:
            for source_name in nmpa_source_names:
                results[source_name] = _run_source(
                    database,
                    source_name,
                    registry[source_name],
                    raise_on_error=False,
                    shared_driver=shared_driver,
                )

    report_date = settings.capture_end_date or settings.capture_start_date or date.today()
    export_daily_report(settings, report_date)
    return results


def run_single_source(settings: Settings, source_name: str) -> int:
    database = Database(settings.db_path)
    database.initialize()
    registry = build_source_registry(settings)
    if source_name not in registry:
        raise KeyError(f"Unknown source: {source_name}")
    result = _run_source(database, source_name, registry[source_name], raise_on_error=True)
    return result.new_count


def _run_source(
    database: Database,
    source_name: str,
    source,
    *,
    raise_on_error: bool,
    shared_driver=None,
) -> SourceRunResult:
    run_log = RunLog(job_name="run-source", source=source_name)
    try:
        if shared_driver is None:
            records, payloads = source.fetch()
        else:
            records, payloads = source.fetch_with_driver(shared_driver)
        if source.settings.capture_start_date and source.settings.capture_end_date:
            inserted = database.replace_source_window_records(
                source_name,
                source.settings.capture_start_date,
                source.settings.capture_end_date,
                records,
                payloads,
            )
        else:
            inserted = database.upsert_records(records)
            database.save_raw_payloads(payloads)
        run_log.status = "completed"
        run_log.new_count = inserted
        return SourceRunResult(
            source=source_name,
            status="completed",
            new_count=inserted,
        )
    except Exception as exc:
        run_log.status = "failed"
        run_log.failed_count = 1
        run_log.message = str(exc)
        if raise_on_error:
            raise
        return SourceRunResult(
            source=source_name,
            status="failed",
            failed_count=1,
            error=str(exc),
        )
    finally:
        run_log.finished_at = datetime.utcnow()
        database.save_run_log(run_log)
