from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource, run_cleanup_steps


from clinical_monitor.constants import DEFAULT_USER_AGENT, STEALTH_SCRIPT


HOME_URL = "https://www.cde.org.cn/main/xxgk/listpage/9f9c74c73e0f8f56a8bfbc646055026d"
PRIORITY_LIST_URL = "https://www.cde.org.cn/main/priority/getPriorityApprovalList"
PRIORITY_DETAIL_URL = "https://www.cde.org.cn/main/priority/getPriorityApprovalInfo"
BREAKTHROUGH_LIST_URL = "https://www.cde.org.cn/main/breakthrough/getBreakthroughCureList"
BREAKTHROUGH_DETAIL_URL = "https://www.cde.org.cn/main/breakthrough/getBreakthroughInfo"
DEFAULT_LOOKBACK_DAYS = 1
PAGE_SIZE = 50
MAX_REQUEST_ATTEMPTS = 3


@dataclass(frozen=True)
class _FeedConfig:
    feed_name: str
    list_url: str
    detail_url: str
    notice_type: int
    detail_id_param: str
    detail_code_key: str


class CDESource(BaseSource):
    source_name = "cde"

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)

        with self._open_page() as page:
            for feed in self._feeds():
                current_page = 1
                should_continue = True

                while should_continue:
                    payload = self._fetch_list_json(page, feed, current_page)
                    records = payload.get("records", [])
                    if not records:
                        break

                    for item in records:
                        record_date = self._extract_record_date(feed, item)
                        if self.is_after_window(record_date, end_date):
                            continue
                        if self.is_before_window(record_date, start_date):
                            should_continue = False
                            break

                        detail = self._fetch_detail_json(page, feed, item[feed.detail_code_key])
                        yield self._map_record(feed, item, detail)
                        self.throttle()

                    total_pages = int(payload.get("pages") or 1)
                    if not should_continue or current_page >= total_pages:
                        break

                    current_page += 1
                    self.throttle()

    def _open_page(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "CDESource requires the optional playwright dependency."
            ) from exc

        playwright_context = sync_playwright().start()
        browser = playwright_context.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(
            user_agent=DEFAULT_USER_AGENT,
            viewport={"width": 1440, "height": 900},
        )
        context.add_init_script(STEALTH_SCRIPT)
        page = context.new_page()
        page.goto(HOME_URL, wait_until="domcontentloaded")
        self._wait_for_page_ready(page)

        class _PageSession:
            def __enter__(self_nonlocal):
                return page

            def __exit__(self_nonlocal, exc_type, exc, tb):
                run_cleanup_steps(
                    self.source_name,
                    [
                        ("playwright page", getattr(page, "close", None)),
                        ("playwright context", getattr(context, "close", None)),
                        ("playwright browser", getattr(browser, "close", None)),
                        ("playwright runtime", getattr(playwright_context, "stop", None)),
                    ],
                )
                return False

        return _PageSession()

    def _wait_for_page_ready(self, page) -> None:
        try:
            page.wait_for_load_state("networkidle", timeout=self.settings.cde_page_wait_ms)
        except Exception:
            page.wait_for_timeout(self.settings.cde_page_wait_ms)

    def _feeds(self) -> tuple[_FeedConfig, ...]:
        return (
            _FeedConfig(
                feed_name="priority_plan",
                list_url=PRIORITY_LIST_URL,
                detail_url=PRIORITY_DETAIL_URL,
                notice_type=1,
                detail_id_param="pridCODE",
                detail_code_key="pridCODE",
            ),
            _FeedConfig(
                feed_name="priority_include",
                list_url=PRIORITY_LIST_URL,
                detail_url=PRIORITY_DETAIL_URL,
                notice_type=2,
                detail_id_param="pridCODE",
                detail_code_key="pridCODE",
            ),
            _FeedConfig(
                feed_name="breakthrough_plan",
                list_url=BREAKTHROUGH_LIST_URL,
                detail_url=BREAKTHROUGH_DETAIL_URL,
                notice_type=0,
                detail_id_param="bcnidCODE",
                detail_code_key="bcnidCODE",
            ),
            _FeedConfig(
                feed_name="breakthrough_include",
                list_url=BREAKTHROUGH_LIST_URL,
                detail_url=BREAKTHROUGH_DETAIL_URL,
                notice_type=1,
                detail_id_param="bcnidCODE",
                detail_code_key="bcnidCODE",
            ),
        )

    def _fetch_list_json(self, page, feed: _FeedConfig, page_num: int) -> dict:
        params = {
            "pageSize": str(PAGE_SIZE),
            "pageNum": str(page_num),
            "noticeType": str(feed.notice_type),
        }
        payload = self._fetch_json(page, feed.list_url, params)
        return payload.get("data", {})

    def _fetch_detail_json(self, page, feed: _FeedConfig, detail_code: str) -> dict:
        payload = self._fetch_json(page, feed.detail_url, {feed.detail_id_param: detail_code})
        return payload.get("data", {})

    def _fetch_json(self, page, url: str, params: dict[str, str]) -> dict:
        import json

        last_error: Exception | None = None
        last_status: object = "unknown"
        for attempt in range(1, MAX_REQUEST_ATTEMPTS + 1):
            try:
                payload = page.evaluate(
                    """async ([requestUrl, requestParams]) => {
                        const response = await fetch(requestUrl, {
                            method: 'POST',
                            headers: {
                                'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                            },
                            body: new URLSearchParams(requestParams),
                            credentials: 'include',
                        });
                        return {
                            ok: response.ok,
                            status: response.status,
                            body: await response.text(),
                        };
                    }""",
                    [url, params],
                )
            except Exception as exc:
                last_error = exc
                if attempt >= MAX_REQUEST_ATTEMPTS:
                    break
                self._backoff_before_retry(page, attempt)
                continue

            last_status = payload.get("status", "unknown")
            if not payload["ok"]:
                if attempt < MAX_REQUEST_ATTEMPTS and self._is_retryable_status(last_status):
                    self._backoff_before_retry(page, attempt)
                    continue
                raise RuntimeError(f"CDE request failed: {payload['status']} {url}")

            try:
                return json.loads(payload["body"])
            except ValueError as exc:
                last_error = exc
                if attempt >= MAX_REQUEST_ATTEMPTS:
                    break
                self._backoff_before_retry(page, attempt)

        if last_error is not None:
            raise RuntimeError(f"CDE request failed after retries: {url}") from last_error
        raise RuntimeError(f"CDE request failed: {last_status} {url}")

    def _is_retryable_status(self, status: object) -> bool:
        try:
            return int(status) >= 500
        except (TypeError, ValueError):
            return False

    def _backoff_before_retry(self, page, attempt: int) -> None:
        page.wait_for_timeout(1000 * attempt)

    def _map_record(self, feed: _FeedConfig, item: dict, detail: dict) -> NormalizedRecord:
        drug_name = detail.get("drgnamecn") or item.get("drgnamecn")
        indication = detail.get("instruction")
        record_date = self._extract_record_date(feed, detail, item)

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=f"{feed.feed_name}:{item.get(feed.detail_code_key, '')}",
            registry_number=item.get("acceptid"),
            disclosure_number=item.get("acceptid"),
            title=self._build_title(feed.feed_name, drug_name, indication),
            drug=drug_name,
            indication=indication,
            protocol_summary=detail.get("noticeReason"),
            sponsor=detail.get("company") or item.get("company"),
            first_published_date=record_date,
            last_updated_date=record_date,
            detail_url=None,
            raw_hash=self.hash_payload(detail or item),
        )

    def _extract_record_date(self, feed: _FeedConfig, *payloads: dict) -> date | None:
        date_keys = ("endNoticeDate", "noticeDate") if self._is_include_feed(feed) else ("noticeDate",)
        for key in date_keys:
            for payload in payloads:
                if not payload:
                    continue
                parsed = self._parse_date(payload.get(key))
                if parsed:
                    return parsed
        return None

    def _is_include_feed(self, feed: _FeedConfig) -> bool:
        return feed.feed_name.endswith("_include")

    def _build_title(self, feed_name: str, drug_name: str | None, indication: str | None) -> str:
        feed_label = {
            "priority_plan": "拟优先审评",
            "priority_include": "纳入优先审评",
            "breakthrough_plan": "拟突破性治疗",
            "breakthrough_include": "纳入突破性治疗",
        }.get(feed_name, "CDE公示")
        if drug_name and indication:
            return f"{feed_label}: {drug_name} - {indication}"
        if drug_name:
            return f"{feed_label}: {drug_name}"
        return feed_label

    def _parse_date(self, value: str | None) -> date | None:
        if not value:
            return None
        return date.fromisoformat(value[:10])
