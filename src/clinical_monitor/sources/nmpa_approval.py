from __future__ import annotations

import errno
import json
import logging
import platform
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from threading import Lock
from typing import Iterable
from urllib.error import URLError
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource, run_cleanup_steps


LIST_URL = "https://www.nmpa.gov.cn/zwfw/zwfwpjfbzs/pjfbzsyp/index.html"
BASE_URL = "https://www.nmpa.gov.cn"
DEFAULT_LOOKBACK_DAYS = 1
APPROVAL_KEYWORD = "批准"
DATE_PATTERNS = (
    re.compile(r"\((\d{4})-(\d{2})-(\d{2})\)"),
    re.compile(r"(\d{4})年(\d{2})月(\d{2})日"),
)
CONTENT_SELECTORS = (
    ".article-content",
    ".wp_articlecontent",
    ".TRS_Editor",
    ".content",
    "article",
    "main",
    "body",
)
_NMPA_DRIVER_CREATE_LOCK = Lock()
_NMPA_BROWSER_VERSION_CACHE_LOCK = Lock()
_NMPA_BROWSER_VERSION_CACHE: dict[str, int] = {}
MAX_DRIVER_CREATE_ATTEMPTS = 3
logger = logging.getLogger(__name__)


class NMPAApprovalSource(BaseSource):
    source_name = "nmpa_approval"

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        with self._open_driver() as driver:
            yield from self._iter_records(driver)

    def fetch_with_driver(self, driver) -> tuple[list[NormalizedRecord], list]:
        records = list(self._iter_records(driver))
        payloads = [self._build_payload(record) for record in records]
        return records, payloads

    def _iter_records(self, driver) -> Iterable[NormalizedRecord]:
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)
        list_html = self._load_page_html(driver, LIST_URL)
        for item in self._parse_list_items(list_html):
            published_date = item["published_date"]
            if self.is_after_window(published_date, end_date):
                continue
            if self.is_before_window(published_date, start_date):
                continue

            detail_url = str(item["detail_url"])
            detail_html = self._load_page_html(driver, detail_url)
            detail = self._parse_detail_html(detail_html)
            entries = detail.get("entries") if isinstance(detail.get("entries"), list) else []
            if entries:
                for entry in entries:
                    if isinstance(entry, dict):
                        yield self._map_entry(item, detail, entry, detail_html)
            else:
                yield self._map_item(item, detail, detail_html)
            self.throttle()

    @contextmanager
    def _open_driver(self):
        try:
            import undetected_chromedriver as uc
            from selenium.common.exceptions import SessionNotCreatedException
        except ImportError as exc:
            raise RuntimeError(
                "NMPA approval source requires the optional selenium and "
                "undetected-chromedriver dependencies."
            ) from exc

        browser_executable_path = self._resolve_browser_executable_path()
        version_main = self._resolve_browser_major_version(browser_executable_path)
        profile_dir = Path(tempfile.mkdtemp(prefix="clinical-monitor-nmpa-"))

        with _NMPA_DRIVER_CREATE_LOCK:
            try:
                driver = self._create_driver_with_retries(
                    uc,
                    browser_executable_path,
                    version_main,
                    profile_dir,
                    SessionNotCreatedException,
                )
            except Exception as exc:
                logger.error(
                    "%s：浏览器启动失败。%s",
                    self._display_name(),
                    self._describe_driver_init_error(exc),
                )
                run_cleanup_steps(
                    self.source_name,
                    [
                        ("failed driver init browser processes", lambda: self._cleanup_browser_processes(profile_dir, None)),
                        ("failed driver init temp profile", lambda: shutil.rmtree(profile_dir, ignore_errors=True)),
                    ],
                )
                raise
        try:
            yield driver
        finally:
            self._cleanup_successful_driver_session(driver, profile_dir)

    def _cleanup_successful_driver_session(self, driver, profile_dir: Path) -> None:
        browser_pid = getattr(driver, "browser_pid", None)
        service = getattr(driver, "service", None)
        service_pid = self._service_process_pid(service)
        run_cleanup_steps(
            self.source_name,
            [
                ("selenium browser windows", lambda: self._close_driver_windows(driver)),
                ("selenium driver", getattr(driver, "quit", None)),
                ("selenium service", getattr(service, "stop", None)),
                ("selenium browser processes", lambda: self._cleanup_browser_processes(profile_dir, browser_pid)),
                ("selenium service processes", lambda: self._cleanup_browser_processes(profile_dir, service_pid)),
                ("selenium browser processes recheck", lambda: self._cleanup_browser_processes(profile_dir, None)),
                ("selenium temp profile", lambda: shutil.rmtree(profile_dir, ignore_errors=True)),
            ],
        )

    def _service_process_pid(self, service) -> int | None:
        process = getattr(service, "process", None)
        return getattr(process, "pid", None)

    def _close_driver_windows(self, driver) -> None:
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

    def _build_driver_options(self, uc, profile_dir: Path):
        options = uc.ChromeOptions()
        options.add_argument("--lang=zh-CN")
        options.add_argument("--window-size=1440,900")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument(f"--user-data-dir={profile_dir}")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--disable-default-apps")
        if self.settings.nmpa_headless:
            options.add_argument("--headless=new")
        return options

    def _create_driver(
        self,
        uc,
        browser_executable_path: Path | None,
        version_main: int | None,
        profile_dir: Path,
    ):
        options = self._build_driver_options(uc, profile_dir)
        return uc.Chrome(
            options=options,
            headless=self.settings.nmpa_headless,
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
        last_error: Exception | None = None
        requested_version = version_main

        for attempt in range(1, MAX_DRIVER_CREATE_ATTEMPTS + 1):
            try:
                return self._create_driver(
                    uc,
                    browser_executable_path,
                    requested_version,
                    profile_dir,
                )
            except session_not_created_exception as exc:
                self._cleanup_failed_driver_attempt(profile_dir, attempt, exc)
                fallback_version = self._resolve_fallback_browser_major_version(
                    str(exc),
                    browser_executable_path,
                    requested_version,
                )
                if fallback_version is None:
                    raise
                requested_version = fallback_version
                last_error = exc
            except OSError as exc:
                logger.warning(
                    "%s：浏览器启动时遇到网络或系统问题，正在重试。%s",
                    self._display_name(),
                    self._describe_driver_init_error(exc),
                )
                self._cleanup_failed_driver_attempt(profile_dir, attempt, exc)
                if not self._is_retryable_driver_exists_error(exc):
                    raise
                last_error = exc
                self._clear_driver_conflict_artifacts(exc)

            if attempt >= MAX_DRIVER_CREATE_ATTEMPTS:
                break
            time.sleep(float(attempt))

        assert last_error is not None
        raise last_error

    def _describe_driver_init_error(self, exc: Exception) -> str:
        if isinstance(exc, URLError):
            return f"可能是网络连接超时或被本机网络环境拦截：{exc}"
        message = str(exc)
        if "urlopen error" in message or "WinError 10060" in message:
            return f"可能是网络连接超时或被本机网络环境拦截：{message}"
        current_version = self._extract_browser_major_version_from_error(message)
        if "only supports Chrome version" in message and current_version is not None:
            return f"当前电脑上的 Chrome 主版本是 {current_version}，程序正在尝试切换到兼容版本。"
        return message

    def _cleanup_failed_driver_attempt(self, profile_dir: Path, attempt: int, exc: Exception) -> None:
        self._cleanup_browser_processes(profile_dir, None)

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
        candidates = [
            getattr(exc, "filename2", None),
            str(Path.home() / "AppData" / "Roaming" / "undetected_chromedriver" / "undetected_chromedriver.exe"),
        ]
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

    def _cleanup_browser_processes(self, profile_dir: Path, browser_pid: int | None) -> None:
        system = platform.system()
        if system == "Windows":
            self._cleanup_browser_processes_windows(profile_dir, browser_pid)
            return
        if system in {"Linux", "Darwin"}:
            self._cleanup_browser_processes_posix(profile_dir, browser_pid)

    def _cleanup_browser_processes_windows(self, profile_dir: Path, browser_pid: int | None) -> None:
        if browser_pid is not None:
            self._taskkill_process_tree_windows(browser_pid)
        if not profile_dir.exists():
            return

        target_pids = self._list_browser_process_pids_windows(profile_dir)
        for pid in target_pids:
            if pid == browser_pid:
                continue
            self._taskkill_process_tree_windows(pid)

    def _taskkill_process_tree_windows(self, pid: int) -> None:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            check=False,
            capture_output=True,
            timeout=15,
        )

    def _list_browser_process_pids_windows(self, profile_dir: Path) -> list[int]:
        escaped_profile = str(profile_dir).replace("'", "''")
        command = (
            "$profilePath = '" + escaped_profile + "';"
            "$targets = Get-CimInstance Win32_Process | Where-Object {"
            " $_.CommandLine -and $_.CommandLine -like ('*' + $profilePath + '*') -and ("
            " $_.Name -ieq 'chrome.exe' -or $_.Name -ieq 'msedge.exe' -or $_.Name -ieq 'chromium.exe'"
            " ) } | Select-Object -ExpandProperty ProcessId;"
            "if ($targets) { $targets | ConvertTo-Json -Compress }"
        )
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            check=False,
            capture_output=True,
            timeout=15,
        )
        if completed.returncode != 0:
            return []

        output = completed.stdout.decode("utf-8", errors="ignore").strip()
        if not output:
            return []

        try:
            decoded = json.loads(output)
        except json.JSONDecodeError:
            return []

        if isinstance(decoded, int):
            return [decoded]
        if isinstance(decoded, list):
            return [pid for pid in decoded if isinstance(pid, int)]
        return []

    def _cleanup_browser_processes_posix(self, profile_dir: Path, browser_pid: int | None) -> None:
        if browser_pid is not None:
            subprocess.run(
                ["pkill", "-TERM", "-P", str(browser_pid)],
                check=False,
                capture_output=True,
                timeout=15,
            )
            subprocess.run(
                ["kill", "-9", str(browser_pid)],
                check=False,
                capture_output=True,
                timeout=15,
            )
        if not profile_dir.exists():
            return
        subprocess.run(
            ["pkill", "-f", str(profile_dir)],
            check=False,
            capture_output=True,
            timeout=15,
        )

    def _load_page_html(self, driver, url: str) -> str:
        driver.get(url)
        self._wait_for_page_ready(driver)
        html = driver.page_source
        if self._looks_like_block_page(html):
            raise RuntimeError(
                "NMPA page access is blocked by an anti-bot challenge even with "
                "undetected-chromedriver."
            )
        return html

    def _wait_for_page_ready(self, driver) -> None:
        timeout_seconds = max(self.settings.nmpa_page_wait_seconds, 0.0)
        if timeout_seconds == 0:
            return

        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            try:
                ready_state = driver.execute_script("return document.readyState")
            except Exception:
                break
            if ready_state == "complete":
                return
            time.sleep(min(0.1, max(deadline - time.monotonic(), 0)))

    def _looks_like_block_page(self, html: str) -> bool:
        normalized = html.strip().lower()
        if normalized == "<html><head></head><body></body></html>":
            return True
        return "$_ts.cd=" in html or "fpqQrgG7L6po/eaKJbLE9bqof" in html

    def _resolve_browser_executable_path(self) -> Path | None:
        if self.settings.nmpa_browser_executable_path is not None:
            return self.settings.nmpa_browser_executable_path

        for path in self._browser_executable_candidates():
            if path.exists():
                return path
        return None

    def _resolve_browser_major_version(self, executable_path: Path | None) -> int | None:
        if self.settings.nmpa_browser_version_main is not None:
            return self.settings.nmpa_browser_version_main
        if executable_path is None:
            return None
        cache_key = str(executable_path).lower()
        with _NMPA_BROWSER_VERSION_CACHE_LOCK:
            cached_version = _NMPA_BROWSER_VERSION_CACHE.get(cache_key)
        if cached_version is not None:
            return cached_version

        detected_version = self._resolve_browser_major_version_from_binary(executable_path)
        if detected_version is None:
            return None
        with _NMPA_BROWSER_VERSION_CACHE_LOCK:
            _NMPA_BROWSER_VERSION_CACHE[cache_key] = detected_version
        return detected_version

    def _cache_browser_major_version(self, executable_path: Path | None, version: int | None) -> None:
        if executable_path is None or version is None:
            return
        cache_key = str(executable_path).lower()
        with _NMPA_BROWSER_VERSION_CACHE_LOCK:
            _NMPA_BROWSER_VERSION_CACHE[cache_key] = version

    def _display_name(self) -> str:
        if self.source_name == "nmpa_innovation_drug":
            return "NMPA 创新药"
        return "NMPA 批准公告"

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
        self._cache_browser_major_version(executable_path, fallback_version)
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

    def _browser_executable_candidates(self) -> tuple[Path, ...]:
        system = platform.system()
        channel = (self.settings.nmpa_browser_channel or "chrome").lower()

        # Try the user-provided explicit path first
        if self.settings.nmpa_browser_executable_path:
            explicit = Path(self.settings.nmpa_browser_executable_path)
            if explicit.is_file():
                return (explicit,)

        if system == "Windows":
            return self._windows_browser_candidates(channel)
        elif system == "Darwin":
            return self._macos_browser_candidates(channel)
        else:
            return self._linux_browser_candidates(channel)

    def _windows_browser_candidates(self, channel: str) -> tuple[Path, ...]:
        local_app_data = Path.home() / "AppData" / "Local"
        program_files = Path("C:/Program Files")
        program_files_x86 = Path("C:/Program Files (x86)")
        if channel == "msedge":
            return (
                local_app_data / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                program_files / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                program_files_x86 / "Microsoft" / "Edge" / "Application" / "msedge.exe",
            )
        return (
            local_app_data / "Google" / "Chrome" / "Application" / "chrome.exe",
            program_files / "Google" / "Chrome" / "Application" / "chrome.exe",
            program_files_x86 / "Google" / "Chrome" / "Application" / "chrome.exe",
        )

    def _macos_browser_candidates(self, channel: str) -> tuple[Path, ...]:
        if channel == "msedge":
            return (
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                Path.home() / "Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            )
        return (
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        )

    def _linux_browser_candidates(self, channel: str) -> tuple[Path, ...]:
        if channel == "msedge":
            return (
                Path("/usr/bin/microsoft-edge"),
                Path("/usr/bin/microsoft-edge-stable"),
                Path("/opt/microsoft/msedge/msedge"),
            )
        return (
            Path("/usr/bin/google-chrome"),
            Path("/usr/bin/google-chrome-stable"),
            Path("/usr/bin/chromium"),
            Path("/usr/bin/chromium-browser"),
            Path("/opt/google/chrome/chrome"),
            Path("/opt/google/chrome/google-chrome"),
        )

    def _parse_list_items(self, html: str) -> list[dict[str, str | date]]:
        soup = BeautifulSoup(html, "lxml")
        items: list[dict[str, str | date]] = []
        seen: set[str] = set()

        for link in soup.select("a[href]"):
            title = self._clean_text(link.get_text(" ", strip=True))
            if not title or APPROVAL_KEYWORD not in title:
                continue

            published_date = self._extract_date(title)
            href = link.get("href", "")
            detail_url = urljoin(BASE_URL, href)
            detail_slug = self._detail_slug(detail_url)
            if published_date is None or not detail_slug.endswith(".html"):
                continue
            if detail_slug in seen:
                continue

            seen.add(detail_slug)
            items.append(
                {
                    "title": title,
                    "published_date": published_date,
                    "detail_url": detail_url,
                    "detail_slug": detail_slug,
                }
            )

        return items

    def _parse_detail_html(self, html: str) -> dict[str, object]:
        soup = BeautifulSoup(html, "lxml")
        title = self._clean_text(
            (soup.select_one("h1") or soup.select_one("title") or soup.new_tag("span")).get_text(" ", strip=True)
        )
        fields: dict[str, str] = {}

        for table_row in soup.select("tr"):
            cells = [self._clean_text(cell.get_text(" ", strip=True)) for cell in table_row.find_all(["th", "td"])]
            cleaned_cells = [cell for cell in cells if cell]
            if len(cleaned_cells) == 2:
                fields.setdefault(cleaned_cells[0], cleaned_cells[1])
            elif len(cleaned_cells) == 4:
                fields.setdefault(cleaned_cells[0], cleaned_cells[1])
                fields.setdefault(cleaned_cells[2], cleaned_cells[3])

        content_text = None
        for selector in CONTENT_SELECTORS:
            node = soup.select_one(selector)
            if node is None:
                continue
            text = self._clean_multiline_text(node.get_text("\n", strip=True))
            if text:
                content_text = text
                break

        entries = self._extract_entries(soup)

        return {
            "title": title,
            "fields": fields,
            "content_text": content_text,
            "entries": entries,
        }

    def _map_item(
        self,
        item: dict[str, str | date],
        detail: dict[str, object],
        detail_html: str,
    ) -> NormalizedRecord:
        fields = detail["fields"] if isinstance(detail["fields"], dict) else {}
        title = str(detail.get("title") or item["title"])
        detail_url = str(item["detail_url"])
        content_text = detail.get("content_text")

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=self._detail_slug(detail_url),
            title=title,
            drug=self._pick_field(fields, "药品名称", "通用名称", "品种名称"),
            indication=self._pick_field(fields, "适应症", "功能主治"),
            protocol_summary=str(content_text) if content_text else None,
            sponsor=self._pick_field(fields, "申请人", "上市许可持有人", "企业名称"),
            first_published_date=item["published_date"] if isinstance(item["published_date"], date) else None,
            last_updated_date=item["published_date"] if isinstance(item["published_date"], date) else None,
            detail_url=detail_url,
            raw_hash=self.hash_payload(detail_html),
        )

    def _map_entry(
        self,
        item: dict[str, str | date],
        detail: dict[str, object],
        entry: dict[str, str],
        detail_html: str,
    ) -> NormalizedRecord:
        detail_url = str(item["detail_url"])
        page_title = str(detail.get("title") or item["title"])
        drug = entry.get("药品名称")
        sponsor = entry.get("申请人")
        approval_number = entry.get("批准文号")
        acceptance_number = entry.get("受理号")
        approval_date = self._clean_text(entry.get("批准日期"))
        title = f"{page_title} - {drug}" if drug else page_title
        summary_parts = [page_title]
        if acceptance_number:
            summary_parts.append(f"受理号: {acceptance_number}")
        if approval_number:
            summary_parts.append(f"批准文号: {approval_number}")
        if approval_date:
            summary_parts.append(f"批准日期: {approval_date}")

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=f"{self._detail_slug(detail_url)}:{acceptance_number or approval_number or drug or 'entry'}",
            registry_number=approval_number,
            disclosure_number=acceptance_number,
            title=title,
            drug=drug,
            indication=None,
            protocol_summary=" | ".join(summary_parts),
            sponsor=sponsor,
            first_published_date=item["published_date"] if isinstance(item["published_date"], date) else None,
            last_updated_date=item["published_date"] if isinstance(item["published_date"], date) else None,
            detail_url=detail_url,
            raw_hash=self.hash_payload(
                {
                    "detail_html": detail_html,
                    "entry": entry,
                }
            ),
        )

    def _extract_date(self, text: str) -> date | None:
        for pattern in DATE_PATTERNS:
            match = pattern.search(text)
            if match is None:
                continue
            year, month, day = match.groups()
            return date(int(year), int(month), int(day))
        return None

    def _extract_entries(self, soup: BeautifulSoup) -> list[dict[str, str]]:
        best_table = None
        best_score = 0
        for table in soup.select("table"):
            rows = table.select("tr")
            max_cells = max((len(row.find_all(["th", "td"])) for row in rows), default=0)
            score = len(rows) * max_cells
            if score > best_score:
                best_score = score
                best_table = table

        if best_table is None:
            return []

        rows = best_table.select("tr")
        if not rows:
            return []

        headers = [
            self._clean_text(cell.get_text(" ", strip=True))
            for cell in rows[0].find_all(["th", "td"])
        ]
        normalized_headers = [header for header in headers if header]
        if not normalized_headers or "受理号" not in normalized_headers or "药品名称" not in normalized_headers:
            return []

        entries: list[dict[str, str]] = []
        header_count = len(headers)
        for row in rows[1:]:
            cells = [
                self._clean_text(cell.get_text(" ", strip=True))
                for cell in row.find_all(["th", "td"])
            ]
            if len(cells) != header_count:
                continue
            record = {
                header: value
                for header, value in zip(headers, cells)
                if header and value
            }
            if "受理号" not in record and "批准文号" not in record:
                continue
            entries.append(record)

        return entries

    def _detail_slug(self, detail_url: str) -> str:
        return Path(urlparse(detail_url).path).name

    def _pick_field(self, fields: dict[str, str], *names: str) -> str | None:
        for name in names:
            value = fields.get(name)
            if value:
                return value
        return None

    def _clean_text(self, value: str | None) -> str | None:
        if not value:
            return None
        cleaned = " ".join(value.replace("\xa0", " ").split())
        return cleaned or None

    def _clean_multiline_text(self, value: str | None) -> str | None:
        if not value:
            return None
        lines = [self._clean_text(line) for line in value.splitlines()]
        cleaned_lines = [line for line in lines if line]
        return "\n".join(cleaned_lines) or None