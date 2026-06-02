from __future__ import annotations

from datetime import date

from clinical_monitor.config import Settings, load_settings
from clinical_monitor.sources.base import BaseSource, build_source_registry


class DummySource(BaseSource):
    def fetch_records(self):
        return []


def test_resolve_date_window_uses_explicit_capture_date() -> None:
    source = DummySource(
        Settings(
            capture_start_date=date(2026, 5, 8),
            capture_end_date=date(2026, 5, 8),
        )
    )

    start_date, end_date = source.resolve_date_window(1)

    assert start_date == date(2026, 5, 8)
    assert end_date == date(2026, 5, 8)


def test_window_helpers_identify_out_of_range_dates() -> None:
    source = DummySource(Settings())

    assert source.is_after_window(date(2026, 5, 9), date(2026, 5, 8)) is True
    assert source.is_after_window(date(2026, 5, 8), date(2026, 5, 8)) is False
    assert source.is_before_window(date(2026, 5, 7), date(2026, 5, 8)) is True
    assert source.is_before_window(date(2026, 5, 8), date(2026, 5, 8)) is False


def test_get_request_delay_prefers_source_override() -> None:
    source = DummySource(
        Settings(
            request_delay=0.3,
            source_request_delays={"base": 0.6},
        )
    )

    assert source.get_request_delay() == 0.6


def test_get_request_delay_falls_back_to_global_default() -> None:
    source = DummySource(Settings(request_delay=0.3, source_request_delays={}))

    assert source.get_request_delay() == 0.3


def test_load_settings_reads_source_specific_delay_overrides(monkeypatch) -> None:
    monkeypatch.setenv("CLINICAL_MONITOR_REQUEST_DELAY", "0.4")
    monkeypatch.setenv("CLINICAL_MONITOR_CDE_REQUEST_DELAY", "0.9")
    monkeypatch.setenv("CLINICAL_MONITOR_CHINA_DRUG_TRIALS_PAGE_WAIT_MS", "2500")
    monkeypatch.setenv("CLINICAL_MONITOR_EXPORT_TRANSLATE_TITLES", "true")

    settings = load_settings()

    assert settings.request_delay == 0.4
    assert settings.source_request_delays["cde"] == 0.9
    assert settings.source_request_delays["eu_ctis"] == 0.2
    assert settings.china_drug_trials_page_wait_ms == 2500
    assert settings.export_translate_titles is True


def test_load_settings_anchors_default_paths_to_project_root(monkeypatch) -> None:
    monkeypatch.delenv("CLINICAL_MONITOR_DB_PATH", raising=False)
    monkeypatch.delenv("CLINICAL_MONITOR_EXPORT_DIR", raising=False)
    monkeypatch.delenv("CLINICAL_MONITOR_RAW_DIR", raising=False)
    monkeypatch.delenv("CLINICAL_MONITOR_TRANSLATION_CACHE_PATH", raising=False)

    settings = load_settings()

    assert settings.db_path.name == "clinical_monitor.db"
    assert settings.db_path.parent.name == "data"
    data_dir = settings.db_path.parent
    assert data_dir == settings.export_dir.parent
    assert data_dir == settings.raw_dir.parent
    assert data_dir == settings.translation_cache_path.parent

    project_root = data_dir.parent
    assert project_root == settings.export_dir.parent.parent
    assert project_root == settings.raw_dir.parent.parent
    assert project_root == settings.translation_cache_path.parent.parent
    assert settings.export_dir.name == "exports"
    assert settings.export_dir.parent.name == "data"
    assert settings.raw_dir.name == "raw"
    assert settings.translation_cache_path.name == "title_translation_cache.json"


def test_build_source_registry_includes_nmpa_by_default() -> None:
    registry = build_source_registry(Settings())

    assert "nmpa_approval" in registry


def test_build_source_registry_can_disable_nmpa() -> None:
    registry = build_source_registry(Settings(enable_nmpa_approval=False))

    assert "nmpa_approval" not in registry