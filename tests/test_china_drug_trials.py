from __future__ import annotations

from datetime import date

import pytest

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.config import Settings
from clinical_monitor.sources.china_drug_trials import ChinaDrugTrialsSource


def test_parse_list_html_extracts_rows_and_total_pages() -> None:
    source = ChinaDrugTrialsSource(Settings())
    html = """
    <html>
      <body>
        <table>
          <tr>
            <th>序号</th><th>登记号</th><th>试验状态</th><th>药物名称</th><th>适应症</th><th>试验通俗题目</th>
          </tr>
          <tr>
            <td>1</td>
            <td><a id="internal-a" name="1" href="javascript:void(0)">CTR20260001</a></td>
            <td>进行中</td>
            <td>Drug A</td>
            <td>Condition A</td>
            <td>Title A</td>
          </tr>
        </table>
        <ul class="pagination">
          <li class="active"><a href="#">1</a></li>
          <li><a href="#">2</a></li>
          <li><a href="#">5</a></li>
        </ul>
      </body>
    </html>
    """

    rows, total_pages = source._parse_list_html(html)

    assert total_pages == 5
    assert rows == [
        {
            "internal_id": "internal-a",
            "row_index": "1",
            "registry_number": "CTR20260001",
            "status": "进行中",
            "drug": "Drug A",
            "indication": "Condition A",
            "title": "Title A",
        }
    ]


def test_map_record_extracts_clean_fields_from_detail_html() -> None:
    source = ChinaDrugTrialsSource(Settings())
    row = {
        "internal_id": "internal-a",
        "row_index": "1",
        "registry_number": "CTR20260001",
        "status": "进行中",
        "drug": "Drug A",
        "indication": "Condition A",
        "title": "Fallback title",
    }
    detail_html = """
    <html>
      <body>
        <table>
          <tr><td>申请人联系人</td><td>李四</td><td>首次公示信息日期</td><td>2026-05-09</td></tr>
          <tr><td>申请人名称</td><td>Example Sponsor</td></tr>
          <tr><td>药物名称</td><td>Drug A Full</td></tr>
          <tr><td>适应症</td><td>Condition A Full</td></tr>
          <tr><td>试验专业题目</td><td>Professional title</td></tr>
          <tr><td>试验通俗题目</td><td>Public title</td></tr>
          <tr><td>试验分类</td><td>安全性和有效性</td><td>试验分期</td><td>III期</td><td>设计类型</td><td>平行分组</td></tr>
          <tr><td>主要终点指标及评价时间</td><td>ignore</td></tr>
          <tr><td>序号</td><td>指标</td><td>评价时间</td><td>终点指标选择</td></tr>
          <tr><td>1</td><td>Primary A</td><td>Day 1</td><td>有效性指标</td></tr>
          <tr><td>2</td><td>Primary B</td><td>Day 30</td><td>有效性指标</td></tr>
          <tr><td>次要终点指标及评价时间</td><td>ignore</td></tr>
          <tr><td>序号</td><td>指标</td><td>评价时间</td><td>终点指标选择</td></tr>
          <tr><td>1</td><td>Secondary A</td><td>Day 7</td><td>有效性指标</td></tr>
          <tr><td>1</td><td>姓名</td><td>王五</td><td>学位</td><td>博士</td><td>职称</td></tr>
        </table>
      </body>
    </html>
    """

    record = source._map_record(row, detail_html)

    assert record.source == "china_drug_trials"
    assert record.source_record_id == "CTR20260001"
    assert record.registry_number == "CTR20260001"
    assert record.title == "Public title"
    assert record.drug == "Drug A"
    assert record.indication == "Condition A Full"
    assert record.protocol_summary == "Professional title"
    assert record.study_phase == "III期"
    assert record.primary_endpoint == "Primary A (Day 1) | Primary B (Day 30)"
    assert record.secondary_endpoint == "Secondary A (Day 7)"
    assert record.sponsor == "Example Sponsor"
    assert record.first_published_date == date(2026, 5, 9)
    assert record.detail_url == (
      "https://www.chinadrugtrials.org.cn/clinicaltrials.searchlistdetail.dhtml"
      "?id=internal-a&ckm_index=1"
    )
    assert record.raw_hash


def test_map_record_falls_back_to_phase_in_summary_text() -> None:
        source = ChinaDrugTrialsSource(Settings())
        row = {
                "internal_id": "internal-phase",
                "row_index": "8",
                "registry_number": "CTR20261876",
                "status": "进行中",
                "drug": "Drug Phase",
                "indication": "晚期实体瘤",
                "title": "一项在晚期实体瘤患者中开展的Ⅰ/Ⅱ期研究",
        }
        detail_html = """
        <html>
            <body>
                <table>
                    <tr><td>首次公示信息日期</td><td>2026-05-13</td></tr>
                    <tr><td>申请人名称</td><td>示例医药有限公司</td></tr>
                    <tr><td>适应症</td><td>晚期实体瘤</td></tr>
                    <tr><td>试验专业题目</td><td>这是一项针对晚期实体瘤患者的Ⅰ/Ⅱ期研究</td></tr>
                    <tr><td>试验通俗题目</td><td>Ⅰ/Ⅱ期肿瘤研究</td></tr>
                </table>
            </body>
        </html>
        """

        record = source._map_record(row, detail_html)

        assert record.study_phase == "Ⅰ/Ⅱ期"


def test_extract_first_published_date_reads_date_without_full_parse() -> None:
        source = ChinaDrugTrialsSource(Settings())
        detail_html = """
        <html>
            <body>
                <table>
                    <tr><td>申请人联系人</td><td>李四</td><td>首次公示信息日期</td><td>2026-05-09</td></tr>
                </table>
            </body>
        </html>
        """

        assert source._extract_first_published_date(detail_html) == date(2026, 5, 9)


def test_post_html_uses_in_page_fetch() -> None:
    source = ChinaDrugTrialsSource(Settings())

    class _Page:
        def __init__(self) -> None:
            self.called_with = None

        def evaluate(self, script: str, args):
            self.called_with = (script, args)
            return {"ok": True, "status": 200, "body": "<html>ok</html>"}

    page = _Page()

    html = source._post_html(page, "https://example.test/list", {"currentpage": "1"})

    assert html == "<html>ok</html>"
    assert page.called_with is not None
    assert "credentials: 'include'" in page.called_with[0]
    assert page.called_with[1] == ["https://example.test/list", {"currentpage": "1"}]


def test_post_html_retries_when_challenge_page_is_returned() -> None:
    source = ChinaDrugTrialsSource(Settings())

    class _Page:
        def __init__(self) -> None:
            self.called_with = []
            self.goto_calls = []
            self.wait_calls = []
            self.responses = [
                {
                    "ok": True,
                    "status": 200,
                    "body": '<meta id="JLyKZlWgYjpTkAsEt9LnA" content="x"><meta id="9DhefwqGPrzGxEp9hPaoag" content="y">',
                },
                {"ok": True, "status": 200, "body": "<html>登记号 CTR20261891</html>"},
            ]

        def evaluate(self, script: str, args):
            self.called_with.append((script, args))
            return self.responses.pop(0)

        def goto(self, url: str, wait_until: str):
            self.goto_calls.append((url, wait_until))

        def wait_for_timeout(self, timeout_ms: int):
            self.wait_calls.append(timeout_ms)

    page = _Page()

    html = source._post_html(page, "https://example.test/detail", {"id": "abc"}, expected_text="登记号")

    assert html == "<html>登记号 CTR20261891</html>"
    assert len(page.called_with) == 2
    assert page.goto_calls == [("https://www.chinadrugtrials.org.cn/index.html", "load")]
    assert page.wait_calls == [1000]


def test_post_html_retries_when_server_returns_504() -> None:
    source = ChinaDrugTrialsSource(Settings())

    class _Page:
        def __init__(self) -> None:
            self.called_with = []
            self.goto_calls = []
            self.wait_calls = []
            self.responses = [
                {"ok": False, "status": 504, "body": "gateway timeout"},
                {"ok": True, "status": 200, "body": "<html>登记号 CTR20261891</html>"},
            ]

        def evaluate(self, script: str, args):
            self.called_with.append((script, args))
            return self.responses.pop(0)

        def goto(self, url: str, wait_until: str):
            self.goto_calls.append((url, wait_until))

        def wait_for_timeout(self, timeout_ms: int):
            self.wait_calls.append(timeout_ms)

    page = _Page()

    html = source._post_html(page, "https://example.test/detail", {"id": "abc"}, expected_text="登记号")

    assert html == "<html>登记号 CTR20261891</html>"
    assert len(page.called_with) == 2
    assert page.goto_calls == []
    assert page.wait_calls == [1000]


def test_post_html_retries_when_execution_context_is_destroyed() -> None:
    source = ChinaDrugTrialsSource(Settings())

    class _Page:
        def __init__(self) -> None:
            self.called_with = []
            self.goto_calls = []
            self.wait_calls = []
            self.responses = [
                RuntimeError("Page.evaluate: Execution context was destroyed, most likely because of a navigation"),
                {"ok": True, "status": 200, "body": "<html>登记号 CTR20261891</html>"},
            ]

        def evaluate(self, script: str, args):
            self.called_with.append((script, args))
            result = self.responses.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        def goto(self, url: str, wait_until: str):
            self.goto_calls.append((url, wait_until))

        def wait_for_timeout(self, timeout_ms: int):
            self.wait_calls.append(timeout_ms)

    page = _Page()

    html = source._post_html(page, "https://example.test/detail", {"id": "abc"}, expected_text="登记号")

    assert html == "<html>登记号 CTR20261891</html>"
    assert len(page.called_with) == 2
    assert page.goto_calls == [("https://www.chinadrugtrials.org.cn/index.html", "load")]
    assert page.wait_calls == [1000]


def test_wait_for_page_ready_skips_fallback_when_network_idle_succeeds() -> None:
    source = ChinaDrugTrialsSource(Settings(china_drug_trials_page_wait_ms=1500))

    class _Page:
        def __init__(self) -> None:
            self.load_state_calls = []
            self.wait_calls = []

        def wait_for_load_state(self, state: str, timeout: int) -> None:
            self.load_state_calls.append((state, timeout))

        def wait_for_timeout(self, timeout_ms: int) -> None:
            self.wait_calls.append(timeout_ms)

    page = _Page()

    source._wait_for_page_ready(page)

    assert page.load_state_calls == [("networkidle", 1500)]
    assert page.wait_calls == []


def test_wait_for_page_ready_falls_back_to_timeout_when_network_idle_fails() -> None:
    source = ChinaDrugTrialsSource(Settings(china_drug_trials_page_wait_ms=1500))

    class _Page:
        def __init__(self) -> None:
            self.load_state_calls = []
            self.wait_calls = []

        def wait_for_load_state(self, state: str, timeout: int) -> None:
            self.load_state_calls.append((state, timeout))
            raise RuntimeError("network idle timeout")

        def wait_for_timeout(self, timeout_ms: int) -> None:
            self.wait_calls.append(timeout_ms)

    page = _Page()

    source._wait_for_page_ready(page)

    assert page.load_state_calls == [("networkidle", 1500)]
    assert page.wait_calls == [1500]


def test_fetch_records_keeps_scanning_mixed_dates_on_same_page(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 11), capture_end_date=date(2026, 5, 11), request_delay=0)
    )
    rows = [
        {
            "internal_id": "internal-a",
            "row_index": "1",
            "registry_number": "CTR20260001",
            "status": "进行中",
            "drug": "Drug A",
            "indication": "Condition A",
            "title": "Title A",
        },
        {
            "internal_id": "internal-b",
            "row_index": "2",
            "registry_number": "CTR20260002",
            "status": "进行中",
            "drug": "Drug B",
            "indication": "Condition B",
            "title": "Title B",
        },
        {
            "internal_id": "internal-c",
            "row_index": "3",
            "registry_number": "CTR20260003",
            "status": "进行中",
            "drug": "Drug C",
            "indication": "Condition C",
            "title": "Title C",
        },
    ]
    published_dates = {
        "internal-a": date(2026, 5, 11),
        "internal-b": date(2026, 5, 9),
        "internal-c": date(2026, 5, 11),
    }

    class _PageSession:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: "page-1")
    monkeypatch.setattr(source, "_parse_list_html", lambda html: (rows, 1))
    monkeypatch.setattr(
        source,
        "_fetch_detail_html_batch",
        lambda page, page_rows: {
            (row["internal_id"], row["row_index"]): row["internal_id"]
            for row in page_rows
        },
    )

    def _map_record(row: dict[str, str], detail_html: str) -> NormalizedRecord:
        return NormalizedRecord(
            source="china_drug_trials",
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title=row["title"],
            first_published_date=published_dates[detail_html],
        )

    monkeypatch.setattr(source, "_map_record", _map_record)

    records = list(source.fetch_records())

    assert [record.source_record_id for record in records] == ["CTR20260001", "CTR20260003"]


def test_fetch_records_skips_full_mapping_for_old_detail_dates(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 11), capture_end_date=date(2026, 5, 11), request_delay=0)
    )
    row = {
        "internal_id": "old-a",
        "row_index": "1",
        "registry_number": "CTR20260001",
        "status": "进行中",
        "drug": "Drug A",
        "indication": "Condition A",
        "title": "Title A",
    }

    class _PageSession:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: "page-1")
    monkeypatch.setattr(source, "_parse_list_html", lambda html: ([row], 1))
    monkeypatch.setattr(
        source,
        "_fetch_detail_html_batch",
        lambda page, page_rows: {
            (item["internal_id"], item["row_index"]): (
                "<html><table><tr><td>首次公示信息日期</td><td>2026-05-09</td></tr></table></html>"
            )
            for item in page_rows
        },
    )

    def _map_record(row: dict[str, str], detail_html: str) -> NormalizedRecord:
        raise AssertionError("old out-of-window detail should not be fully mapped")

    monkeypatch.setattr(source, "_map_record", _map_record)

    records = list(source.fetch_records())

    assert records == []
    assert source.get_fetch_metrics()["before_window_skips"] == 1


def test_fetch_records_keeps_scanning_later_pages_after_old_page(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 13), capture_end_date=date(2026, 5, 13), request_delay=0)
    )
    pages = {
        1: [
            {
                "internal_id": "old-a",
                "row_index": "1",
                "registry_number": "CTR20260001",
                "status": "进行中",
                "drug": "Drug A",
                "indication": "Condition A",
                "title": "Title A",
            },
        ],
        2: [
            {
                "internal_id": "target-a",
                "row_index": "2",
                "registry_number": "CTR20261674",
                "status": "进行中",
                "drug": "Drug B",
                "indication": "Condition B",
                "title": "Title B",
            },
        ],
    }
    published_dates = {
        "old-a": date(2026, 5, 12),
        "target-a": date(2026, 5, 13),
    }

    class _PageSession:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: f"page-{current_page}")
    monkeypatch.setattr(
        source,
        "_parse_list_html",
        lambda html: (pages[int(html.split("-")[1])], 2),
    )
    monkeypatch.setattr(
        source,
        "_fetch_detail_html_batch",
        lambda page, page_rows: {
            (row["internal_id"], row["row_index"]): row["internal_id"]
            for row in page_rows
        },
    )

    def _map_record(row: dict[str, str], detail_html: str) -> NormalizedRecord:
        return NormalizedRecord(
            source="china_drug_trials",
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title=row["title"],
            first_published_date=published_dates[detail_html],
        )

    monkeypatch.setattr(source, "_map_record", _map_record)

    records = list(source.fetch_records())

    assert [record.source_record_id for record in records] == ["CTR20261674"]


def test_fetch_records_stops_after_five_consecutive_old_pages(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 13), capture_end_date=date(2026, 5, 13), request_delay=0)
    )
    requested_pages: list[int] = []

    class _PageSession:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: f"page-{current_page}")

    def _parse_list_html(html: str):
        current_page = int(html.split("-")[1])
        requested_pages.append(current_page)
        return (
            [
                {
                    "internal_id": f"old-{current_page}",
                    "row_index": "1",
                    "registry_number": f"CTR2026{current_page:04d}",
                    "status": "进行中",
                    "drug": "Drug A",
                    "indication": "Condition A",
                    "title": f"Title {current_page}",
                }
            ],
            50,
        )

    monkeypatch.setattr(source, "_parse_list_html", _parse_list_html)
    monkeypatch.setattr(
        source,
        "_fetch_detail_html_batch",
        lambda page, page_rows: {
            (row["internal_id"], row["row_index"]): row["internal_id"]
            for row in page_rows
        },
    )
    monkeypatch.setattr(
        source,
        "_map_record",
        lambda row, detail_html: NormalizedRecord(
            source="china_drug_trials",
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title=row["title"],
            first_published_date=date(2026, 5, 12),
        ),
    )

    records = list(source.fetch_records())

    assert records == []
    assert requested_pages == list(range(1, 6))


def test_fetch_records_verifies_registry_number_when_detail_is_incomplete(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 18), capture_end_date=date(2026, 5, 18), request_delay=0)
    )
    initial_row = {
        "internal_id": "initial-id",
        "row_index": "1",
        "registry_number": "CTR20261891",
        "status": "进行中",
        "drug": "ZG006",
        "indication": "神经内分泌癌",
        "title": "初始标题",
    }
    verified_row = {
        **initial_row,
        "internal_id": "verified-id",
    }

    class _PageSession:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: "page-1")
    monkeypatch.setattr(source, "_parse_list_html", lambda html: ([initial_row], 1))
    monkeypatch.setattr(
        source,
        "_fetch_detail_html_batch",
        lambda page, page_rows: {
            (row["internal_id"], row["row_index"]): f"{row['internal_id']}:{row['row_index']}"
            for row in page_rows
        },
    )
    monkeypatch.setattr(
        source,
        "_fetch_detail_html",
        lambda page, internal_id, row_index: f"{internal_id}:{row_index}",
    )

    verified_calls: list[str] = []

    def _search_row_by_registry_number(page, registry_number: str):
        verified_calls.append(registry_number)
        return verified_row

    def _map_record(row: dict[str, str], detail_html: str) -> NormalizedRecord:
        if detail_html == "initial-id:1":
            return NormalizedRecord(
                source="china_drug_trials",
                source_record_id=row["registry_number"],
                registry_number=row["registry_number"],
                title=row["title"],
                first_published_date=None,
            )
        return NormalizedRecord(
            source="china_drug_trials",
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title="复核成功标题",
            sponsor="示例申办方",
            first_published_date=date(2026, 5, 18),
        )

    monkeypatch.setattr(source, "_search_row_by_registry_number", _search_row_by_registry_number)
    monkeypatch.setattr(source, "_map_record", _map_record)

    records = list(source.fetch_records())

    assert verified_calls == ["CTR20261891"]
    assert len(records) == 1
    assert records[0].source_record_id == "CTR20261891"
    assert records[0].title == "复核成功标题"
    assert records[0].first_published_date == date(2026, 5, 18)


def test_fetch_records_skips_refetch_when_registry_verification_hits_same_row(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 18), capture_end_date=date(2026, 5, 18), request_delay=0)
    )
    initial_row = {
        "internal_id": "initial-id",
        "row_index": "1",
        "registry_number": "CTR20261891",
        "status": "进行中",
        "drug": "ZG006",
        "indication": "神经内分泌癌",
        "title": "初始标题",
    }

    class _PageSession:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: "page-1")
    monkeypatch.setattr(source, "_parse_list_html", lambda html: ([initial_row], 1))

    detail_fetches: list[str] = []

    def _fetch_detail_html(page, internal_id: str, row_index: str) -> str:
        detail_fetches.append(f"{internal_id}:{row_index}")
        return f"{internal_id}:{row_index}"

    monkeypatch.setattr(source, "_fetch_detail_html", _fetch_detail_html)
    monkeypatch.setattr(
        source,
        "_fetch_detail_html_batch",
        lambda page, page_rows: {
            (row["internal_id"], row["row_index"]): _fetch_detail_html(page, row["internal_id"], row["row_index"])
            for row in page_rows
        },
    )
    monkeypatch.setattr(source, "_search_row_by_registry_number", lambda page, registry_number: dict(initial_row))

    def _map_record(row: dict[str, str], detail_html: str) -> NormalizedRecord:
        return NormalizedRecord(
            source="china_drug_trials",
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title=row["title"],
            first_published_date=None,
        )

    monkeypatch.setattr(source, "_map_record", _map_record)

    records = list(source.fetch_records())

    assert len(records) == 1
    assert records[0].source_record_id == "CTR20261891"
    assert detail_fetches == ["initial-id:1"]


def test_fetch_records_raises_when_main_list_page_returns_no_rows(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 26), capture_end_date=date(2026, 5, 26), request_delay=0)
    )

    class _PageSession:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: f"page-{current_page}")
    monkeypatch.setattr(source, "_parse_list_html", lambda html: ([], 1))

    with pytest.raises(RuntimeError, match="returned no rows"):
        list(source.fetch_records())


def test_fetch_records_collects_fetch_metrics(monkeypatch) -> None:
    source = ChinaDrugTrialsSource(
        Settings(capture_start_date=date(2026, 5, 18), capture_end_date=date(2026, 5, 18), request_delay=0)
    )
    initial_row = {
        "internal_id": "initial-id",
        "row_index": "1",
        "registry_number": "CTR20261891",
        "status": "进行中",
        "drug": "ZG006",
        "indication": "神经内分泌癌",
        "title": "初始标题",
    }
    verified_row = {
        **initial_row,
        "internal_id": "verified-id",
    }

    class _PageSession:
        def __enter__(self):
            source._add_fetch_seconds("open_page_seconds", 0.01)
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(source, "_open_page", lambda: _PageSession())
    monkeypatch.setattr(source, "_fetch_list_html", lambda page, current_page: "page-1")
    monkeypatch.setattr(source, "_parse_list_html", lambda html: ([initial_row], 1))
    monkeypatch.setattr(
        source,
        "_fetch_detail_html_batch",
        lambda page, page_rows: {
            (row["internal_id"], row["row_index"]): f"{row['internal_id']}:{row['row_index']}"
            for row in page_rows
        },
    )
    monkeypatch.setattr(
        source,
        "_fetch_detail_html",
        lambda page, internal_id, row_index: f"{internal_id}:{row_index}",
    )
    monkeypatch.setattr(source, "_search_row_by_registry_number", lambda page, registry_number: verified_row)

    def _map_record(row: dict[str, str], detail_html: str) -> NormalizedRecord:
        if detail_html == "initial-id:1":
            return NormalizedRecord(
                source="china_drug_trials",
                source_record_id=row["registry_number"],
                registry_number=row["registry_number"],
                title=row["title"],
                first_published_date=None,
            )
        return NormalizedRecord(
            source="china_drug_trials",
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title="复核成功标题",
            sponsor="示例申办方",
            first_published_date=date(2026, 5, 18),
        )

    monkeypatch.setattr(source, "_map_record", _map_record)

    records = list(source.fetch_records())
    metrics = source.get_fetch_metrics()

    assert len(records) == 1
    assert metrics["pages_scanned"] == 1
    assert metrics["detail_batches"] == 1
    assert metrics["detail_requests"] == 1
    assert metrics["verification_searches"] == 1
    assert metrics["verification_detail_requests"] == 1
    assert metrics["yielded_records"] == 1
    assert metrics["open_page_seconds"] >= 0.01
    assert metrics["list_request_seconds"] >= 0.0
    assert metrics["detail_request_seconds"] >= 0.0
    assert metrics["verify_search_seconds"] >= 0.0
    assert metrics["verify_detail_seconds"] >= 0.0

