from __future__ import annotations

import errno
from datetime import date
from pathlib import Path
import sys
from types import SimpleNamespace
from types import ModuleType

from clinical_monitor.config import Settings
from clinical_monitor.sources.chictr import ChiCTRSource


def test_parse_list_html_extracts_rows_and_total_pages() -> None:
    source = ChiCTRSource(Settings())
    html = """
    <html>
      <body>
        <div>首页&lt;12345678910&gt;尾页 共 18 页 每页 10 条 合计 180 条数据</div>
        <table>
          <tr>
            <th>历史版本</th><th>注册号</th><th>注册题目</th><th>研究类型</th><th>注册时间</th>
          </tr>
          <tr>
            <td><a href="historyversionpub.html?regno=ChiCTR2600000001">历史版本</a></td>
            <td>ChiCTR2600000001</td>
            <td>
              <a href="showproj.html?proj=123456">试验标题</a>
              <p>示例医院</p>
            </td>
            <td>干预性研究</td>
            <td>2026/05/11</td>
          </tr>
        </table>
      </body>
    </html>
    """

    rows, total_pages = source._parse_list_html(html)

    assert total_pages == 18
    assert rows == [
        {
            "project_id": "123456",
            "registry_number": "ChiCTR2600000001",
            "title": "试验标题",
            "sponsor": "示例医院",
            "study_type": "干预性研究",
            "registration_date": date(2026, 5, 11),
        }
    ]


def test_map_record_extracts_expected_fields() -> None:
    source = ChiCTRSource(Settings())
    row = {
        "project_id": "123456",
        "registry_number": "ChiCTR2600000001",
        "title": "示例药物治疗示例疾病的随机对照研究",
        "sponsor": "示例医院",
        "study_type": "干预性研究",
        "registration_date": date(2026, 5, 11),
    }
    detail_html = """
    <html>
      <body>
        <table>
          <tr><td>注册号：</td><td>ChiCTR2600000001</td></tr>
          <tr><td>最近更新日期：</td><td>2026-05-12</td></tr>
          <tr><td>注册时间：</td><td>2026-05-11</td></tr>
          <tr><td>注册题目：</td><td>示例药物治疗示例疾病的随机对照研究</td></tr>
          <tr><td>研究课题的正式科学名称：</td><td>示例药物治疗示例疾病的随机对照试验</td></tr>
          <tr><td>研究实施负责（组长）单位：</td><td>示例医院</td></tr>
          <tr><td>研究疾病：</td><td>示例疾病</td></tr>
          <tr><td>研究目的：</td><td>验证示例药物对示例疾病的疗效与安全性</td></tr>
          <tr><td>Study phase：</td><td>2</td></tr>
          <tr><td>干预措施：</td><td>干预措施： 示例药物 10mg 每日一次 干预措施代码：</td></tr>
          <tr><td>主要结局指标：</td><td>主要终点A</td></tr>
          <tr><td>次要结局指标：</td><td>次要终点B</td></tr>
        </table>
      </body>
    </html>
    """

    record = source._map_record(row, detail_html)

    assert record.source == "chictr"
    assert record.source_record_id == "ChiCTR2600000001"
    assert record.registry_number == "ChiCTR2600000001"
    assert record.title == "示例药物治疗示例疾病的随机对照研究"
    assert record.drug == "示例药物"
    assert record.indication == "示例疾病"
    assert record.protocol_summary == "验证示例药物对示例疾病的疗效与安全性"
    assert record.study_phase == "2"
    assert record.primary_endpoint == "主要终点A"
    assert record.secondary_endpoint == "次要终点B"
    assert record.sponsor == "示例医院"
    assert record.first_published_date == date(2026, 5, 11)
    assert record.last_updated_date == date(2026, 5, 12)
    assert record.detail_url == "https://www.chictr.org.cn/showproj.html?proj=123456"
    assert record.raw_hash


def test_fetch_html_uses_driver_navigation() -> None:
    source = ChiCTRSource(Settings())
    source._wait_for_page_ready = lambda current_driver: None  # type: ignore[method-assign]

    class _Driver:
        def __init__(self) -> None:
            self.called_urls = []
            self.page_source = ""
            self.title = "中国临床试验注册中心"

        def get(self, url: str):
            self.called_urls.append(url)
            self.page_source = "<html>showproj.html?proj=123456</html>"

    driver = _Driver()

    html = source._fetch_list_html(driver, 3)

    assert html == "<html>showproj.html?proj=123456</html>"
    assert driver.called_urls == ["https://www.chictr.org.cn/searchproj.html?page=3"]


def test_fetch_list_html_reuses_open_first_page() -> None:
    source = ChiCTRSource(Settings())

    class _Driver:
        def __init__(self) -> None:
            self.get_called = False
            self.page_source = "<html>showproj.html?proj=123456</html>"

        def get(self, url: str):
            self.get_called = True

    driver = _Driver()

    html = source._fetch_list_html(driver, 1)

    assert html == "<html>showproj.html?proj=123456</html>"
    assert driver.get_called is False


def test_fetch_list_html_refetches_first_page_when_initial_html_has_no_results_marker() -> None:
    source = ChiCTRSource(Settings())
    source._wait_for_page_ready = lambda current_driver: None  # type: ignore[method-assign]

    class _Driver:
        def __init__(self) -> None:
            self.called_urls = []
            self.page_source = "<html><body>temporary landing page</body></html>"
            self.title = "中国临床试验注册中心"

        def get(self, url: str):
            self.called_urls.append(url)
            self.page_source = "<html>showproj.html?proj=123456</html>"

    driver = _Driver()

    html = source._fetch_list_html(driver, 1)

    assert html == "<html>showproj.html?proj=123456</html>"
    assert driver.called_urls == ["https://www.chictr.org.cn/searchproj.html"]


def test_fetch_html_retries_after_405() -> None:
    source = ChiCTRSource(Settings())
    refresh_calls = []
    wait_calls = []

    class _Driver:
        def __init__(self) -> None:
            self.calls = 0
            self.title = "中国临床试验注册中心"
            self.page_source = ""

        def get(self, url: str):
            self.calls += 1
            if self.calls == 1:
                self.page_source = "<html><title>405</title>您的访问被阻断</html>"
                return
            self.page_source = "<html>showproj.html?proj=123456</html>"

    driver = _Driver()

    source._refresh_session = lambda current_driver: refresh_calls.append(current_driver)  # type: ignore[method-assign]
    source._wait_for_page_ready = lambda current_driver: wait_calls.append(current_driver)  # type: ignore[method-assign]

    html = source._fetch_html(driver, "https://www.chictr.org.cn/searchproj.html?page=2", expected_text="showproj.html?proj=")

    assert html == "<html>showproj.html?proj=123456</html>"
    assert len(refresh_calls) == 1
    assert len(wait_calls) == 2


def test_fetch_html_records_failure_context_when_expected_marker_missing() -> None:
    source = ChiCTRSource(Settings())
    source._wait_for_page_ready = lambda current_driver: None  # type: ignore[method-assign]

    class _Driver:
        def __init__(self) -> None:
            self.title = "中国临床试验注册中心"
            self.page_source = ""

        def get(self, url: str):
            self.page_source = "<html><body>temporary landing page without result markers</body></html>"

    driver = _Driver()

    try:
        source._fetch_html(
            driver,
            "https://www.chictr.org.cn/searchproj.html",
            expected_text="showproj.html?proj=",
        )
    except RuntimeError as exc:
        assert str(exc) == "ChiCTR page did not contain expected marker: https://www.chictr.org.cn/searchproj.html"
    else:
        raise AssertionError("Expected RuntimeError for missing expected marker")

    failure_context = source.get_failure_context()
    assert failure_context["stage"] == "page_validation"
    assert failure_context["url"] == "https://www.chictr.org.cn/searchproj.html"
    assert failure_context["expected_text"] == "showproj.html?proj="
    assert failure_context["page_title"] == "中国临床试验注册中心"
    assert failure_context["is_blocked_html"] is False
    assert "temporary landing page without result markers" in failure_context["html_snippet"]


def test_fetch_html_retries_after_waf_validation_page() -> None:
    source = ChiCTRSource(Settings())
    refresh_calls = []
    wait_calls = []

    class _Driver:
        def __init__(self) -> None:
            self.calls = 0
            self.title = "滑动验证页面"
            self.page_source = ""

        def get(self, url: str):
            self.calls += 1
            if self.calls == 1:
                self.page_source = "<html><head><meta name=\"aliyun_waf_aa\" content=\"x\"></head><body>blocked</body></html>"
                return
            self.title = "中国临床试验注册中心"
            self.page_source = "<html>showproj.html?proj=123456</html>"

    driver = _Driver()

    source._refresh_session = lambda current_driver: refresh_calls.append(current_driver)  # type: ignore[method-assign]
    source._wait_for_page_ready = lambda current_driver: wait_calls.append(current_driver)  # type: ignore[method-assign]

    html = source._fetch_html(
        driver,
        "https://www.chictr.org.cn/searchproj.html",
        expected_text="showproj.html?proj=",
    )

    assert html == "<html>showproj.html?proj=123456</html>"
    assert len(refresh_calls) == 1
    assert len(wait_calls) == 2


def test_refresh_session_primes_base_url_before_home() -> None:
    source = ChiCTRSource(Settings())
    wait_calls = []

    class _Driver:
        def __init__(self) -> None:
            self.called_urls = []

        def get(self, url: str):
            self.called_urls.append(url)

    driver = _Driver()
    source._wait_for_page_ready = lambda current_driver: wait_calls.append(current_driver)  # type: ignore[method-assign]

    source._refresh_session(driver)

    assert driver.called_urls == [
        "https://www.chictr.org.cn",
        "https://www.chictr.org.cn/searchproj.html",
    ]
    assert wait_calls == [driver, driver]


def test_create_driver_retries_after_file_exists_error() -> None:
    source = ChiCTRSource(Settings())
    cleanup_calls = []
    clear_calls = []

    class FakeSessionNotCreatedException(Exception):
        pass

    class _UC:
        class ChromeOptions:
            def __init__(self) -> None:
                self.arguments = []

            def add_argument(self, argument: str) -> None:
                self.arguments.append(argument)

    attempts = {"count": 0}

    def _fake_create_driver(uc, browser_executable_path, version_main, profile_dir):
        attempts["count"] += 1
        if attempts["count"] == 1:
            exc = FileExistsError(errno.EEXIST, "当文件已存在时，无法创建该文件。")
            exc.filename = str(Path.home() / "AppData" / "Roaming" / "undetected_chromedriver" / "undetected" / "chromedriver-win32" / "chromedriver.exe")
            exc.filename2 = str(Path.home() / "AppData" / "Roaming" / "undetected_chromedriver" / "undetected_chromedriver.exe")
            raise exc
        return object()

    source._create_driver = _fake_create_driver  # type: ignore[method-assign]
    source._cleanup_failed_driver_attempt = lambda profile_dir: cleanup_calls.append(profile_dir)  # type: ignore[method-assign]
    source._clear_driver_conflict_artifacts = lambda exc: clear_calls.append(exc)  # type: ignore[method-assign]

    driver = source._create_driver_with_retries(
        _UC,
        None,
        None,
        Path("profile-dir"),
        FakeSessionNotCreatedException,
    )

    assert driver is not None
    assert attempts["count"] == 2
    assert len(cleanup_calls) == 1
    assert len(clear_calls) == 1


def test_extract_browser_major_version_from_error_reads_current_browser_version() -> None:
    source = ChiCTRSource(Settings())

    version = source._extract_browser_major_version_from_error(
        "This version of ChromeDriver only supports Chrome version 150\n"
        "Current browser version is 148.0.7778.96"
    )

    assert version == 148


def test_resolve_fallback_browser_major_version_prefers_error_version() -> None:
    source = ChiCTRSource(Settings())

    fallback_version = source._resolve_fallback_browser_major_version(
        "Current browser version is 148.0.7778.96",
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        150,
    )

    assert fallback_version == 148


def test_create_driver_retries_with_browser_version_fallback() -> None:
    source = ChiCTRSource(Settings())
    attempts = []

    class FakeSessionNotCreatedException(Exception):
        pass

    def _fake_create_driver(uc, browser_executable_path, version_main, profile_dir):
        attempts.append(version_main)
        if len(attempts) == 1:
            raise FakeSessionNotCreatedException(
                "This version of ChromeDriver only supports Chrome version 150\n"
                "Current browser version is 148.0.7778.96"
            )
        return SimpleNamespace()

    cleanup_calls = []
    source._create_driver = _fake_create_driver  # type: ignore[method-assign]
    source._cleanup_failed_driver_attempt = lambda profile_dir: cleanup_calls.append(profile_dir)  # type: ignore[method-assign]

    driver = source._create_driver_with_retries(
        uc=object(),
        browser_executable_path=Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        version_main=150,
        profile_dir=Path("profile-dir"),
        session_not_created_exception=FakeSessionNotCreatedException,
    )

    assert driver is not None
    assert attempts == [150, 148]
    assert len(cleanup_calls) == 1


def test_open_driver_uses_shared_uc_create_lock(monkeypatch) -> None:
    source = ChiCTRSource(Settings())
    events = []

    class _FakeLock:
        def __enter__(self):
            events.append("lock-enter")
            return self

        def __exit__(self, exc_type, exc, tb):
            events.append("lock-exit")
            return False

    class _FakeChromeOptions:
        def add_argument(self, argument: str) -> None:
            return None

    fake_uc = ModuleType("undetected_chromedriver")
    fake_uc.ChromeOptions = _FakeChromeOptions

    fake_selenium = ModuleType("selenium")
    fake_selenium_common = ModuleType("selenium.common")
    fake_selenium_exceptions = ModuleType("selenium.common.exceptions")

    class FakeSessionNotCreatedException(Exception):
        pass

    fake_selenium_exceptions.SessionNotCreatedException = FakeSessionNotCreatedException

    monkeypatch.setitem(sys.modules, "undetected_chromedriver", fake_uc)
    monkeypatch.setitem(sys.modules, "selenium", fake_selenium)
    monkeypatch.setitem(sys.modules, "selenium.common", fake_selenium_common)
    monkeypatch.setitem(sys.modules, "selenium.common.exceptions", fake_selenium_exceptions)
    monkeypatch.setattr("clinical_monitor.sources.chictr.UC_DRIVER_CREATE_LOCK", _FakeLock())
    monkeypatch.setattr(source, "_resolve_browser_major_version", lambda executable_path: None)

    def _fake_create_driver_with_retries(uc, browser_executable_path, version_main, profile_dir, session_exc):
        events.append("create-driver")
        return SimpleNamespace(
            service=SimpleNamespace(stop=lambda: events.append("service-stop")),
            quit=lambda: events.append("driver-quit"),
        )

    monkeypatch.setattr(source, "_create_driver_with_retries", _fake_create_driver_with_retries)
    monkeypatch.setattr(source, "_refresh_session", lambda driver: events.append("refresh-session"))

    with source._open_driver():
        events.append("yielded")

    assert events[:4] == ["lock-enter", "create-driver", "lock-exit", "refresh-session"]
    assert "yielded" in events


def test_fetch_records_reports_fetch_metrics() -> None:
    source = ChiCTRSource(
        Settings(
            capture_start_date=date(2026, 5, 11),
            capture_end_date=date(2026, 5, 11),
        )
    )
    row = {
        "project_id": "123456",
        "registry_number": "ChiCTR2600000001",
        "title": "示例药物治疗示例疾病的随机对照研究",
        "sponsor": "示例医院",
        "study_type": "干预性研究",
        "registration_date": date(2026, 5, 11),
    }
    detail_html = """
    <html>
      <body>
        <table>
          <tr><td>注册号：</td><td>ChiCTR2600000001</td></tr>
          <tr><td>最近更新日期：</td><td>2026-05-12</td></tr>
          <tr><td>注册时间：</td><td>2026-05-11</td></tr>
          <tr><td>注册题目：</td><td>示例药物治疗示例疾病的随机对照研究</td></tr>
          <tr><td>研究目的：</td><td>验证示例药物对示例疾病的疗效与安全性</td></tr>
          <tr><td>主要结局指标：</td><td>主要终点A</td></tr>
          <tr><td>次要结局指标：</td><td>次要终点B</td></tr>
        </table>
      </body>
    </html>
    """

    class _Driver:
        page_source = "<html>showproj.html?proj=123456</html>"

    class _DriverSession:
        def __enter__(self):
            return _Driver()

        def __exit__(self, exc_type, exc, tb):
            return False

    source._open_driver = lambda: _DriverSession()  # type: ignore[method-assign]
    source._fetch_list_html = lambda driver, current_page: "<html>list</html>"  # type: ignore[method-assign]
    source._parse_list_html = lambda html: ([row], 1)  # type: ignore[method-assign]
    source._fetch_detail_html = lambda driver, project_id: detail_html  # type: ignore[method-assign]
    source.throttle = lambda: None  # type: ignore[method-assign]

    records = list(source.fetch_records())
    metrics = source.get_fetch_metrics()

    assert len(records) == 1
    assert metrics["pages_scanned"] == 1
    assert metrics["detail_pages"] == 1
    assert metrics["yielded_records"] == 1
    assert metrics["after_window_skips"] == 0
    assert metrics["before_window_skips"] == 0
    assert metrics["list_request_seconds"] >= 0.0
    assert metrics["list_parse_seconds"] >= 0.0
    assert metrics["detail_request_seconds"] >= 0.0
    assert metrics["map_record_seconds"] >= 0.0
    assert metrics["throttle_seconds"] >= 0.0
