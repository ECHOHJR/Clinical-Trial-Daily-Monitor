from __future__ import annotations

from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date
from datetime import datetime
from pathlib import Path
from time import perf_counter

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
    failure_context: dict[str, object] = field(default_factory=dict)
    fetch_seconds: float = 0.0
    write_seconds: float = 0.0
    total_seconds: float = 0.0
    fetch_metrics: dict[str, float | int] = field(default_factory=dict)


@dataclass(frozen=True)
class RunAllResult:
    results: dict[str, SourceRunResult]
    report_date: date
    export_performed: bool
    xlsx_path: Path | None = None
    translation_seconds: float = 0.0
    export_seconds: float = 0.0
    total_seconds: float = 0.0


def run_all_sources(
    settings: Settings,
    *,
    max_workers: int | None = None,
    export_after_run: bool = True,
) -> RunAllResult:
    """Fetch all sources concurrently using a thread pool.

    Each source runs in its own thread so HTTP/browser waits don't block
    other sources.  The database write is still serialized inside each
    thread (SQLite is thread-safe in WAL mode).
    """
    total_started_at = perf_counter()
    database = Database(settings.db_path)
    database.initialize()

    registry = build_source_registry(settings)
    results: dict[str, SourceRunResult] = {}
    china_registry = {
        source_name: source
        for source_name, source in registry.items()
        if source_name == "china_drug_trials"
    }
    nmpa_source_names = [
        source_name
        for source_name, source in registry.items()
        if isinstance(source, NMPAApprovalSource)
    ]
    other_registry = {
        source_name: source
        for source_name, source in registry.items()
        if source_name not in nmpa_source_names and source_name not in china_registry
    }
    nmpa_registry = {
        source_name: registry[source_name]
        for source_name in nmpa_source_names
    }

    # Default to number of sources, but cap at a sensible limit so we don't
    # overwhelm local resources (e.g. each browser-based source eats memory).
    if max_workers is None:
        max_workers = min(len(other_registry), 8) if other_registry else 1

    future_to_source: dict = {}
    with ExitStack() as stack:
        if other_registry:
            executor = stack.enter_context(ThreadPoolExecutor(max_workers=max_workers))
            future_to_source.update(
                {
                    executor.submit(
                        _run_source,
                        database,
                        source_name,
                        source,
                        raise_on_error=False,
                    ): source_name
                    for source_name, source in other_registry.items()
                }
            )

        if china_registry:
            china_executor = stack.enter_context(ThreadPoolExecutor(max_workers=1))
            future_to_source.update(
                {
                    china_executor.submit(
                        _run_source,
                        database,
                        source_name,
                        source,
                        raise_on_error=False,
                    ): source_name
                    for source_name, source in china_registry.items()
                }
            )

        if nmpa_registry:
            nmpa_max_workers = min(len(nmpa_registry), settings.nmpa_max_workers)
            if nmpa_max_workers <= 1:
                results.update(_run_nmpa_sources_with_shared_driver(database, nmpa_registry))
            else:
                nmpa_executor = stack.enter_context(ThreadPoolExecutor(max_workers=nmpa_max_workers))
                future_to_source.update(
                    {
                        nmpa_executor.submit(
                            _run_source,
                            database,
                            source_name,
                            source,
                            raise_on_error=False,
                        ): source_name
                        for source_name, source in nmpa_registry.items()
                    }
                )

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

    report_date = settings.capture_end_date or settings.capture_start_date or date.today()
    export_seconds = 0.0
    translation_seconds = 0.0
    xlsx_path: Path | None = None
    if export_after_run:
        export_started_at = perf_counter()
        export_result = export_daily_report(settings, report_date)
        xlsx_path = getattr(export_result, "xlsx_path", None)
        translation_seconds = export_result.translation_seconds
        export_seconds = _round_seconds(perf_counter() - export_started_at)

    return RunAllResult(
        results=results,
        report_date=report_date,
        export_performed=export_after_run,
        xlsx_path=xlsx_path,
        translation_seconds=translation_seconds,
        export_seconds=export_seconds,
        total_seconds=_round_seconds(perf_counter() - total_started_at),
    )


def run_single_source(settings: Settings, source_name: str) -> int:
    database = Database(settings.db_path)
    database.initialize()
    registry = build_source_registry(settings)
    if source_name not in registry:
        raise KeyError(f"Unknown source: {source_name}")
    result = _run_source(database, source_name, registry[source_name], raise_on_error=True)
    return result.new_count


def _run_nmpa_sources_with_shared_driver(
    database: Database,
    nmpa_registry: dict[str, NMPAApprovalSource],
) -> dict[str, SourceRunResult]:
    shared_results: dict[str, SourceRunResult] = {}
    first_source = next(iter(nmpa_registry.values()))

    try:
        with first_source._open_driver() as shared_driver:
            for source_name, source in nmpa_registry.items():
                shared_results[source_name] = _run_source(
                    database,
                    source_name,
                    source,
                    raise_on_error=False,
                    shared_driver=shared_driver,
                )
    except Exception as exc:
        for source_name in nmpa_registry:
            shared_results[source_name] = SourceRunResult(
                source=source_name,
                status="failed",
                failed_count=1,
                error=str(exc),
            )

    return shared_results


def _run_source(
    database: Database,
    source_name: str,
    source,
    *,
    raise_on_error: bool,
    shared_driver=None,
) -> SourceRunResult:
    run_log = RunLog(job_name="run-source", source=source_name)
    total_started_at = perf_counter()
    fetch_started_at = total_started_at
    fetch_seconds = 0.0
    write_started_at: float | None = None
    write_seconds = 0.0
    try:
        if shared_driver is None:
            records, payloads = source.fetch()
        else:
            records, payloads = source.fetch_with_driver(shared_driver)
        fetch_seconds = _round_seconds(perf_counter() - fetch_started_at)
        fetch_metrics = source.get_fetch_metrics()

        write_started_at = perf_counter()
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
        write_seconds = _round_seconds(perf_counter() - write_started_at)
        run_log.status = "completed"
        run_log.new_count = inserted
        return SourceRunResult(
            source=source_name,
            status="completed",
            new_count=inserted,
            fetch_seconds=fetch_seconds,
            write_seconds=write_seconds,
            total_seconds=_round_seconds(perf_counter() - total_started_at),
            fetch_metrics=fetch_metrics,
        )
    except Exception as exc:
        now = perf_counter()
        fetch_metrics = source.get_fetch_metrics()
        if fetch_seconds == 0.0:
            fetch_seconds = _round_seconds(now - fetch_started_at)
        elif write_started_at is not None and write_seconds == 0.0:
            write_seconds = _round_seconds(now - write_started_at)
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
            failure_context=source.get_failure_context(),
            fetch_seconds=fetch_seconds,
            write_seconds=write_seconds,
            total_seconds=_round_seconds(now - total_started_at),
            fetch_metrics=fetch_metrics,
        )
    finally:
        run_log.finished_at = datetime.utcnow()
        database.save_run_log(run_log)


def _round_seconds(value: float) -> float:
    return round(value, 3)
