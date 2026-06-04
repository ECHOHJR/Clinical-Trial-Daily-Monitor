from __future__ import annotations

from datetime import date
from pathlib import Path
import subprocess
from urllib.error import URLError
from types import SimpleNamespace

import pytest

import clinical_monitor.sources.nmpa_approval as nmpa_approval_module
from clinical_monitor.config import Settings
from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.nmpa_approval import NMPAApprovalSource


def test_parse_list_items_extracts_only_approval_entries_with_dates() -> None:
    source = NMPAApprovalSource(Settings())
    html = """
    <html>
      <body>
        <a href="/zwfw/sdxx/sdxxyp/yppjfb/20260511100927117.html">
          2026年05月11日药品批准证明文件送达信息 (2026-05-11)
        </a>
        <a href="/zwfw/sdxx/sdxxyp/yppjfb/20260509100927117.html">
          2026年05月09日药品通知件送达信息 (2026-05-09)
        </a>
        <a href="/zwfw/zwfwpjfbzs/pjfbzsyp/index.html">药品批准发布</a>
      </body>
    </html>
    """

    items = source._parse_list_items(html)

    assert items == [
        {
            "title": "2026年05月11日药品批准证明文件送达信息 (2026-05-11)",
            "published_date": date(2026, 5, 11),
            "detail_url": "https://www.nmpa.gov.cn/zwfw/sdxx/sdxxyp/yppjfb/20260511100927117.html",
            "detail_slug": "20260511100927117.html",
        }
    ]


def test_parse_detail_html_extracts_fields_body_text_and_entries() -> None:
    source = NMPAApprovalSource(Settings())
    html = """
    <html>
      <body>
        <h1>2026年05月11日药品批准证明文件送达信息</h1>
        <div class="article-content">
          <p>国家药品监督管理局政务服务门户发布的药品批准送达信息。</p>
          <p>请相关企业及时查收批准文件。</p>
        </div>
        <table>
          <tr><td>序号</td><td>受理号</td><td>药品名称</td><td>申请人</td><td>批准文号</td><td>批准日期</td></tr>
          <tr><td>1</td><td>CYHB2500001</td><td>示例药品</td><td>示例企业</td><td>国药准字H20260001</td><td>2026年05月08日</td></tr>
        </table>
        <table>
          <tr><td>药品名称</td><td>示例药品</td><td>上市许可持有人</td><td>示例企业</td></tr>
          <tr><td>适应症</td><td>示例适应症</td></tr>
        </table>
      </body>
    </html>
    """

    detail = source._parse_detail_html(html)

    assert detail["title"] == "2026年05月11日药品批准证明文件送达信息"
    assert detail["fields"] == {
        "药品名称": "示例药品",
        "上市许可持有人": "示例企业",
        "适应症": "示例适应症",
    }
    assert detail["entries"] == [
        {
            "序号": "1",
            "受理号": "CYHB2500001",
            "药品名称": "示例药品",
            "申请人": "示例企业",
            "批准文号": "国药准字H20260001",
            "批准日期": "2026年05月08日",
        }
    ]
    assert detail["content_text"] == (
        "国家药品监督管理局政务服务门户发布的药品批准送达信息。\n"
        "请相关企业及时查收批准文件。"
    )


def test_map_item_uses_detail_fields() -> None:
    source = NMPAApprovalSource(Settings())
    item = {
        "title": "2026年05月11日药品批准证明文件送达信息 (2026-05-11)",
        "published_date": date(2026, 5, 11),
        "detail_url": "https://www.nmpa.gov.cn/zwfw/sdxx/sdxxyp/yppjfb/20260511100927117.html",
        "detail_slug": "20260511100927117.html",
    }
    detail = {
        "title": "2026年05月11日药品批准证明文件送达信息",
        "fields": {
            "药品名称": "示例药品",
            "上市许可持有人": "示例企业",
            "适应症": "示例适应症",
        },
        "content_text": "正文摘要",
        "entries": [],
    }

    record = source._map_item(item, detail, "<html>detail</html>")

    assert record.source == "nmpa_approval"
    assert record.source_record_id == "20260511100927117.html"
    assert record.title == "2026年05月11日药品批准证明文件送达信息"
    assert record.drug == "示例药品"
    assert record.sponsor == "示例企业"
    assert record.indication == "示例适应症"
    assert record.protocol_summary == "正文摘要"
    assert record.first_published_date == date(2026, 5, 11)
    assert record.detail_url == item["detail_url"]
    assert record.raw_hash


def test_map_entry_uses_approval_table_row() -> None:
    source = NMPAApprovalSource(Settings())
    item = {
        "title": "2026年05月11日药品批准证明文件送达信息 (2026-05-11)",
        "published_date": date(2026, 5, 11),
        "detail_url": "https://www.nmpa.gov.cn/zwfw/sdxx/sdxxyp/yppjfb/20260511100927117.html",
        "detail_slug": "20260511100927117.html",
    }
    detail = {
        "title": "2026年05月11日药品批准证明文件送达信息",
        "fields": {},
        "content_text": "正文摘要",
        "entries": [],
    }
    entry = {
        "受理号": "CYHB2500001",
        "药品名称": "示例药品",
        "申请人": "示例企业",
        "批准文号": "国药准字H20260001",
        "批准日期": "2026年05月08日",
    }

    record = source._map_entry(item, detail, entry, "<html>detail</html>")

    assert record.source == "nmpa_approval"
    assert record.source_record_id == "20260511100927117.html:CYHB2500001"
    assert record.registry_number == "国药准字H20260001"
    assert record.disclosure_number == "CYHB2500001"
    assert record.title == "2026年05月11日药品批准证明文件送达信息 - 示例药品"
    assert record.drug == "示例药品"
    assert record.sponsor == "示例企业"
    assert record.protocol_summary == (
        "2026年05月11日药品批准证明文件送达信息 | 受理号: CYHB2500001 | 批准文号: 国药准字H20260001 | 批准日期: 2026年05月08日"
    )
    assert record.first_published_date == date(2026, 5, 11)
    assert record.detail_url == item["detail_url"]
    assert record.raw_hash


def test_extract_browser_major_version_from_error_reads_current_browser_version() -> None:
    source = NMPAApprovalSource(Settings())

    version = source._extract_browser_major_version_from_error(
        "This version of ChromeDriver only supports Chrome version 148\n"
        "Current browser version is 147.0.7727.138"
    )

    assert version == 147


def test_resolve_fallback_browser_major_version_uses_detected_browser_version_when_error_has_no_version(monkeypatch) -> None:
    source = NMPAApprovalSource(Settings(nmpa_browser_version_main=148))
    monkeypatch.setattr(source, "_detect_browser_major_version", lambda executable_path: 147)

    fallback_version = source._resolve_fallback_browser_major_version(
        "session not created",
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        148,
    )

    assert fallback_version == 147


def test_resolve_fallback_browser_major_version_prefers_error_version_over_requested(monkeypatch) -> None:
    source = NMPAApprovalSource(Settings(nmpa_browser_version_main=148))
    monkeypatch.setattr(source, "_detect_browser_major_version", lambda executable_path: 146)

    fallback_version = source._resolve_fallback_browser_major_version(
        "Current browser version is 147.0.7727.138",
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        148,
    )

    assert fallback_version == 147


def test_resolve_fallback_browser_major_version_caches_detected_value_from_error() -> None:
    source = NMPAApprovalSource(Settings())
    browser_path = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
    nmpa_approval_module._NMPA_BROWSER_VERSION_CACHE.clear()

    fallback_version = source._resolve_fallback_browser_major_version(
        "Current browser version is 148.0.7778.181",
        browser_path,
        149,
    )

    assert fallback_version == 148
    assert nmpa_approval_module._NMPA_BROWSER_VERSION_CACHE[str(browser_path).lower()] == 148


def test_create_driver_uses_version_specific_driver_binary(monkeypatch, tmp_path) -> None:
    source = NMPAApprovalSource(Settings())
    captured_kwargs: dict[str, object] = {}

    class FakeChromeOptions:
        def __init__(self) -> None:
            self.arguments: list[str] = []

        def add_argument(self, argument: str) -> None:
            self.arguments.append(argument)

    class FakeUC:
        ChromeOptions = FakeChromeOptions

        @staticmethod
        def Chrome(**kwargs):
            captured_kwargs.update(kwargs)
            return object()

    source._create_driver(
        FakeUC,
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        147,
        tmp_path / "profile",
    )

    assert captured_kwargs["version_main"] == 147
    assert captured_kwargs["use_subprocess"] is False
    assert captured_kwargs["patcher_force_close"] is False
    assert Path(str(captured_kwargs["browser_executable_path"])) == Path(
        "C:/Program Files/Google/Chrome/Application/chrome.exe"
    )
    option_arguments = captured_kwargs["options"].arguments
    assert "--disable-background-networking" in option_arguments
    assert "--disable-component-update" in option_arguments
    assert "--disable-extensions" in option_arguments
    assert "--disable-sync" in option_arguments
    assert "--metrics-recording-only" in option_arguments


def test_resolve_browser_major_version_caches_detected_version(monkeypatch) -> None:
    source = NMPAApprovalSource(Settings())
    browser_path = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
    detect_calls: list[Path] = []
    nmpa_approval_module._NMPA_BROWSER_VERSION_CACHE.clear()

    def _fake_resolve_from_binary(executable_path: Path) -> int | None:
        detect_calls.append(executable_path)
        return 148

    monkeypatch.setattr(source, "_resolve_browser_major_version_from_binary", _fake_resolve_from_binary)

    first = source._resolve_browser_major_version(browser_path)
    second = source._resolve_browser_major_version(browser_path)

    assert first == 148
    assert second == 148
    assert detect_calls == [browser_path]


def test_resolve_browser_major_version_from_binary_prefers_windows_metadata(monkeypatch) -> None:
    source = NMPAApprovalSource(Settings())
    browser_path = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")

    monkeypatch.setattr(
        "clinical_monitor.sources.nmpa_approval.platform.system",
        lambda: "Windows",
    )
    monkeypatch.setattr(
        source,
        "_resolve_browser_major_version_from_windows_metadata",
        lambda executable_path: 148,
    )

    def _raise_if_called(*args, **kwargs):
        raise AssertionError("subprocess detection should not run when Windows metadata is available")

    monkeypatch.setattr("clinical_monitor.sources.nmpa_approval.subprocess.run", _raise_if_called)

    detected = source._resolve_browser_major_version_from_binary(browser_path)

    assert detected == 148


def test_create_driver_with_retries_recovers_from_file_exists_conflict(monkeypatch, tmp_path) -> None:
    source = NMPAApprovalSource(Settings())
    source_dir = tmp_path / "undetected" / "chromedriver-win32"
    source_dir.mkdir(parents=True)
    source_binary = source_dir / "chromedriver.exe"
    source_binary.write_text("binary", encoding="utf-8")
    target_path = tmp_path / "undetected" / "undetected_chromedriver.exe"
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text("stale", encoding="utf-8")
    create_calls: list[int | None] = []

    class FakeUC:
        class ChromeOptions:
            def add_argument(self, argument: str) -> None:
                return None

    class FakeSessionNotCreated(Exception):
        pass

    def _fake_create_driver(uc, browser_executable_path, version_main, profile_dir):
        create_calls.append(version_main)
        if len(create_calls) == 1:
            raise FileExistsError(183, "already exists", str(source_binary), str(target_path))
        return object()

    sleep_calls: list[float] = []
    cleanup_calls: list[Path] = []
    monkeypatch.setattr(source, "_create_driver", _fake_create_driver)
    monkeypatch.setattr(source, "_cleanup_failed_driver_attempt", lambda profile_dir, attempt, exc: cleanup_calls.append(profile_dir))
    monkeypatch.setattr("clinical_monitor.sources.nmpa_approval.time.sleep", lambda seconds: sleep_calls.append(seconds))

    driver = source._create_driver_with_retries(
        FakeUC,
        None,
        147,
        tmp_path / "profile",
        FakeSessionNotCreated,
    )

    assert driver is not None
    assert create_calls == [147, 147]
    assert cleanup_calls == [tmp_path / "profile"]
    assert sleep_calls == [1.0]
    assert not target_path.exists()
    metrics = source.get_fetch_metrics()
    assert metrics["driver_create_seconds"] >= 0.0
    assert metrics["driver_retry_wait_seconds"] >= 0.0


def test_create_driver_with_retries_recovers_from_transient_chrome_not_reachable(monkeypatch, tmp_path) -> None:
    source = NMPAApprovalSource(Settings())
    create_calls: list[int | None] = []

    class FakeUC:
        class ChromeOptions:
            def add_argument(self, argument: str) -> None:
                return None

    class FakeSessionNotCreated(Exception):
        pass

    def _fake_create_driver(uc, browser_executable_path, version_main, profile_dir):
        create_calls.append(version_main)
        if len(create_calls) == 1:
            raise FakeSessionNotCreated(
                "Message: session not created: cannot connect to chrome at 127.0.0.1:65119\n"
                "from chrome not reachable"
            )
        return object()

    sleep_calls: list[float] = []
    cleanup_calls: list[Path] = []
    monkeypatch.setattr(source, "_create_driver", _fake_create_driver)
    monkeypatch.setattr(source, "_cleanup_failed_driver_attempt", lambda profile_dir, attempt, exc: cleanup_calls.append(profile_dir))
    monkeypatch.setattr("clinical_monitor.sources.nmpa_approval.time.sleep", lambda seconds: sleep_calls.append(seconds))

    driver = source._create_driver_with_retries(
        FakeUC,
        None,
        147,
        tmp_path / "profile",
        FakeSessionNotCreated,
    )

    assert driver is not None
    assert create_calls == [147, 147]
    assert cleanup_calls == [tmp_path / "profile"]
    assert sleep_calls == [1.0]


def test_create_driver_with_retries_recovers_from_transient_urlopen_reset(monkeypatch, tmp_path) -> None:
    source = NMPAApprovalSource(Settings())
    create_calls: list[int | None] = []

    class FakeUC:
        class ChromeOptions:
            def add_argument(self, argument: str) -> None:
                return None

    class FakeSessionNotCreated(Exception):
        pass

    def _fake_create_driver(uc, browser_executable_path, version_main, profile_dir):
        create_calls.append(version_main)
        if len(create_calls) == 1:
            raise URLError("[WinError 10054] 远程主机强迫关闭了一个现有的连接。")
        return object()

    sleep_calls: list[float] = []
    cleanup_calls: list[Path] = []
    monkeypatch.setattr(source, "_create_driver", _fake_create_driver)
    monkeypatch.setattr(source, "_cleanup_failed_driver_attempt", lambda profile_dir, attempt, exc: cleanup_calls.append(profile_dir))
    monkeypatch.setattr("clinical_monitor.sources.nmpa_approval.time.sleep", lambda seconds: sleep_calls.append(seconds))

    driver = source._create_driver_with_retries(
        FakeUC,
        None,
        147,
        tmp_path / "profile",
        FakeSessionNotCreated,
    )

    assert driver is not None
    assert create_calls == [147, 147]
    assert cleanup_calls == [tmp_path / "profile"]
    assert sleep_calls == [1.0]
    metrics = source.get_fetch_metrics()
    assert metrics["driver_create_seconds"] >= 0.0
    assert metrics["driver_retry_wait_seconds"] >= 0.0


def test_wait_for_page_ready_returns_early_when_document_complete(monkeypatch) -> None:
    source = NMPAApprovalSource(Settings(nmpa_page_wait_seconds=2.0))
    sleep_calls: list[float] = []

    class _Driver:
        def execute_script(self, script: str):
            return "complete"

    monkeypatch.setattr("clinical_monitor.sources.nmpa_approval.time.sleep", lambda seconds: sleep_calls.append(seconds))

    source._wait_for_page_ready(_Driver())

    assert sleep_calls == []


def test_load_page_html_calls_wait_for_page_ready(monkeypatch) -> None:
    source = NMPAApprovalSource(Settings())
    wait_calls: list[object] = []

    class _Driver:
        def __init__(self) -> None:
            self.page_source = "<html><body>ok</body></html>"
            self.urls: list[str] = []

        def get(self, url: str) -> None:
            self.urls.append(url)

    driver = _Driver()
    monkeypatch.setattr(source, "_wait_for_page_ready", lambda current_driver: wait_calls.append(current_driver))

    html = source._load_page_html(driver, "https://example.test/page")

    assert driver.urls == ["https://example.test/page"]
    assert wait_calls == [driver]
    assert html == "<html><body>ok</body></html>"


def test_close_driver_windows_closes_each_automation_window() -> None:
    source = NMPAApprovalSource(Settings())
    closed_handles: list[str] = []
    switched_handles: list[str] = []

    class _SwitchTo:
        def window(self, handle: str) -> None:
            switched_handles.append(handle)

    class _Driver:
        def __init__(self) -> None:
            self.window_handles = ["main", "popup", "challenge"]
            self.switch_to = _SwitchTo()

        def close(self) -> None:
            closed_handles.append(switched_handles[-1])

    source._close_driver_windows(_Driver())

    assert switched_handles == ["challenge", "popup", "main"]
    assert closed_handles == ["challenge", "popup", "main"]


def test_cleanup_successful_driver_session_rechecks_profile_processes(monkeypatch, tmp_path) -> None:
    source = NMPAApprovalSource(Settings())
    cleanup_calls: list[tuple[Path, int | None]] = []
    closed_windows: list[str] = []
    quit_calls: list[str] = []
    stop_calls: list[str] = []

    class _Service:
        class process:
            pid = 8765

        def stop(self) -> None:
            stop_calls.append("stop")

    class _Driver:
        browser_pid = 4321
        service = _Service()

        def quit(self) -> None:
            quit_calls.append("quit")

    monkeypatch.setattr(source, "_close_driver_windows", lambda driver: closed_windows.append("closed"))
    monkeypatch.setattr(
        source,
        "_cleanup_browser_processes",
        lambda profile_dir, browser_pid: cleanup_calls.append((profile_dir, browser_pid)),
    )

    source._cleanup_successful_driver_session(_Driver(), tmp_path / "profile")

    assert closed_windows == ["closed"]
    assert quit_calls == ["quit"]
    assert stop_calls == ["stop"]
    assert cleanup_calls == [
        (tmp_path / "profile", 4321),
        (tmp_path / "profile", 8765),
        (tmp_path / "profile", None),
    ]


def test_list_browser_process_pids_windows_parses_multiple_ids(monkeypatch, tmp_path) -> None:
    source = NMPAApprovalSource(Settings())

    def _fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, stdout=b"[4321,8765]", stderr=b"")

    monkeypatch.setattr("clinical_monitor.sources.nmpa_approval.subprocess.run", _fake_run)

    pids = source._list_browser_process_pids_windows(tmp_path / "profile")

    assert pids == [4321, 8765]


def test_cleanup_browser_processes_windows_kills_each_profile_process_tree(monkeypatch, tmp_path) -> None:
    source = NMPAApprovalSource(Settings())
    profile_dir = tmp_path / "profile"
    profile_dir.mkdir()
    killed_pids: list[int] = []

    monkeypatch.setattr(source, "_list_browser_process_pids_windows", lambda current_profile_dir: [111, 222, 333])
    monkeypatch.setattr(source, "_taskkill_process_tree_windows", lambda pid: killed_pids.append(pid))

    source._cleanup_browser_processes_windows(profile_dir, 111)

    assert killed_pids == [111, 222, 333]


def test_fetch_records_collects_fetch_metrics(monkeypatch) -> None:
    source = NMPAApprovalSource(
        Settings(capture_start_date=date(2026, 5, 11), capture_end_date=date(2026, 5, 11), request_delay=0)
    )

    class _DriverSession:
        def __enter__(self):
            source._add_fetch_seconds("open_driver_seconds", 0.02)
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    item = {
        "title": "2026年05月11日药品批准证明文件送达信息 (2026-05-11)",
        "published_date": date(2026, 5, 11),
        "detail_url": "https://www.nmpa.gov.cn/detail.html",
        "detail_slug": "detail.html",
    }
    detail = {
        "title": "详情标题",
        "fields": {"药品名称": "示例药品", "申请人": "示例企业"},
        "content_text": "正文摘要",
        "entries": [],
    }

    monkeypatch.setattr(source, "_open_driver", lambda: _DriverSession())
    monkeypatch.setattr(
        source,
        "_load_page_html",
        lambda driver, url: "<html>list</html>" if url.endswith("index.html") else "<html>detail</html>",
    )
    monkeypatch.setattr(source, "_parse_list_items", lambda html: [item])
    monkeypatch.setattr(source, "_parse_detail_html", lambda html: detail)
    monkeypatch.setattr(
        source,
        "_map_item",
        lambda item, detail, detail_html: NormalizedRecord(
            source="nmpa_approval",
            source_record_id="detail.html",
            title="详情标题",
            sponsor="示例企业",
            first_published_date=date(2026, 5, 11),
        ),
    )

    records = list(source.fetch_records())
    metrics = source.get_fetch_metrics()

    assert len(records) == 1
    assert metrics["open_driver_seconds"] >= 0.02
    assert metrics["driver_create_seconds"] >= 0.0
    assert metrics["driver_retry_wait_seconds"] >= 0.0
    assert metrics["cleanup_seconds"] >= 0.0
    assert metrics["list_page_seconds"] >= 0.0
    assert metrics["list_parse_seconds"] >= 0.0
    assert metrics["detail_page_seconds"] >= 0.0
    assert metrics["detail_parse_seconds"] >= 0.0
    assert metrics["map_record_seconds"] >= 0.0
    assert metrics["throttle_seconds"] >= 0.0
    assert metrics["list_items"] == 1
    assert metrics["detail_pages"] == 1
    assert metrics["detail_entries"] == 0
    assert metrics["yielded_records"] == 1
    assert metrics["after_window_skips"] == 0
    assert metrics["before_window_skips"] == 0



