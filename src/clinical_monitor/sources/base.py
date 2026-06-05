from __future__ import annotations

import hashlib
import json
import logging
import time
from abc import ABC, abstractmethod
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Callable, Iterable, Iterator, Sequence, TypeVar

import httpx

from clinical_monitor.config import Settings
from clinical_monitor.models import NormalizedRecord, RawPayload

logger = logging.getLogger(__name__)

T = TypeVar("T")


def _should_suppress_cleanup_warning(label: str, exc: Exception) -> bool:
    if label != "selenium service":
        return False
    message = str(exc)
    return "WinError 10054" in message or "远程主机强迫关闭了一个现有的连接" in message


def run_cleanup_steps(owner: str, steps: Sequence[tuple[str, Callable[[], object] | None]]) -> None:
    for label, step in steps:
        if step is None:
            continue
        try:
            step()
        except Exception as exc:
            if _should_suppress_cleanup_warning(label, exc):
                continue
            logger.warning("%s cleanup failed for %s: %s", owner, label, exc)


ALL_SOURCE_NAMES: tuple[str, ...] = (
    "clinicaltrials_gov",
    "eu_ctis",
    "fda",
    "china_drug_trials",
    "chictr",
    "cde",
    "nmpa_approval",
    "nmpa_innovation_drug",
)


class BaseSource(ABC):
    source_name: str = "base"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._failure_context: dict[str, object] = {}

    def fetch(self) -> tuple[list[NormalizedRecord], list[RawPayload]]:
        self.clear_failure_context()
        records = list(self.fetch_records())
        payloads = [self._build_payload(record) for record in records]
        return records, payloads

    @abstractmethod
    def fetch_records(self) -> Iterable[NormalizedRecord]:
        raise NotImplementedError

    def get_client(self) -> httpx.Client:
        return httpx.Client(timeout=self.settings.request_timeout, follow_redirects=True)

    def request_with_retry(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        *,
        max_retries: int = 3,
        backoff: float = 2.0,
        **kwargs,
    ) -> httpx.Response:
        """HTTP request with automatic retry on transient failures."""
        last_exc: Exception | None = None
        for attempt in range(1, max_retries + 1):
            try:
                response = client.request(method, url, **kwargs)
                response.raise_for_status()
                return response
            except (httpx.TimeoutException, httpx.HTTPStatusError, httpx.ConnectError) as exc:
                last_exc = exc
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500:
                    raise
                if attempt < max_retries:
                    wait = backoff * attempt
                    logger.warning(
                        "%s request to %s failed (attempt %d/%d): %s — retrying in %.1fs",
                        self.source_name, url, attempt, max_retries, exc, wait,
                    )
                    time.sleep(wait)
        raise last_exc  # type: ignore[misc]

    def throttle(self) -> None:
        time.sleep(self.get_request_delay())

    def get_request_delay(self) -> float:
        return self.settings.source_request_delays.get(self.source_name, self.settings.request_delay)

    def get_fetch_metrics(self) -> dict[str, float | int]:
        return {}

    def clear_failure_context(self) -> None:
        self._failure_context = {}

    def remember_failure_context(self, **context: object) -> None:
        self._failure_context = {
            **getattr(self, "_failure_context", {}),
            **{key: value for key, value in context.items() if value is not None},
        }

    def get_failure_context(self) -> dict[str, object]:
        return dict(getattr(self, "_failure_context", {}))

    @contextmanager
    def adaptive_throttle(self) -> Iterator[None]:
        """Throttle that can be reduced when sources are fast.

        Subclasses can call `self.get_request_delay()` and override as needed.
        """
        yield
        self.throttle()

    def paginate_until_before(
        self,
        fetch_page: Callable[[int], list[T] | None],
        extract_date: Callable[[T], date | None],
        start_date: date,
        end_date: date,
        *,
        max_pages: int | None = None,
    ) -> Iterator[T]:
        """Generic pagination loop that stops when records fall before start_date.

        Args:
            fetch_page: Callable that returns a list of items for the given page
                        number (1-based), or None/empty when there are no more pages.
            extract_date: Extract the relevant date from each item.
            start_date: Window start (inclusive).
            end_date: Window end (exclusive).
            max_pages: Optional safety cap on total pages to fetch.
        """
        page = 1
        while max_pages is None or page <= max_pages:
            items = fetch_page(page)
            if not items:
                break

            for item in items:
                item_date = extract_date(item)
                if self.is_after_window(item_date, end_date):
                    continue
                if self.is_before_window(item_date, start_date):
                    return  # stop iteration entirely
                yield item
                self.throttle()

            page += 1
            self.throttle()

    def resolve_date_window(self, default_lookback_days: int) -> tuple[date, date]:
        start_date = self.settings.capture_start_date
        end_date = self.settings.capture_end_date

        if start_date and end_date:
            return start_date, end_date
        if start_date:
            return start_date, start_date
        if end_date:
            return end_date, end_date

        today = date.today()
        return today - timedelta(days=default_lookback_days), today

    def is_after_window(self, value: date | None, end_date: date) -> bool:
        return value is not None and value > end_date

    def is_before_window(self, value: date | None, start_date: date) -> bool:
        return value is not None and value < start_date

    def hash_payload(self, payload: dict | str) -> str:
        if isinstance(payload, dict):
            serialized = json.dumps(payload, sort_keys=True, ensure_ascii=True)
        else:
            serialized = payload
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _build_payload(self, record: NormalizedRecord) -> RawPayload:
        payload = record.model_dump_json()
        return RawPayload(
            source=record.source,
            source_record_id=record.source_record_id,
            payload_type="normalized_record",
            payload=payload,
            payload_hash=self.hash_payload(payload),
        )


def build_source_registry(settings: Settings) -> dict[str, BaseSource]:
    from .cde import CDESource
    from .fda import FDASource
    from .china_drug_trials import ChinaDrugTrialsSource
    from .chictr import ChiCTRSource
    from .clinicaltrials_gov import ClinicalTrialsGovSource
    from .eu_ctis import EUCtisSource
    from .nmpa_innovation_drug import NMPAInnovationDrugSource
    from .nmpa_approval import NMPAApprovalSource

    sources: Sequence[type[BaseSource]] = (
        ClinicalTrialsGovSource,
        EUCtisSource,
        FDASource,
        ChinaDrugTrialsSource,
        ChiCTRSource,
        CDESource,
        NMPAApprovalSource,
        NMPAInnovationDrugSource,
    )
    if not settings.enable_nmpa_approval:
        sources = tuple(
            source_class
            for source_class in sources
            if source_class is not NMPAApprovalSource
        )
    return {source_class.source_name: source_class(settings) for source_class in sources}
