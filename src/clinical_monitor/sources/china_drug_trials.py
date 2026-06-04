from __future__ import annotations

from datetime import date
from time import perf_counter
import re
import time
from typing import Iterable

from bs4 import BeautifulSoup

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource, run_cleanup_steps


from clinical_monitor.constants import DEFAULT_USER_AGENT, STEALTH_SCRIPT


HOME_URL = "https://www.chinadrugtrials.org.cn/index.html"
LIST_URL = "https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml"
DETAIL_URL = "https://www.chinadrugtrials.org.cn/clinicaltrials.searchlistdetail.dhtml"
DETAIL_URL_TEMPLATE = (
    "https://www.chinadrugtrials.org.cn/clinicaltrials.searchlistdetail.dhtml"
    "?id={internal_id}&ckm_index={row_index}"
)
DEFAULT_LOOKBACK_DAYS = 1
MAX_CONSECUTIVE_OLD_PAGES = 5
MAX_REQUEST_ATTEMPTS = 3
MAX_OPEN_PAGE_ATTEMPTS = 3
HOME_PAGE_TIMEOUT_MS = 30000
MAX_EMPTY_LIST_PAGE_TOLERANCE = 0
DETAIL_BATCH_SIZE = 20
DETAIL_FETCH_CONCURRENCY = 8


class ChinaDrugTrialsSource(BaseSource):
    source_name = "china_drug_trials"
    FIRST_PUBLISHED_DATE_PATTERN = re.compile(
        r"首次公示信息日期</(?:td|th)>\s*<(?:td|th)[^>]*>\s*([0-9]{4}-[0-9]{2}-[0-9]{2})",
        re.IGNORECASE,
    )

    PHASE_PATTERN = re.compile(
        r"(?:"
        r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+(?:/[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+)*(?:a|b)?期|"
        r"[IVX]+(?:/[IVX]+)*(?:a|b)?期|"
        r"\d+(?:/\d+)*(?:a|b)?期|"
        r"phase\s*\d+(?:/\d+)*(?:a|b)?"
        r")",
        re.IGNORECASE,
    )

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self._reset_fetch_metrics()

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        self._reset_fetch_metrics()
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)
        current_page = 1
        consecutive_old_pages = 0

        with self._open_page() as page:
            while True:
                self._increment_fetch_metric("pages_scanned")
                list_html = self._measure_fetch_stage(
                    "list_request_seconds",
                    self._fetch_list_html,
                    page,
                    current_page,
                )
                rows, total_pages = self._parse_list_html(list_html)
                if not rows:
                    self._raise_for_unexpected_empty_list_page(current_page)

                page_has_non_old_record = False
                detail_html_by_key = self._measure_fetch_stage(
                    "detail_request_seconds",
                    self._fetch_detail_html_batch,
                    page,
                    rows,
                )
                self._increment_fetch_metric("detail_requests", len(rows))
                self._increment_fetch_metric("detail_batches", max((len(rows) + DETAIL_BATCH_SIZE - 1) // DETAIL_BATCH_SIZE, 0))

                for row in rows:
                    detail_html = detail_html_by_key[(row["internal_id"], row["row_index"])]
                    first_published_date = self._extract_first_published_date(detail_html)
                    if first_published_date is not None:
                        if not self.is_before_window(first_published_date, start_date):
                            page_has_non_old_record = True
                        if self.is_after_window(first_published_date, end_date):
                            self._increment_fetch_metric("after_window_skips")
                            continue
                        if self.is_before_window(first_published_date, start_date):
                            self._increment_fetch_metric("before_window_skips")
                            continue

                    record = self._measure_fetch_stage("map_record_seconds", self._map_record, row, detail_html)
                    if record.first_published_date is None:
                        verified_record = self._verify_record_by_registry_number(
                            page,
                            row["registry_number"],
                            current_row=row,
                        )
                        if verified_record is not None:
                            record = verified_record
                    if not self.is_before_window(record.first_published_date, start_date):
                        page_has_non_old_record = True
                    if self.is_after_window(record.first_published_date, end_date):
                        self._increment_fetch_metric("after_window_skips")
                        continue
                    if self.is_before_window(record.first_published_date, start_date):
                        self._increment_fetch_metric("before_window_skips")
                        continue
                    self._increment_fetch_metric("yielded_records")
                    yield record
                    self._throttle_and_track()

                if page_has_non_old_record:
                    consecutive_old_pages = 0
                else:
                    consecutive_old_pages += 1

                if (
                    current_page >= total_pages
                    or consecutive_old_pages >= MAX_CONSECUTIVE_OLD_PAGES
                ):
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
            "open_page_seconds": 0.0,
            "page_ready_wait_seconds": 0.0,
            "list_request_seconds": 0.0,
            "detail_request_seconds": 0.0,
            "verify_search_seconds": 0.0,
            "verify_detail_seconds": 0.0,
            "map_record_seconds": 0.0,
            "retry_wait_seconds": 0.0,
            "throttle_seconds": 0.0,
            "pages_scanned": 0,
            "detail_requests": 0,
            "detail_batches": 0,
            "verification_searches": 0,
            "verification_detail_requests": 0,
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

    def _raise_for_unexpected_empty_list_page(self, current_page: int) -> None:
        raise RuntimeError(
            "ChinaDrugTrials list page returned no rows before pagination completed: "
            f"page {current_page}"
        )

    def _open_page(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "ChinaDrugTrialsSource requires the optional playwright dependency."
            ) from exc

        playwright_context = sync_playwright().start()
        browser = None
        context = None
        page = None
        started_at = perf_counter()

        for attempt in range(1, MAX_OPEN_PAGE_ATTEMPTS + 1):
            try:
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
                page.goto(HOME_URL, wait_until="domcontentloaded", timeout=HOME_PAGE_TIMEOUT_MS)
                self._wait_for_page_ready(page)
                self._add_fetch_seconds("open_page_seconds", perf_counter() - started_at)
                break
            except Exception as exc:
                run_cleanup_steps(
                    self.source_name,
                    [
                        ("playwright page", getattr(page, "close", None)),
                        ("playwright context", getattr(context, "close", None)),
                        ("playwright browser", getattr(browser, "close", None)),
                    ],
                )
                page = None
                context = None
                browser = None
                if attempt >= MAX_OPEN_PAGE_ATTEMPTS:
                    run_cleanup_steps(
                        self.source_name,
                        [("playwright runtime", getattr(playwright_context, "stop", None))],
                    )
                    self._add_fetch_seconds("open_page_seconds", perf_counter() - started_at)
                    raise RuntimeError(
                        f"ChinaDrugTrials home page failed after {MAX_OPEN_PAGE_ATTEMPTS} attempts: {exc}"
                    ) from exc
                retry_started_at = perf_counter()
                time.sleep(attempt)
                self._add_fetch_seconds("retry_wait_seconds", perf_counter() - retry_started_at)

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
        started_at = perf_counter()
        try:
            page.wait_for_load_state(
                "networkidle",
                timeout=self.settings.china_drug_trials_page_wait_ms,
            )
        except Exception:
            page.wait_for_timeout(self.settings.china_drug_trials_page_wait_ms)
        finally:
            self._add_fetch_seconds("page_ready_wait_seconds", perf_counter() - started_at)

    def _fetch_list_html(self, page, current_page: int) -> str:
        params = self._build_list_params(current_page)
        return self._post_html(page, LIST_URL, params, expected_text="CTR")

    def _fetch_detail_html(self, page, internal_id: str, row_index: str) -> str:
        params = {"id": internal_id, "ckm_index": row_index}
        return self._post_html(page, DETAIL_URL, params, expected_text="登记号")

    def _fetch_detail_html_batch(
        self,
        page,
        rows: list[dict[str, str]],
    ) -> dict[tuple[str, str], str]:
        results: dict[tuple[str, str], str] = {}
        for start_index in range(0, len(rows), DETAIL_BATCH_SIZE):
            batch_rows = rows[start_index:start_index + DETAIL_BATCH_SIZE]
            payloads = [
                {"id": row["internal_id"], "ckm_index": row["row_index"]}
                for row in batch_rows
            ]
            html_list = self._post_html_batch(page, DETAIL_URL, payloads, expected_text="登记号")
            for row, html in zip(batch_rows, html_list):
                results[(row["internal_id"], row["row_index"])] = html
        return results

    def _post_html(self, page, url: str, params: dict[str, str], expected_text: str | None = None) -> str:
        last_response: dict[str, object] | None = None
        for attempt in range(1, MAX_REQUEST_ATTEMPTS + 1):
            try:
                response = page.evaluate(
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
                if attempt < MAX_REQUEST_ATTEMPTS and self._is_retryable_execution_context_error(exc):
                    self._refresh_session_page(page, attempt)
                    continue
                raise
            last_response = response
            if not response["ok"]:
                if attempt < MAX_REQUEST_ATTEMPTS:
                    self._backoff_before_retry(page, attempt)
                    continue
                raise RuntimeError(f"ChinaDrugTrials request failed: {response['status']} {url}")

            body = str(response["body"])
            if not self._looks_like_challenge_page(body) and (
                expected_text is None or expected_text in body
            ):
                return body

            if attempt < MAX_REQUEST_ATTEMPTS:
                self._refresh_session_page(page, attempt)

        status = last_response["status"] if last_response is not None else "unknown"
        raise RuntimeError(f"ChinaDrugTrials returned an invalid page after retries: {status} {url}")

    def _post_html_batch(
        self,
        page,
        url: str,
        params_list: list[dict[str, str]],
        expected_text: str | None = None,
    ) -> list[str]:
        if not params_list:
            return []

        last_statuses: list[object] = []
        for attempt in range(1, MAX_REQUEST_ATTEMPTS + 1):
            try:
                responses = page.evaluate(
                    """async ([requestUrl, requestParamsList, maxConcurrent]) => {
                        const results = new Array(requestParamsList.length);
                        let nextIndex = 0;

                        async function worker() {
                            while (true) {
                                const currentIndex = nextIndex;
                                nextIndex += 1;
                                if (currentIndex >= requestParamsList.length) {
                                    return;
                                }

                                const requestParams = requestParamsList[currentIndex];
                                const response = await fetch(requestUrl, {
                                    method: 'POST',
                                    headers: {
                                        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                                    },
                                    body: new URLSearchParams(requestParams),
                                    credentials: 'include',
                                });
                                results[currentIndex] = {
                                    ok: response.ok,
                                    status: response.status,
                                    body: await response.text(),
                                };
                            }
                        }

                        const workerCount = Math.max(1, Math.min(maxConcurrent, requestParamsList.length));
                        await Promise.all(Array.from({ length: workerCount }, () => worker()));
                        return results;
                    }""",
                    [url, params_list, DETAIL_FETCH_CONCURRENCY],
                )
            except Exception as exc:
                if attempt < MAX_REQUEST_ATTEMPTS and self._is_retryable_execution_context_error(exc):
                    self._refresh_session_page(page, attempt)
                    continue
                raise

            last_statuses = [response.get("status", "unknown") for response in responses]
            if any(not response["ok"] for response in responses):
                if attempt < MAX_REQUEST_ATTEMPTS:
                    self._backoff_before_retry(page, attempt)
                    continue
                first_failed_status = next(
                    response["status"] for response in responses if not response["ok"]
                )
                raise RuntimeError(f"ChinaDrugTrials batch request failed: {first_failed_status} {url}")

            bodies = [str(response["body"]) for response in responses]
            invalid_body_found = any(
                self._looks_like_challenge_page(body)
                or (expected_text is not None and expected_text not in body)
                for body in bodies
            )
            if not invalid_body_found:
                return bodies

            if attempt < MAX_REQUEST_ATTEMPTS:
                self._refresh_session_page(page, attempt)

        status = ", ".join(str(item) for item in last_statuses) if last_statuses else "unknown"
        raise RuntimeError(f"ChinaDrugTrials returned invalid detail pages after retries: {status} {url}")

    def _backoff_before_retry(self, page, attempt: int) -> None:
        started_at = perf_counter()
        page.wait_for_timeout(1000 * attempt)
        self._add_fetch_seconds("retry_wait_seconds", perf_counter() - started_at)

    def _refresh_session_page(self, page, attempt: int) -> None:
        page.goto(HOME_URL, wait_until="load")
        self._backoff_before_retry(page, attempt)

    def _looks_like_challenge_page(self, html: str) -> bool:
        normalized = html.strip().lower()
        if normalized == "<html><head></head><body></body></html>":
            return True
        return (
            'meta id="jlykzlwgyjptkaset9lna"' in normalized
            and 'meta id="9dhefwqgprzgxep9hpaoag"' in normalized
        )

    def _is_retryable_execution_context_error(self, exc: Exception) -> bool:
        return "Execution context was destroyed" in str(exc)

    def _build_list_params(self, current_page: int, registry_number: str = "") -> dict[str, str]:
        return {
            "keywords": "",
            "sort": "desc",
            "sort2": "",
            "rule": "CTR",
            "secondLevel": "0",
            "currentpage": str(current_page),
            "reg_no": registry_number,
            "indication": "",
            "case_no": "",
            "drugs_name": "",
            "appliers": "",
            "communities": "",
            "researchers": "",
            "agencies": "",
        }

    def _verify_record_by_registry_number(
        self,
        page,
        registry_number: str,
        current_row: dict[str, str] | None = None,
    ) -> NormalizedRecord | None:
        self._increment_fetch_metric("verification_searches")
        verified_row = self._measure_fetch_stage(
            "verify_search_seconds",
            self._search_row_by_registry_number,
            page,
            registry_number,
        )
        if verified_row is None:
            return None

        if current_row is not None and self._is_same_row(current_row, verified_row):
            return None

        self._increment_fetch_metric("verification_detail_requests")
        detail_html = self._measure_fetch_stage(
            "verify_detail_seconds",
            self._fetch_detail_html,
            page,
            verified_row["internal_id"],
            verified_row["row_index"],
        )
        verified_record = self._measure_fetch_stage(
            "map_record_seconds",
            self._map_record,
            verified_row,
            detail_html,
        )
        if verified_record.first_published_date is None:
            return None
        return verified_record

    def _is_same_row(self, current_row: dict[str, str], verified_row: dict[str, str]) -> bool:
        return (
            current_row.get("internal_id") == verified_row.get("internal_id")
            and current_row.get("row_index") == verified_row.get("row_index")
        )

    def _search_row_by_registry_number(self, page, registry_number: str) -> dict[str, str] | None:
        if not registry_number:
            return None

        html = self._post_html(
            page,
            LIST_URL,
            self._build_list_params(1, registry_number=registry_number),
            expected_text=registry_number,
        )
        rows, _ = self._parse_list_html(html)
        for row in rows:
            if row["registry_number"] == registry_number:
                return row
        return None

    def _parse_list_html(self, html: str) -> tuple[list[dict[str, str]], int]:
        soup = BeautifulSoup(html, "lxml")
        rows: list[dict[str, str]] = []
        for table_row in soup.select("table tr"):
            link = table_row.select_one("a[id][name]")
            cells = table_row.find_all("td")
            if not link or len(cells) < 6:
                continue

            rows.append(
                {
                    "internal_id": link.get("id", "").strip(),
                    "row_index": link.get("name", "").strip(),
                    "registry_number": cells[1].get_text(" ", strip=True),
                    "status": cells[2].get_text(" ", strip=True),
                    "drug": cells[3].get_text(" ", strip=True),
                    "indication": cells[4].get_text(" ", strip=True),
                    "title": cells[5].get_text(" ", strip=True),
                }
            )

        page_numbers: list[int] = []
        for link in soup.select("ul.pagination a"):
            text = link.get_text(" ", strip=True)
            if text.isdigit():
                page_numbers.append(int(text))

        total_pages = max(page_numbers) if page_numbers else 1
        return rows, total_pages

    def _map_record(self, row: dict[str, str], detail_html: str) -> NormalizedRecord:
        detail_rows = self._parse_detail_rows(detail_html)
        detail_fields = self._extract_detail_fields(detail_rows)
        protocol_summary = detail_fields.get("试验专业题目") or row["title"]
        study_phase = detail_fields.get("试验分期") or self._extract_phase_from_text(
            detail_fields.get("试验专业题目"),
            detail_fields.get("试验通俗题目"),
            row.get("title"),
        )

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title=detail_fields.get("试验通俗题目") or detail_fields.get("试验专业题目") or row["title"],
            drug=row["drug"] or detail_fields.get("药物名称"),
            indication=detail_fields.get("适应症") or row["indication"],
            protocol_summary=protocol_summary,
            study_phase=study_phase,
            primary_endpoint=self._join_endpoint_rows(detail_rows, "主要终点指标及评价时间"),
            secondary_endpoint=self._join_endpoint_rows(detail_rows, "次要终点指标及评价时间"),
            sponsor=detail_fields.get("申请人名称"),
            first_published_date=self._parse_date(detail_fields.get("首次公示信息日期")),
            detail_url=DETAIL_URL_TEMPLATE.format(
                internal_id=row["internal_id"],
                row_index=row["row_index"],
            ),
            raw_hash=self.hash_payload(detail_html),
        )

    def _extract_first_published_date(self, detail_html: str) -> date | None:
        match = self.FIRST_PUBLISHED_DATE_PATTERN.search(detail_html)
        if match is None:
            return None
        return self._parse_date(match.group(1))

    def _parse_detail_rows(self, html: str) -> list[list[str]]:
        soup = BeautifulSoup(html, "lxml")
        rows: list[list[str]] = []
        for table_row in soup.select("tr"):
            cells = [cell.get_text(" ", strip=True) for cell in table_row.find_all(["th", "td"])]
            cleaned = [cell for cell in cells if cell]
            if cleaned:
                rows.append(cleaned)
        return rows

    def _extract_detail_fields(self, rows: list[list[str]]) -> dict[str, str]:
        fields: dict[str, str] = {}
        for row in rows:
            if len(row) < 2 or len(row) % 2 != 0:
                continue

            for index in range(0, len(row), 2):
                label = row[index]
                value = row[index + 1]
                if label and value and not value.isdigit():
                    fields.setdefault(label, value)
        return fields

    def _join_endpoint_rows(self, rows: list[list[str]], section_title: str) -> str | None:
        section_rows: list[str] = []
        in_section = False

        for row in rows:
            if row[0] == section_title:
                in_section = True
                continue

            if not in_section:
                continue

            if row[0] == "序号":
                continue

            if not row[0].isdigit():
                break

            if len(row) > 4:
                break

            endpoint = row[1].strip() if len(row) > 1 else ""
            timeframe = row[2].strip() if len(row) > 2 else ""
            if endpoint and timeframe:
                section_rows.append(f"{endpoint} ({timeframe})")
            elif endpoint:
                section_rows.append(endpoint)

        if not section_rows:
            return None
        return " | ".join(section_rows)

    def _join_endpoint_rows(self, rows: list[list[str]], section_title: str) -> str | None:
        section_rows: list[str] = []
        in_section = False

        for row in rows:
            if row[0] == section_title:
                in_section = True
                continue

            if not in_section:
                continue

            if row[0] == "序号":
                continue

            if not row[0].isdigit():
                break

            if len(row) > 4:
                break

            endpoint = row[1].strip() if len(row) > 1 else ""
            timeframe = row[2].strip() if len(row) > 2 else ""
            if endpoint and timeframe:
                section_rows.append(f"{endpoint} ({timeframe})")
            elif endpoint:
                section_rows.append(endpoint)

        if not section_rows:
            return None
        return " | ".join(section_rows)

    def _parse_date(self, value: str | None) -> date | None:
        if not value:
            return None
        return date.fromisoformat(value[:10])

    def _extract_phase_from_text(self, *values: str | None) -> str | None:
        for value in values:
            if not value:
                continue
            match = self.PHASE_PATTERN.search(value)
            if match:
                return match.group(0).replace(" ", "")
        return None
