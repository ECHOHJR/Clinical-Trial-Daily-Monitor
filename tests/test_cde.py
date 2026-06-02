from __future__ import annotations

from datetime import date

from clinical_monitor.config import Settings
from clinical_monitor.sources.cde import CDESource, HOME_URL, PRIORITY_LIST_URL


def test_map_record_for_priority_feed_extracts_expected_fields() -> None:
    source = CDESource(Settings())
    feed = source._feeds()[1]
    item = {
        "acceptid": "JXHS2600043",
        "drgnamecn": "BAY 2433334片",
        "company": "拜耳医药保健有限公司",
        "noticeDate": "2026-04-24",
        "endNoticeDate": "2026-04-30",
        "pridCODE": "priority-code",
    }
    detail = {
        "acceptid": "JXHS2600043",
        "drgnamecn": "BAY 2433334片",
        "company": "拜耳医药保健有限公司",
        "noticeDate": "2026-04-24",
        "endNoticeDate": "2026-04-30",
        "applyDate": "2026-04-21",
        "instruction": "用于治疗血栓相关疾病",
        "noticeReason": "符合优先审评条件",
    }

    record = source._map_record(feed, item, detail)

    assert record.source == "cde"
    assert record.source_record_id == "priority_include:priority-code"
    assert record.disclosure_number == "JXHS2600043"
    assert record.registry_number == "JXHS2600043"
    assert record.title == "纳入优先审评: BAY 2433334片 - 用于治疗血栓相关疾病"
    assert record.drug == "BAY 2433334片"
    assert record.indication == "用于治疗血栓相关疾病"
    assert record.protocol_summary == "符合优先审评条件"
    assert record.sponsor == "拜耳医药保健有限公司"
    assert record.first_published_date == date(2026, 4, 30)
    assert record.last_updated_date == date(2026, 4, 30)
    assert record.raw_hash


def test_map_record_for_breakthrough_feed_builds_expected_title() -> None:
    source = CDESource(Settings())
    feed = source._feeds()[2]
    item = {
        "acceptid": "CXHB2500232",
        "drgnamecn": "AST24082胶囊",
        "company": "上海艾力斯医药科技股份有限公司",
        "noticeDate": "2026-04-28",
        "bcnidCODE": "break-code",
    }
    detail = {
        "acceptid": "CXHB2500232",
        "drgnamecn": "AST24082胶囊",
        "company": "上海艾力斯医药科技股份有限公司",
        "noticeDate": "2026-04-28",
        "instruction": "治疗非小细胞肺癌",
        "noticeReason": "同意纳入突破性治疗药物程序",
    }

    record = source._map_record(feed, item, detail)

    assert record.source_record_id == "breakthrough_plan:break-code"
    assert record.title == "拟突破性治疗: AST24082胶囊 - 治疗非小细胞肺癌"
    assert record.drug == "AST24082胶囊"
    assert record.indication == "治疗非小细胞肺癌"
    assert record.protocol_summary == "同意纳入突破性治疗药物程序"
    assert record.first_published_date == date(2026, 4, 28)
    assert record.detail_url is None


def test_map_record_for_breakthrough_include_uses_end_notice_date() -> None:
    source = CDESource(Settings())
    feed = source._feeds()[3]
    item = {
        "acceptid": "CXHB2500232",
        "drgnamecn": "AST24082胶囊",
        "company": "上海艾力斯医药科技股份有限公司",
        "noticeDate": "2026-05-06",
        "endNoticeDate": "2026-05-12",
        "bcnidCODE": "break-include-code",
    }
    detail = {
        "acceptid": "CXHB2500232",
        "drgnamecn": "AST24082胶囊",
        "company": "上海艾力斯医药科技股份有限公司",
        "noticeDate": "2026-05-06",
        "endNoticeDate": "2026-05-12",
        "instruction": "治疗非小细胞肺癌",
        "noticeReason": "同意纳入突破性治疗药物程序",
    }

    record = source._map_record(feed, item, detail)

    assert record.source_record_id == "breakthrough_include:break-include-code"
    assert record.title == "纳入突破性治疗: AST24082胶囊 - 治疗非小细胞肺癌"
    assert record.first_published_date == date(2026, 5, 12)
    assert record.last_updated_date == date(2026, 5, 12)


def test_extract_record_date_uses_feed_specific_rule() -> None:
    source = CDESource(Settings())
    priority_plan_feed = source._feeds()[0]
    breakthrough_include_feed = source._feeds()[3]

    plan_date = source._extract_record_date(
        priority_plan_feed,
        {"noticeDate": "2026-05-12", "endNoticeDate": "2026-05-20"},
    )
    include_date = source._extract_record_date(
        breakthrough_include_feed,
        {"noticeDate": "2026-05-06", "endNoticeDate": "2026-05-12"},
    )

    assert plan_date == date(2026, 5, 12)
    assert include_date == date(2026, 5, 12)


def test_fetch_json_uses_request_context() -> None:
    source = CDESource(Settings())

    class _Page:
        def __init__(self) -> None:
            self.called_with = None

        def evaluate(self, script: str, args):
            self.called_with = (script, args)
            return {"ok": True, "status": 200, "body": '{"data":{"records":[]}}'}

    page = _Page()

    payload = source._fetch_json(page, PRIORITY_LIST_URL, {"pageNum": "1"})

    assert payload == {"data": {"records": []}}
    assert page.called_with is not None
    assert "fetch(requestUrl" in page.called_with[0]
    assert page.called_with[1] == [PRIORITY_LIST_URL, {"pageNum": "1"}]


def test_fetch_json_retries_when_server_returns_503() -> None:
    source = CDESource(Settings())

    class _Page:
        def __init__(self) -> None:
            self.called_with = []
            self.wait_calls = []
            self.responses = [
                {"ok": False, "status": 503, "body": "service unavailable"},
                {"ok": True, "status": 200, "body": '{"data":{"records":[]}}'},
            ]

        def evaluate(self, script: str, args):
            self.called_with.append((script, args))
            return self.responses.pop(0)

        def wait_for_timeout(self, timeout_ms: int) -> None:
            self.wait_calls.append(timeout_ms)

    page = _Page()

    payload = source._fetch_json(page, PRIORITY_LIST_URL, {"pageNum": "1"})

    assert payload == {"data": {"records": []}}
    assert len(page.called_with) == 2
    assert page.wait_calls == [1000]


def test_wait_for_page_ready_skips_fallback_when_network_idle_succeeds() -> None:
    source = CDESource(Settings(cde_page_wait_ms=2500))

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

    assert page.load_state_calls == [("networkidle", 2500)]
    assert page.wait_calls == []


def test_wait_for_page_ready_falls_back_to_timeout_when_network_idle_fails() -> None:
    source = CDESource(Settings(cde_page_wait_ms=2500))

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

    assert page.load_state_calls == [("networkidle", 2500)]
    assert page.wait_calls == [2500]