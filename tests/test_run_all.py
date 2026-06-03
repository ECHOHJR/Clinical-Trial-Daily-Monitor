from __future__ import annotations

from dataclasses import replace
from datetime import date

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
        lambda configured_settings, report_date: exported_dates.append(report_date),
    )

    results = run_all_sources(settings)

    assert results["china_drug_trials"].status == "completed"
    assert results["china_drug_trials"].new_count == 1
    assert results["eu_ctis"].status == "failed"
    assert results["eu_ctis"].failed_count == 1
    assert results["eu_ctis"].error == "temporary upstream timeout"
    assert exported_dates == [date(2026, 5, 13)]

    database = Database(db_path)
    stored_records = database.get_records_by_first_published_date(date(2026, 5, 13))
    assert [record.registry_number for record in stored_records] == ["CTR20261674"]


def test_run_all_sources_runs_nmpa_sources_without_shared_driver(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    settings = replace(
        Settings(db_path=db_path, export_dir=tmp_path / "exports"),
        capture_start_date=date(2026, 5, 13),
        capture_end_date=date(2026, 5, 13),
    )
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.build_source_registry",
        lambda configured_settings: {
            "nmpa_approval": _StubNMPASource(configured_settings, "nmpa_approval"),
            "nmpa_innovation_drug": _StubNMPASource(configured_settings, "nmpa_innovation_drug"),
        },
    )
    monkeypatch.setattr(
        "clinical_monitor.pipelines.run_all.export_daily_report",
        lambda configured_settings, report_date: None,
    )
    calls: list[tuple[str, bool]] = []

    def _fake_run_source(database, source_name, source, *, raise_on_error, shared_driver=None):
        calls.append((source_name, shared_driver is not None))
        return SourceRunResult(source=source_name, status="completed")

    monkeypatch.setattr("clinical_monitor.pipelines.run_all._run_source", _fake_run_source)

    results = run_all_sources(settings)

    assert results["nmpa_approval"].status == "completed"
    assert results["nmpa_innovation_drug"].status == "completed"
    assert calls == [
        ("nmpa_approval", False),
        ("nmpa_innovation_drug", False),
    ]