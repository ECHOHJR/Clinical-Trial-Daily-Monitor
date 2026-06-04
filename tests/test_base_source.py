from __future__ import annotations

from datetime import date
from pathlib import Path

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
    monkeypatch.setenv("CLINICAL_MONITOR_NMPA_MAX_WORKERS", "3")
    monkeypatch.setenv("CLINICAL_MONITOR_EXPORT_TRANSLATE_TITLES", "true")

    settings = load_settings()

    assert settings.request_delay == 0.4
    assert settings.source_request_delays["cde"] == 0.9
    assert settings.source_request_delays["eu_ctis"] == 0.2
    assert settings.china_drug_trials_page_wait_ms == 2500
    assert settings.nmpa_max_workers == 3
    assert settings.export_translate_titles is True


def test_load_settings_falls_back_to_default_nmpa_workers_on_invalid_value(monkeypatch) -> None:
    monkeypatch.setenv("CLINICAL_MONITOR_NMPA_MAX_WORKERS", "0")

    settings = load_settings()

    assert settings.nmpa_max_workers == 1


def test_load_settings_anchors_default_paths_to_project_root(monkeypatch) -> None:
    monkeypatch.delenv("CLINICAL_MONITOR_DB_PATH", raising=False)
    monkeypatch.delenv("CLINICAL_MONITOR_EXPORT_DIR", raising=False)
    monkeypatch.delenv("CLINICAL_MONITOR_RAW_DIR", raising=False)
    monkeypatch.delenv("CLINICAL_MONITOR_TRANSLATION_CACHE_PATH", raising=False)

    settings = load_settings()

    assert settings.db_path.name == "clinical_monitor.db"
    assert settings.db_path.parent.name == "_local"
    local_dir = settings.db_path.parent
    assert local_dir == settings.export_dir.parent
    assert local_dir == settings.raw_dir.parent
    assert local_dir == settings.translation_cache_path.parent

    project_root = local_dir.parent
    assert project_root == settings.export_dir.parent.parent
    assert project_root == settings.raw_dir.parent.parent
    assert project_root == settings.translation_cache_path.parent.parent
    assert settings.export_dir.name == "exports"
    assert settings.export_dir.parent.name == "_local"
    assert settings.raw_dir.name == "raw"
    assert settings.translation_cache_path.name == "title_translation_cache.json"


def test_load_settings_prefers_project_browser_over_playwright_browser(monkeypatch, tmp_path) -> None:
    project_browser = tmp_path / "browser" / "chrome-win64" / "chrome.exe"
    project_browser.parent.mkdir(parents=True)
    project_browser.write_text("browser", encoding="utf-8")
    playwright_browser = tmp_path / "pw" / "chrome.exe"
    playwright_browser.parent.mkdir(parents=True)
    playwright_browser.write_text("browser", encoding="utf-8")

    monkeypatch.delenv("CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE", raising=False)
    monkeypatch.setattr("clinical_monitor.config.settings._PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(
        "clinical_monitor.config.settings._resolve_playwright_chromium_executable",
        lambda: playwright_browser,
    )

    settings = load_settings()

    assert settings.nmpa_browser_executable_path == project_browser


def test_load_settings_uses_playwright_browser_when_project_browser_missing(monkeypatch, tmp_path) -> None:
    playwright_browser = tmp_path / "pw" / "chrome.exe"
    playwright_browser.parent.mkdir(parents=True)
    playwright_browser.write_text("browser", encoding="utf-8")

    monkeypatch.delenv("CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE", raising=False)
    monkeypatch.setattr("clinical_monitor.config.settings._PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(
        "clinical_monitor.config.settings._resolve_playwright_chromium_executable",
        lambda: playwright_browser,
    )

    settings = load_settings()

    assert settings.nmpa_browser_executable_path == playwright_browser


def test_load_settings_prefers_explicit_browser_over_other_candidates(monkeypatch, tmp_path) -> None:
    explicit_browser = tmp_path / "custom" / "chrome.exe"
    explicit_browser.parent.mkdir(parents=True)
    explicit_browser.write_text("browser", encoding="utf-8")

    monkeypatch.setenv("CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE", str(explicit_browser))
    monkeypatch.setattr(
        "clinical_monitor.config.settings._resolve_playwright_chromium_executable",
        lambda: Path("C:/playwright/chrome.exe"),
    )

    settings = load_settings()

    assert settings.nmpa_browser_executable_path == explicit_browser


def test_build_source_registry_includes_nmpa_by_default() -> None:
    registry = build_source_registry(Settings())

    assert "nmpa_approval" in registry


def test_build_source_registry_can_disable_nmpa() -> None:
    registry = build_source_registry(Settings(enable_nmpa_approval=False))

    assert "nmpa_approval" not in registry