from __future__ import annotations

import json
import os
import platform
from contextlib import suppress
from typing import Optional
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


from clinical_monitor.config.filter_patterns import (
    ONCOLOGY_KEYWORD_PATTERN,
    EQUIVALENCE_TRIAL_PATTERN,
    PHARMA_SPONSOR_INCLUDE_PATTERN,
    PHARMA_SPONSOR_EXCLUDE_PATTERN,
    TRADITIONAL_CHINESE_MEDICINE_PATTERN,
)

# Use __file__ to anchor paths relative to the project root, so the app
# works regardless of which directory it is launched from.
_PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _resolve_packaged_nmpa_browser_executable() -> Path | None:
    candidates = (
        _PROJECT_ROOT / "browser" / "chrome" / "chrome.exe",
        _PROJECT_ROOT / "browser" / "chrome-win64" / "chrome.exe",
        _PROJECT_ROOT / "chrome" / "chrome.exe",
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _resolve_playwright_chromium_executable() -> Path | None:
    try:
        import playwright
    except ImportError:
        return None

    package_root = Path(playwright.__file__).resolve().parent
    browsers_json_path = package_root / "driver" / "package" / "browsers.json"
    browser_root = _resolve_playwright_browser_root()
    chromium_relative_path = _playwright_chromium_relative_path()

    try:
        payload = json.loads(browsers_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    for browser in payload.get("browsers", []):
        if browser.get("name") != "chromium":
            continue
        revision = browser.get("revision")
        if not revision:
            continue
        executable_path = browser_root / f"chromium-{revision}" / chromium_relative_path
        if executable_path.exists():
            return executable_path

    for candidate_root in sorted(browser_root.glob("chromium-*"), reverse=True):
        executable_path = candidate_root / chromium_relative_path
        if executable_path.exists():
            return executable_path

    return None


def _resolve_playwright_browser_root() -> Path:
    configured = os.getenv("PLAYWRIGHT_BROWSERS_PATH")
    if configured and configured != "0":
        return Path(configured)

    system = platform.system()
    if system == "Windows":
        return Path.home() / "AppData" / "Local" / "ms-playwright"
    if system == "Darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def _playwright_chromium_relative_path() -> Path:
    system = platform.system()
    if system == "Windows":
        return Path("chrome-win64") / "chrome.exe"
    if system == "Darwin":
        return Path("chrome-mac") / "Chromium.app" / "Contents" / "MacOS" / "Chromium"
    return Path("chrome-linux") / "chrome"


def _resolve_nmpa_browser_executable_path() -> Path | None:
    if browser_path := _get_optional_str("CLINICAL_MONITOR_NMPA_BROWSER_EXECUTABLE"):
        return Path(browser_path)

    packaged_browser = _resolve_packaged_nmpa_browser_executable()
    if packaged_browser is not None:
        return packaged_browser

    return _resolve_playwright_chromium_executable()


@dataclass(frozen=True)
class Settings:
    environment: str = "development"
    db_path: Path = _PROJECT_ROOT / "data" / "db" / "clinical_monitor.db"
    export_dir: Path = _PROJECT_ROOT / "data" / "exports"
    translation_cache_path: Path = _PROJECT_ROOT / "_local" / "title_translation_cache.json"
    request_timeout: int = 30
    request_delay: float = 0.2
    source_request_delays: dict[str, float] = field(
        default_factory=lambda: {
            "clinicaltrials_gov": 0.1,
            "eu_ctis": 0.2,
            "fda": 0.1,
            "china_drug_trials": 0.1,
            "chictr": 0.15,
            "cde": 0.25,
            "nmpa_approval": 0.2,
            "nmpa_innovation_drug": 0.2,
        }
    )
    use_playwright: bool = False
    chictr_headless: bool = True
    capture_start_date: date | None = None
    capture_end_date: date | None = None
    enable_nmpa_approval: bool = True
    nmpa_browser_channel: str | None = "chrome"
    nmpa_browser_executable_path: Path | None = None
    nmpa_browser_version_main: Optional[int] = None
    nmpa_headless: bool = False
    cde_page_wait_ms: int = 1800
    china_drug_trials_page_wait_ms: int = 1000
    nmpa_page_wait_seconds: float = 1.2
    nmpa_max_workers: int = 1
    nmpa_acceptance_filter: str | None = r"^.X[HS]"
    export_translate_titles: bool = True
    export_oncology_only: bool = True
    oncology_keyword_pattern: str | None = ONCOLOGY_KEYWORD_PATTERN
    export_pharma_sponsor_only: bool = True
    export_exclude_equivalence_trials: bool = True
    export_exclude_traditional_chinese_medicine: bool = True
    equivalence_trial_pattern: str | None = EQUIVALENCE_TRIAL_PATTERN
    traditional_chinese_medicine_pattern: str | None = TRADITIONAL_CHINESE_MEDICINE_PATTERN
    pharma_sponsor_include_pattern: str | None = PHARMA_SPONSOR_INCLUDE_PATTERN
    pharma_sponsor_exclude_pattern: str | None = PHARMA_SPONSOR_EXCLUDE_PATTERN


def _get_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _get_optional_str(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    if value is None:
        return default
    stripped = value.strip()
    return stripped or None


def _get_optional_int(name: str) -> int | None:
    value = _get_optional_str(name)
    if value is None:
        return None
    return int(value)


def _get_optional_float(name: str) -> float | None:
    value = _get_optional_str(name)
    if value is None:
        return None
    return float(value)


def _get_positive_int(name: str, default: int) -> int:
    value = _get_optional_str(name)
    if value is None:
        return default
    with suppress(ValueError):
        parsed = int(value)
        if parsed > 0:
            return parsed
    return default


def _load_source_request_delays(default_delay: float) -> dict[str, float]:
    env_names = {
        "clinicaltrials_gov": "CLINICAL_MONITOR_CLINICALTRIALS_GOV_REQUEST_DELAY",
        "eu_ctis": "CLINICAL_MONITOR_EU_CTIS_REQUEST_DELAY",
        "fda": "CLINICAL_MONITOR_FDA_REQUEST_DELAY",
        "china_drug_trials": "CLINICAL_MONITOR_CHINA_DRUG_TRIALS_REQUEST_DELAY",
        "chictr": "CLINICAL_MONITOR_CHICTR_REQUEST_DELAY",
        "cde": "CLINICAL_MONITOR_CDE_REQUEST_DELAY",
        "nmpa_approval": "CLINICAL_MONITOR_NMPA_APPROVAL_REQUEST_DELAY",
        "nmpa_innovation_drug": "CLINICAL_MONITOR_NMPA_INNOVATION_DRUG_REQUEST_DELAY",
    }
    recommended_defaults = {
        "clinicaltrials_gov": 0.1,
        "eu_ctis": 0.2,
        "fda": 0.1,
        "china_drug_trials": 0.1,
        "chictr": 0.15,
        "cde": 0.25,
        "nmpa_approval": 0.2,
        "nmpa_innovation_drug": 0.2,
    }

    return {
        source: _get_optional_float(env_name) or recommended_defaults[source]
        for source, env_name in env_names.items()
    }


def load_settings() -> Settings:
    request_delay = float(os.getenv("CLINICAL_MONITOR_REQUEST_DELAY", "0.2"))
    return Settings(
        environment=os.getenv("CLINICAL_MONITOR_ENV", "development"),
        db_path=Path(os.getenv("CLINICAL_MONITOR_DB_PATH", str(_PROJECT_ROOT / "data" / "db" / "clinical_monitor.db"))),
        export_dir=Path(os.getenv("CLINICAL_MONITOR_EXPORT_DIR", str(_PROJECT_ROOT / "data" / "exports"))),
        translation_cache_path=Path(
            os.getenv(
                "CLINICAL_MONITOR_TRANSLATION_CACHE_PATH",
                str(_PROJECT_ROOT / "_local" / "title_translation_cache.json"),
            )
        ),
        request_timeout=int(os.getenv("CLINICAL_MONITOR_REQUEST_TIMEOUT", "30")),
        request_delay=request_delay,
        source_request_delays=_load_source_request_delays(request_delay),
        use_playwright=_get_bool("CLINICAL_MONITOR_USE_PLAYWRIGHT", False),
        chictr_headless=_get_bool("CLINICAL_MONITOR_CHICTR_HEADLESS", True),
        enable_nmpa_approval=_get_bool("CLINICAL_MONITOR_ENABLE_NMPA_APPROVAL", True),
        nmpa_browser_channel=_get_optional_str(
            "CLINICAL_MONITOR_NMPA_BROWSER_CHANNEL",
            "chrome",
        ),
        nmpa_browser_executable_path=_resolve_nmpa_browser_executable_path(),
        nmpa_browser_version_main=_get_optional_int("CLINICAL_MONITOR_NMPA_BROWSER_VERSION_MAIN"),
        nmpa_headless=_get_bool("CLINICAL_MONITOR_NMPA_HEADLESS", False),
        cde_page_wait_ms=int(os.getenv("CLINICAL_MONITOR_CDE_PAGE_WAIT_MS", "1800")),
        china_drug_trials_page_wait_ms=int(
            os.getenv("CLINICAL_MONITOR_CHINA_DRUG_TRIALS_PAGE_WAIT_MS", "1000")
        ),
        nmpa_page_wait_seconds=float(os.getenv("CLINICAL_MONITOR_NMPA_PAGE_WAIT_SECONDS", "1.2")),
        nmpa_max_workers=_get_positive_int("CLINICAL_MONITOR_NMPA_MAX_WORKERS", 1),
        nmpa_acceptance_filter=_get_optional_str(
            "CLINICAL_MONITOR_NMPA_ACCEPTANCE_FILTER",
            r"^.X[HS]",
        ),
        export_translate_titles=_get_bool("CLINICAL_MONITOR_EXPORT_TRANSLATE_TITLES", True),
        export_oncology_only=_get_bool("CLINICAL_MONITOR_EXPORT_ONCOLOGY_ONLY", True),
        oncology_keyword_pattern=_get_optional_str(
            "CLINICAL_MONITOR_ONCOLOGY_KEYWORD_PATTERN",
            ONCOLOGY_KEYWORD_PATTERN,
        ),
        export_pharma_sponsor_only=_get_bool("CLINICAL_MONITOR_EXPORT_PHARMA_SPONSOR_ONLY", True),
        export_exclude_equivalence_trials=_get_bool(
            "CLINICAL_MONITOR_EXPORT_EXCLUDE_EQUIVALENCE_TRIALS",
            True,
        ),
        export_exclude_traditional_chinese_medicine=_get_bool(
            "CLINICAL_MONITOR_EXPORT_EXCLUDE_TRADITIONAL_CHINESE_MEDICINE",
            True,
        ),
        equivalence_trial_pattern=_get_optional_str(
            "CLINICAL_MONITOR_EQUIVALENCE_TRIAL_PATTERN",
            EQUIVALENCE_TRIAL_PATTERN,
        ),
        traditional_chinese_medicine_pattern=_get_optional_str(
            "CLINICAL_MONITOR_TRADITIONAL_CHINESE_MEDICINE_PATTERN",
            TRADITIONAL_CHINESE_MEDICINE_PATTERN,
        ),
        pharma_sponsor_include_pattern=_get_optional_str(
            "CLINICAL_MONITOR_PHARMA_SPONSOR_INCLUDE_PATTERN",
            PHARMA_SPONSOR_INCLUDE_PATTERN,
        ),
        pharma_sponsor_exclude_pattern=_get_optional_str(
            "CLINICAL_MONITOR_PHARMA_SPONSOR_EXCLUDE_PATTERN",
            PHARMA_SPONSOR_EXCLUDE_PATTERN,
        ),
    )
