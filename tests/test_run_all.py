from __future__ import annotations

from concurrent.futures import Future
from dataclasses import replace
from datetime import date
import time
from types import SimpleNamespace

from clinical_monitor.config import Settings
from clinical_monitor.models import NormalizedRecord
from clinical_monitor.pipelines.run_all import run_all_sources, run_single_source
from clinical_monitor.pipelines.run_all import SourceRunResult
from clinical_monitor.sources.base import BaseSource
from clinical_monitor.sources.nmpa_approval import NMPAApprovalSource
from clinical_monitor.storage import Database


class _StubSource(BaseSource):
    source_name = "china_drug_trials"

    def __init__(self, settings: Settings, records: list[NormalizedRecord]) -> None:
        super().__init__(settings)
        self._records = records

    def fetch_records(self):
        return list(self._records)


class _FailingStubSource(BaseSource):
    source_name = "eu_ctis"

    def fetch_records(self):
        raise RuntimeError("temporary upstream timeout")


class _StubNMPASource(NMPAApprovalSource):
    def __init__(self, settings: Settings, source_name: str) -> None:
        super().__init__(settings)
        self.source_name = source_name

    def fetch_records(self):
        return []


def test_run_single_source_replaces_existing_records_for_explicit_date_window(
    tmp_path,
    monkeypatch,
) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    settings = replace(
        Settings(db_path=db_path),
        capture_start_date=date(2026, 5, 13),
        capture_end_date=date(2026, 5, 13),
    )
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="china_drug_trials",
                source_record_id="CTR20260001",
                registry_number="CTR20260001",
                title="Old same-day title",
                first_published_date=date(2026, 5, 13),
            ),
            NormalizedRecord(
                source="china_drug_trials",
                source_record_id="CTR20260002",
                registry_number="CTR20260002",
                title="Other day title",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    refreshed_records = [
        NormalizedRecord(
            source="china_drug_trials",
            source_record_id="CTR20261674",
            registry_number="CTR20261674",
            title="New same-day title",
            first_published_date=date(2026, 5, 13),
        )
    ]
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: {
            "china_drug_trials": _StubSource(configured_settings, refreshed_records),
        },
    )

    inserted = run_single_source(settings, "china_drug_trials")

    assert inserted == 1
    same_day_records = database.get_records_by_first_published_date(date(2026, 5, 13))
    assert [record.registry_number for record in same_day_records] == ["CTR20261674"]
    prior_day_records = database.get_records_by_first_published_date(date(2026, 5, 12))
    assert [record.registry_number for record in prior_day_records] == ["CTR20260002"]

    with database.connect() as connection:
        payload_ids = [
            row["source_record_id"]
            for row in connection.execute(
                "SELECT source_record_id FROM raw_payloads WHERE source = 'china_drug_trials'"
            ).fetchall()
        ]

    assert payload_ids == ["CTR20261674"]


def test_run_all_sources_continues_after_single_source_failure(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    settings = replace(
        Settings(db_path=db_path, export_dir=tmp_path / "exports"),
        capture_start_date=date(2026, 5, 13),
        capture_end_date=date(2026, 5, 13),
    )
    refreshed_records = [
        NormalizedRecord(
            source="china_drug_trials",
            source_record_id="CTR20261674",
            registry_number="CTR20261674",
            title="New same-day title",
            first_published_date=date(2026, 5, 13),
        )
    ]
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: {
            "china_drug_trials": _StubSource(configured_settings, refreshed_records),
            "eu_ctis": _FailingStubSource(configured_settings),
        },
    )
    exported_dates: list[date] = []
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.export_daily_report",
        lambda configured_settings, report_date: (
            exported_dates.append(report_date),
            SimpleNamespace(
                translation_seconds=0.0,
                xlsx_path=tmp_path / "exports" / "daily_records_2026-05-13.xlsx",
            ),
        )[1],
    )

    run_result = run_all_sources(settings)
    results = run_result.results

    assert results["china_drug_trials"].status == "completed"
    assert results["china_drug_trials"].new_count == 1
    assert results["china_drug_trials"].fetch_seconds >= 0
    assert results["china_drug_trials"].write_seconds >= 0
    assert results["china_drug_trials"].total_seconds >= 0
    assert results["eu_ctis"].status == "failed"
    assert results["eu_ctis"].failed_count == 1
    assert results["eu_ctis"].error == "temporary upstream timeout"
    assert results["eu_ctis"].fetch_seconds >= 0
    assert results["eu_ctis"].total_seconds >= 0
    assert exported_dates == [date(2026, 5, 13)]
    assert run_result.export_performed is True
    assert run_result.xlsx_path == tmp_path / "exports" / "daily_records_2026-05-13.xlsx"
    assert run_result.report_date == date(2026, 5, 13)
    assert run_result.export_seconds >= 0
    assert run_result.translation_seconds == 0.0
    assert run_result.total_seconds >= 0

    database = Database(db_path)
    stored_records = database.get_records_by_first_published_date(date(2026, 5, 13))
    assert [record.registry_number for record in stored_records] == ["CTR20261674"]


def test_run_all_sources_reuses_shared_driver_for_nmpa_sources_when_workers_is_one(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    settings = replace(
        Settings(db_path=db_path, export_dir=tmp_path / "exports", nmpa_max_workers=1),
        capture_start_date=date(2026, 5, 13),
        capture_end_date=date(2026, 5, 13),
    )
    shared_driver = object()

    class _DriverSession:
        def __enter__(self):
            return shared_driver

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: {
            "nmpa_approval": _StubNMPASource(configured_settings, "nmpa_approval"),
            "nmpa_innovation_drug": _StubNMPASource(configured_settings, "nmpa_innovation_drug"),
        },
    )
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.export_daily_report",
        lambda configured_settings, report_date: SimpleNamespace(translation_seconds=0.0),
    )
    calls: list[tuple[str, bool]] = []

    registry = {
        "nmpa_approval": _StubNMPASource(settings, "nmpa_approval"),
        "nmpa_innovation_drug": _StubNMPASource(settings, "nmpa_innovation_drug"),
    }
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: registry,
    )
    monkeypatch.setattr(registry["nmpa_approval"], "_open_driver", lambda: _DriverSession())

    def _fake_run_source(database, source_name, source, *, raise_on_error, shared_driver=None):
        calls.append((source_name, shared_driver is not None))
        return SourceRunResult(source=source_name, status="completed")

    monkeypatch.setattr("clinical_monitor.pipelines.run_all._run_source", _fake_run_source)

    run_result = run_all_sources(settings)
    results = run_result.results

    assert results["nmpa_approval"].status == "completed"
    assert results["nmpa_innovation_drug"].status == "completed"
    assert calls == [
        ("nmpa_approval", True),
        ("nmpa_innovation_drug", True),
    ]


def test_run_all_sources_runs_nmpa_pool_concurrently(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    settings = replace(
        Settings(db_path=db_path, export_dir=tmp_path / "exports", nmpa_max_workers=2),
        capture_start_date=date(2026, 5, 13),
        capture_end_date=date(2026, 5, 13),
    )
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: {
            "china_drug_trials": _StubSource(configured_settings, []),
            "nmpa_approval": _StubNMPASource(configured_settings, "nmpa_approval"),
            "nmpa_innovation_drug": _StubNMPASource(configured_settings, "nmpa_innovation_drug"),
        },
    )

    def _fake_run_source(database, source_name, source, *, raise_on_error, shared_driver=None):
        assert shared_driver is None
        time.sleep(0.2)
        return SourceRunResult(source=source_name, status="completed")

    monkeypatch.setattr("clinical_monitor.pipelines.run_all._run_source", _fake_run_source)

    started_at = time.perf_counter()
    run_result = run_all_sources(settings, export_after_run=False)
    elapsed = time.perf_counter() - started_at

    assert run_result.results["nmpa_approval"].status == "completed"
    assert run_result.results["nmpa_innovation_drug"].status == "completed"
    assert run_result.results["china_drug_trials"].status == "completed"
    assert elapsed < 0.45


def test_run_all_sources_submits_china_to_dedicated_executor(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    settings = replace(
        Settings(db_path=db_path, export_dir=tmp_path / "exports", nmpa_max_workers=1),
        capture_start_date=date(2026, 5, 13),
        capture_end_date=date(2026, 5, 13),
    )
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: {
            "china_drug_trials": _StubSource(configured_settings, []),
            "eu_ctis": _StubSource(configured_settings, []),
            "nmpa_approval": _StubNMPASource(configured_settings, "nmpa_approval"),
            "nmpa_innovation_drug": _StubNMPASource(configured_settings, "nmpa_innovation_drug"),
        },
    )
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.export_daily_report",
        lambda configured_settings, report_date: SimpleNamespace(translation_seconds=0.0),
    )

    class _RecordingExecutor:
        instances: list["_RecordingExecutor"] = []

        def __init__(self, *, max_workers):
            self.max_workers = max_workers
            self.submitted_sources: list[str] = []
            self.__class__.instances.append(self)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def submit(self, fn, database, source_name, source, *, raise_on_error):
            self.submitted_sources.append(source_name)
            future: Future = Future()
            future.set_result(SourceRunResult(source=source_name, status="completed"))
            return future

    monkeypatch.setattr("clinical_monitor.pipelines.run_all.ThreadPoolExecutor", _RecordingExecutor)
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all._run_nmpa_sources_with_shared_driver",
        lambda database, nmpa_registry: {
            source_name: SourceRunResult(source=source_name, status="completed")
            for source_name in nmpa_registry
        },
    )

    run_result = run_all_sources(settings, export_after_run=False)

    assert run_result.results["china_drug_trials"].status == "completed"
    assert run_result.results["eu_ctis"].status == "completed"
    assert run_result.results["nmpa_approval"].status == "completed"
    assert run_result.results["nmpa_innovation_drug"].status == "completed"
    assert len(_RecordingExecutor.instances) == 2
    submitted_groups = [sorted(instance.submitted_sources) for instance in _RecordingExecutor.instances]
    assert sorted(submitted_groups) == [["china_drug_trials"], ["eu_ctis"]]


def test_run_all_sources_can_skip_export(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    settings = replace(
        Settings(db_path=db_path, export_dir=tmp_path / "exports"),
        capture_start_date=date(2026, 5, 13),
        capture_end_date=date(2026, 5, 13),
    )
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: {
            "china_drug_trials": _StubSource(configured_settings, []),
        },
    )
    export_calls: list[date] = []
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.export_daily_report",
        lambda configured_settings, report_date: export_calls.append(report_date),
    )

    run_result = run_all_sources(settings, export_after_run=False)

    assert export_calls == []
    assert run_result.export_performed is False
    assert run_result.export_seconds == 0.0
    assert run_result.translation_seconds == 0.0
    assert run_result.report_date == date(2026, 5, 13)