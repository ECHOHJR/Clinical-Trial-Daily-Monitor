from __future__ import annotations

import errno
import platform
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from time import perf_counter
from typing import Iterable

from bs4 import BeautifulSoup

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource, UC_DRIVER_CREATE_LOCK, run_cleanup_steps


from clinical_monitor.constants import DEFAULT_USER_AGENT
from clinical_monitor.sources.date_parsers import parse_iso_date, parse_slash_date


HOME_URL = "https://www.chictr.org.cn/searchproj.html"
BASE_URL = "https://www.chictr.org.cn"
DETAIL_URL_TEMPLATE = "https://www.chictr.org.cn/showproj.html?proj={project_id}"
DEFAULT_LOOKBACK_DAYS = 1
PAGE_WAIT_SECONDS = 6
MAX_DRIVER_CREATE_ATTEMPTS = 3


class ChiCTRSource(BaseSource):
    source_name = "chictr"

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self._reset_fetch_metrics()

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        self.clear_failure_context()
        self._reset_fetch_metrics()
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)
        current_page = 1
        should_continue = True

        with self._open_driver() as driver:
            while should_continue:
                self._increment_fetch_metric("pages_scanned")
                list_html = self._measure_fetch_stage(
                    "list_request_seconds",
                    self._fetch_list_html,
                    driver,
                    current_page,
                )
                rows, total_pages = self._measure_fetch_stage("list_parse_seconds", self._parse_list_html, list_html)
                if not rows:
                    break

                for row in rows:
                    if self.is_after_window(row["registration_date"], end_date):
                        self._increment_fetch_metric("after_window_skips")
                        continue
                    if self.is_before_window(row["registration_date"], start_date):
                        self._increment_fetch_metric("before_window_skips")
                        should_continue = False
                        break

                    self._increment_fetch_metric("detail_pages")
                    detail_html = self._measure_fetch_stage(
                        "detail_request_seconds",
                        self._fetch_detail_html,
                        driver,
                        row["project_id"],
                    )
                    record = self._measure_fetch_stage("map_record_seconds", self._map_record, row, detail_html)
                    self._increment_fetch_metric("yielded_records")
                    yield record
                    self._throttle_and_track()

                if not should_continue or current_page >= total_pages:
                    break

                current_page += 1
                self._throttle_and_track()

    def get_fetch_metrics(self) -> dict[str, float | int]:
        self._ensure_fetch_metrics()
        return {
            key: round(value, 3) if isinstance(value, float) else value
            for key, value in self._fetch_metrics.items()
        }

    def _reset_fetch_metrics(self) -> None:
        self._fetch_metrics: dict[str, float | int] = {
            "open_driver_seconds": 0.0,
            "driver_create_seconds": 0.0,
            "driver_retry_wait_seconds": 0.0,
            "cleanup_seconds": 0.0,
            "list_request_seconds": 0.0,
            "list_parse_seconds": 0.0,
            "detail_request_seconds": 0.0,
            "map_record_seconds": 0.0,
            "page_ready_wait_seconds": 0.0,
            "throttle_seconds": 0.0,
            "pages_scanned": 0,
            "detail_pages": 0,
            "yielded_records": 0,
            "after_window_skips": 0,
            "before_window_skips": 0,
        }

    def _ensure_fetch_metrics(self) -> None:
        if not hasattr(self, "_fetch_metrics"):
            self._reset_fetch_metrics()

    def _measure_fetch_stage(self, metric_name: str, func, *args, **kwargs):
        started_at = perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            self._add_fetch_seconds(metric_name, perf_counter() - started_at)

    def _add_fetch_seconds(self, metric_name: str, duration: float) -> None:
        self._ensure_fetch_metrics()
        self._fetch_metrics[metric_name] = float(self._fetch_metrics.get(metric_name, 0.0)) + duration

    def _increment_fetch_metric(self, metric_name: str, amount: int = 1) -> None:
        self._ensure_fetch_metrics()
        self._fetch_metrics[metric_name] = int(self._fetch_metrics.get(metric_name, 0)) + amount

    def _throttle_and_track(self) -> None:
        started_at = perf_counter()
        self.throttle()
        self._add_fetch_seconds("throttle_seconds", perf_counter() - started_at)

    @contextmanager
    def _open_driver(self):
        try:
            import undetected_chromedriver as uc
            from selenium.common.exceptions import SessionNotCreatedException
        except ImportError as exc:
            raise RuntimeError(
                "ChiCTRSource requires the optional selenium and undetected-chromedriver dependencies."
            ) from exc

        browser_executable_path = self.settings.nmpa_browser_executable_path
        version_main = self._resolve_browser_major_version(browser_executable_path)
        profile_dir = Path(tempfile.mkdtemp(prefix="clinical-monitor-chictr-"))
        driver = None
        service = None
        started_at = perf_counter()

        try:
            with UC_DRIVER_CREATE_LOCK:
                self._clear_known_driver_conflict_artifacts()
                driver = self._create_driver_with_retries(
                    uc,
                    browser_executable_path,
                    version_main,
                    profile_dir,
                    SessionNotCreatedException,
                )
            self._add_fetch_seconds("open_driver_seconds", perf_counter() - started_at)
            service = getattr(driver, "service", None)
            self._refresh_session(driver)
            yield driver
        finally:
            cleanup_started_at = perf_counter()
            try:
                run_cleanup_steps(
                    self.source_name,
                    [
                        ("selenium browser windows", lambda: self._close_driver_windows(driver)),
                        ("selenium driver", getattr(driver, "quit", None)),
                        ("selenium service", getattr(service, "stop", None)),
                        ("selenium temp profile", lambda: shutil.rmtree(profile_dir, ignore_errors=True)),
                    ],
                )
            finally:
                self._add_fetch_seconds("cleanup_seconds", perf_counter() - cleanup_started_at)

    def _build_driver_options(self, chrome_options_factory, profile_dir: Path, browser_executable_path: Path | None = None):
        options = chrome_options_factory()
        for argument in (
            "--lang=zh-CN",
            "--window-size=1440,900",
            "--disable-blink-features=AutomationControlled",
            f"--user-data-dir={profile_dir}",
            f"--user-agent={DEFAULT_USER_AGENT}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-default-apps",
        ):
            options.add_argument(argument)
        if browser_executable_path is not None and hasattr(options, "binary_location"):
            options.binary_location = str(browser_executable_path)
        return options

    def _create_driver(self, uc, browser_executable_path: Path | None, version_main: int | None, profile_dir: Path):
        options = self._build_driver_options(uc.ChromeOptions, profile_dir, browser_executable_path)
        return uc.Chrome(
            options=options,
            headless=self.settings.chictr_headless,
            use_subprocess=False,
            version_main=version_main,
            patcher_force_close=False,
            browser_executable_path=(str(browser_executable_path) if browser_executable_path else None),
        )

    def _create_driver_with_retries(
        self,
        uc,
        browser_executable_path: Path | None,
        version_main: int | None,
        profile_dir: Path,
        session_not_created_exception,
    ):
        last_error: OSError | Exception | None = None
        requested_version = version_main
        for attempt in range(1, MAX_DRIVER_CREATE_ATTEMPTS + 1):
            try:
                started_at = perf_counter()
                try:
                    return self._create_driver(uc, browser_executable_path, requested_version, profile_dir)
                finally:
                    self._add_fetch_seconds("driver_create_seconds", perf_counter() - started_at)
            except session_not_created_exception as exc:
                last_error = exc
                self._cleanup_failed_driver_attempt(profile_dir)
                fallback_version = self._resolve_fallback_browser_major_version(
                    str(exc),
                    browser_executable_path,
                    requested_version,
                )
                if fallback_version is None and not self._is_retryable_startup_session_error(exc):
                    raise
                if fallback_version is not None:
                    requested_version = fallback_version
            except OSError as exc:
                last_error = exc
                self._cleanup_failed_driver_attempt(profile_dir)
                if not self._is_retryable_driver_exists_error(exc):
                    raise
                self._clear_driver_conflict_artifacts(exc)
            except Exception as exc:
                last_error = exc
                raise

            if attempt >= MAX_DRIVER_CREATE_ATTEMPTS:
                break
            retry_started_at = perf_counter()
            time.sleep(float(attempt))
            self._add_fetch_seconds("driver_retry_wait_seconds", perf_counter() - retry_started_at)

        assert last_error is not None
        raise last_error

    def _cleanup_failed_driver_attempt(self, profile_dir: Path) -> None:
        shutil.rmtree(profile_dir, ignore_errors=True)
        profile_dir.mkdir(parents=True, exist_ok=True)

    def _is_retryable_startup_session_error(self, exc: Exception) -> bool:
        message = str(exc).lower()
        return "cannot connect to chrome" in message or "chrome not reachable" in message

    def _is_retryable_driver_exists_error(self, exc: OSError) -> bool:
        if isinstance(exc, FileExistsError):
            return True
        if getattr(exc, "winerror", None) == 183:
            return True
        if getattr(exc, "errno", None) == errno.EEXIST:
            return True
        return "undetected_chromedriver.exe" in str(exc) and (
            "WinError 183" in str(exc) or "当文件已存在时" in str(exc)
        )

    def _clear_driver_conflict_artifacts(self, exc: OSError) -> None:
        source_path = getattr(exc, "filename", None)
        candidates = [getattr(exc, "filename2", None), *self._driver_conflict_candidate_paths()]
        if source_path:
            source_candidate = Path(str(source_path))
            if source_candidate.name == "chromedriver.exe" and source_candidate.parent.name == "chromedriver-win32":
                candidates.append(str(source_candidate.parent.parent / "undetected_chromedriver.exe"))
        candidates.extend(arg for arg in getattr(exc, "args", ()) if isinstance(arg, str))
        for candidate in candidates:
            if not candidate:
                continue
            candidate_path = Path(str(candidate))
            if candidate_path.name != "undetected_chromedriver.exe":
                continue
            try:
                if candidate_path.exists():
                    candidate_path.unlink()
            except OSError:
                continue

    def _clear_known_driver_conflict_artifacts(self) -> None:
        for candidate in self._driver_conflict_candidate_paths():
            candidate_path = Path(candidate)
            try:
                if candidate_path.exists():
                    candidate_path.unlink()
            except OSError:
                continue

    def _driver_conflict_candidate_paths(self) -> list[str]:
        return [
            str(Path.home() / "AppData" / "Roaming" / "undetected_chromedriver" / "undetected_chromedriver.exe"),
        ]

    def _resolve_browser_major_version(self, executable_path: Path | None) -> int | None:
        if self.settings.nmpa_browser_version_main is not None:
            return self.settings.nmpa_browser_version_main
        if executable_path is None:
            return None
        return self._resolve_browser_major_version_from_binary(executable_path)

    def _resolve_fallback_browser_major_version(
        self,
        error_message: str,
        executable_path: Path | None,
        requested_version: int | None,
    ) -> int | None:
        fallback_version = self._extract_browser_major_version_from_error(error_message)
        if fallback_version is None:
            fallback_version = self._detect_browser_major_version(executable_path)
        if fallback_version is None or fallback_version == requested_version:
            return None
        return fallback_version

    def _extract_browser_major_version_from_error(self, error_message: str) -> int | None:
        match = re.search(r"Current browser version is (\d+)\.\d+\.\d+\.\d+", error_message)
        if match is None:
            return None
        return int(match.group(1))

    def _detect_browser_major_version(self, executable_path: Path | None) -> int | None:
        if executable_path is None:
            return None
        return self._resolve_browser_major_version_from_binary(executable_path)

    def _resolve_browser_major_version_from_binary(self, executable_path: Path) -> int | None:
        if platform.system() == "Windows":
            metadata_version = self._resolve_browser_major_version_from_windows_metadata(executable_path)
            if metadata_version is not None:
                return metadata_version

        try:
            completed = subprocess.run(
                [str(executable_path), "--version"],
                check=True,
                capture_output=True,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return None

        stdout = completed.stdout.decode("utf-8", errors="ignore")
        match = re.search(r"(\d+)\.\d+\.\d+\.\d+", stdout)
        if match is None:
            return None
        return int(match.group(1))

    def _resolve_browser_major_version_from_windows_metadata(self, executable_path: Path) -> int | None:
        try:
            import ctypes
            from ctypes import wintypes
        except ImportError:
            return None

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
                ("dwFileFlagsMask", wintypes.DWORD),
                ("dwFileFlags", wintypes.DWORD),
                ("dwFileOS", wintypes.DWORD),
                ("dwFileType", wintypes.DWORD),
                ("dwFileSubtype", wintypes.DWORD),
                ("dwFileDateMS", wintypes.DWORD),
                ("dwFileDateLS", wintypes.DWORD),
            ]

        version_dll = getattr(ctypes, "windll", None)
        if version_dll is None or not hasattr(version_dll, "version"):
            return None

        info_size = version_dll.version.GetFileVersionInfoSizeW(str(executable_path), None)
        if info_size <= 0:
            return None

        buffer = ctypes.create_string_buffer(info_size)
        if not version_dll.version.GetFileVersionInfoW(str(executable_path), 0, info_size, buffer):
            return None

        value_ptr = ctypes.c_void_p()
        value_len = wintypes.UINT()
        if not version_dll.version.VerQueryValueW(
            buffer,
            "\\",
            ctypes.byref(value_ptr),
            ctypes.byref(value_len),
        ):
            return None

        if value_len.value < ctypes.sizeof(VS_FIXEDFILEINFO):
            return None

        fixed_info = ctypes.cast(value_ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        major_version = fixed_info.dwFileVersionMS >> 16
        if major_version <= 0:
            return None
        return int(major_version)

    def _close_driver_windows(self, driver) -> None:
        if driver is None:
            return
        try:
            window_handles = list(getattr(driver, "window_handles", []) or [])
        except Exception:
            return
        for handle in reversed(window_handles):
            try:
                driver.switch_to.window(handle)
                driver.close()
            except Exception:
                continue

    def _refresh_session(self, driver) -> None:
        driver.get(BASE_URL)
        self._wait_for_page_ready(driver)
        driver.get(HOME_URL)
        self._wait_for_page_ready(driver)

    def _wait_for_page_ready(self, driver) -> None:
        started_at = perf_counter()
        try:
            from selenium.webdriver.support.ui import WebDriverWait

            WebDriverWait(driver, PAGE_WAIT_SECONDS).until(
                lambda current_driver: (
                    "中国临床试验注册中心" in (current_driver.title or "")
                    and "showproj.html?proj=" in current_driver.page_source
                )
                or not self._is_blocked_html(current_driver.page_source)
            )
        except Exception:
            return
        finally:
            self._add_fetch_seconds("page_ready_wait_seconds", perf_counter() - started_at)

    def _fetch_list_html(self, driver, current_page: int) -> str:
        if current_page == 1:
            html = driver.page_source
            if self._is_expected_html(html, expected_text="showproj.html?proj="):
                return html
            return self._fetch_html(driver, HOME_URL, expected_text="showproj.html?proj=")
        url = f"{HOME_URL}?page={current_page}"
        return self._fetch_html(driver, url, expected_text="showproj.html?proj=")

    def _fetch_detail_html(self, driver, project_id: str) -> str:
        url = DETAIL_URL_TEMPLATE.format(project_id=project_id)
        return self._fetch_html(driver, url, expected_text="注册号")

    def _fetch_html(self, driver, url: str, *, expected_text: str | None = None) -> str:
        for attempt in (1, 2):
            driver.get(url)
            self._wait_for_page_ready(driver)
            html = driver.page_source
            if not self._is_blocked_html(html):
                if not self._is_expected_html(html, expected_text=expected_text):
                    self._remember_page_validation_failure(
                        driver,
                        url,
                        html,
                        expected_text=expected_text,
                    )
                    raise RuntimeError(f"ChiCTR page did not contain expected marker: {url}")
                return html
            if attempt == 1:
                self._refresh_session(driver)
                continue
            raise RuntimeError(
                f"ChiCTR page request failed with status 405: {url}"
            )
        raise RuntimeError(f"ChiCTR page request failed after retry: {url}")

    def _is_expected_html(self, html: str, *, expected_text: str | None = None) -> bool:
        if self._is_blocked_html(html):
            return False
        if expected_text is not None and expected_text not in html:
            return False
        return True

    def _remember_page_validation_failure(
        self,
        driver,
        url: str,
        html: str,
        *,
        expected_text: str | None = None,
    ) -> None:
        self.remember_failure_context(
            stage="page_validation",
            url=url,
            expected_text=expected_text,
            page_title=(getattr(driver, "title", None) or None),
            is_blocked_html=self._is_blocked_html(html),
            html_snippet=self._build_html_snippet(html),
        )

    def _build_html_snippet(self, html: str, *, max_length: int = 400) -> str:
        compact = re.sub(r"\s+", " ", html).strip()
        if len(compact) <= max_length:
            return compact
        return compact[:max_length] + "..."

    def _is_blocked_html(self, html: str) -> bool:
        normalized_html = html.lower()
        return (
            "<title>405</title>" in normalized_html
            or "您的访问被阻断" in html
            or "aliyun_waf_aa" in normalized_html
            or "aliyun_waf_bb" in normalized_html
            or "滑动验证页面" in html
            or "婊戝姩楠岃瘉椤甸潰" in html
        )

    def _parse_list_html(self, html: str) -> tuple[list[dict], int]:
        soup = BeautifulSoup(html, "lxml")
        rows: list[dict] = []

        for table_row in soup.select("table tr"):
            cells = table_row.find_all("td")
            if len(cells) < 5:
                continue

            detail_link = cells[2].select_one("a[href*='showproj.html?proj=']")
            if not detail_link:
                continue

            match = re.search(r"proj=(\d+)", detail_link.get("href", ""))
            if not match:
                continue

            registry_number = cells[1].get_text(" ", strip=True)
            title = detail_link.get_text(" ", strip=True)
            sponsor = cells[2].find("p").get_text(" ", strip=True) if cells[2].find("p") else None
            study_type = cells[3].get_text(" ", strip=True)
            registration_date = parse_slash_date(cells[4].get_text(" ", strip=True))

            rows.append(
                {
                    "project_id": match.group(1),
                    "registry_number": registry_number,
                    "title": title,
                    "sponsor": sponsor,
                    "study_type": study_type,
                    "registration_date": registration_date,
                }
            )

        total_pages = 1
        page_text = soup.get_text(" ", strip=True)
        page_match = re.search(r"共\s*(\d+)\s*页", page_text)
        if page_match:
            total_pages = int(page_match.group(1))

        return rows, total_pages

    def _map_record(self, row: dict, detail_html: str) -> NormalizedRecord:
        fields = self._extract_detail_fields(detail_html)
        display_title = fields.get("注册题目") or row["title"]
        scientific_title = fields.get("研究课题的正式科学名称")
        disease = fields.get("研究疾病")
        intervention = self._extract_intervention_summary(fields.get("干预措施"))
        drug = self._extract_drug_name(display_title, scientific_title, intervention)
        registration_date = parse_iso_date(fields.get("注册时间")) or row["registration_date"]
        updated_date = parse_iso_date(fields.get("最近更新日期")) or registration_date

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title=display_title or scientific_title or row["title"],
            drug=drug,
            indication=disease,
            protocol_summary=fields.get("研究目的") or scientific_title,
            study_phase=fields.get("Study phase"),
            primary_endpoint=fields.get("主要结局指标"),
            secondary_endpoint=fields.get("次要结局指标"),
            sponsor=fields.get("研究实施负责（组长）单位") or row["sponsor"],
            first_published_date=registration_date,
            last_updated_date=updated_date,
            detail_url=DETAIL_URL_TEMPLATE.format(project_id=row["project_id"]),
            raw_hash=self.hash_payload(detail_html),
        )

    def _extract_detail_fields(self, html: str) -> dict[str, str]:
        soup = BeautifulSoup(html, "lxml")
        fields: dict[str, str] = {}

        for table_row in soup.select("table tr"):
            cells = table_row.find_all("td")
            if len(cells) == 2:
                label = self._normalize_label(cells[0].get_text("\n", strip=True))
                value = self._clean_value(cells[1].get_text("\n", strip=True))
                if label and value:
                    fields.setdefault(label, value)
            elif len(cells) == 4:
                for index in (0, 2):
                    label = self._normalize_label(cells[index].get_text("\n", strip=True))
                    value = self._clean_value(cells[index + 1].get_text("\n", strip=True))
                    if label and value:
                        fields.setdefault(label, value)

        return fields

    def _normalize_label(self, raw_label: str) -> str:
        if not raw_label:
            return ""
        first_line = raw_label.split("\n", 1)[0].strip()
        first_line = first_line.replace("：", "").replace(":", "")
        return first_line

    def _clean_value(self, raw_value: str) -> str:
        return re.sub(r"\s+", " ", raw_value).strip()

    def _extract_intervention_summary(self, value: str | None) -> str | None:
        if not value:
            return None
        match = re.search(r"干预措施：\s*(.*?)\s*(?:干预措施代码：|Intervention：|$)", value)
        if match:
            return self._clean_value(match.group(1))
        return self._clean_value(value)

    def _extract_drug_name(
        self,
        display_title: str | None,
        scientific_title: str | None,
        intervention: str | None,
    ) -> str | None:
        for title in (display_title, scientific_title):
            if not title:
                continue
            match = re.match(r"^(.{1,80}?)治疗", title)
            if match:
                return self._clean_value(match.group(1))
        return intervention

    # Backward-compatible wrappers that delegate to shared date_parsers.
    def _parse_slash_date(self, value: str | None) -> date:
        return parse_slash_date(value)

    def _parse_iso_date(self, value: str | None) -> date | None:
        return parse_iso_date(value)
