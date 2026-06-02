from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from clinical_monitor.sources.date_parsers import parse_us_date

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource


BASE_URL = "https://www.fda.gov"
DEFAULT_LOOKBACK_DAYS = 1


@dataclass(frozen=True)
class _FeedConfig:
    feed_name: str
    page_url: str
    page_label: str
    date_column: str


class FDASource(BaseSource):
    source_name = "fda"

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)

        with self.get_client() as client:
            for feed in self._feeds():
                response = self.request_with_retry(client, "GET", feed.page_url)
                html = response.text
                page_updated = self._extract_content_current_date(html)

                for row in self._parse_feed_rows(feed, html):
                    event_date = row.get("event_date")
                    if self.is_after_window(event_date, end_date):
                        continue
                    if self.is_before_window(event_date, start_date):
                        continue
                    yield self._map_row(feed, row, page_updated)

    def _feeds(self) -> tuple[_FeedConfig, ...]:
        return (
            _FeedConfig(
                feed_name="oncology_notifications",
                page_url=(
                    "https://www.fda.gov/drugs/resources-information-approved-drugs/"
                    "oncology-cancerhematologic-malignancies-approval-notifications"
                ),
                page_label="Oncology Approval Notification",
                date_column="Date",
            ),
            _FeedConfig(
                feed_name="ongoing_cancer_accelerated_approvals",
                page_url=(
                    "https://www.fda.gov/drugs/resources-information-approved-drugs/"
                    "ongoing-cancer-accelerated-approvals"
                ),
                page_label="Ongoing Cancer Accelerated Approval",
                date_column="AA Date",
            ),
            _FeedConfig(
                feed_name="verified_cancer_accelerated_approvals",
                page_url=(
                    "https://www.fda.gov/drugs/resources-information-approved-drugs/"
                    "verified-clinical-benefit-cancer-accelerated-approvals"
                ),
                page_label="Verified Clinical Benefit",
                date_column="Traditional Approval Date",
            ),
            _FeedConfig(
                feed_name="withdrawn_cancer_accelerated_approvals",
                page_url=(
                    "https://www.fda.gov/drugs/resources-information-approved-drugs/"
                    "withdrawn-cancer-accelerated-approvals"
                ),
                page_label="Withdrawn Cancer Accelerated Approval",
                date_column="Withdrawal Date 1",
            ),
            _FeedConfig(
                feed_name="other_cancer_accelerated_approvals",
                page_url=(
                    "https://www.fda.gov/drugs/resources-information-approved-drugs/"
                    "other-cancer-accelerated-approvals"
                ),
                page_label="Other Cancer Accelerated Approval",
                date_column="Accelerated Approval Date",
            ),
        )

    def _parse_feed_rows(self, feed: _FeedConfig, html: str) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        table = soup.select_one("table")
        if table is None:
            return []

        headers = [
            self._normalize_header(th.get_text(" ", strip=True))
            for th in table.select("thead th")
        ]
        rows: list[dict] = []
        for table_row in table.select("tbody tr"):
            cells = table_row.find_all(["td", "th"], recursive=False)
            if len(cells) != len(headers):
                continue

            row: dict[str, str | date | None] = {}
            for header, cell in zip(headers, cells):
                row[header] = cell.get_text(" ", strip=True)

            first_link = table_row.select_one("a[href]")
            row["detail_url"] = (
                urljoin(BASE_URL, first_link.get("href", ""))
                if first_link
                else feed.page_url
            )
            row["event_date"] = parse_us_date(row.get(feed.date_column))
            rows.append(row)
        return rows

    def _map_row(
        self,
        feed: _FeedConfig,
        row: dict,
        page_updated: date | None,
    ) -> NormalizedRecord:
        detail_url = row.get("detail_url") or feed.page_url
        detail_slug = self._detail_slug(str(detail_url))
        title = self._build_title(feed, row)
        drug = self._extract_drug_name(feed, row)
        indication = self._extract_indication(feed, row)
        summary = self._build_summary(feed, row)
        event_date = row.get("event_date")

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=f"{feed.feed_name}:{detail_slug}",
            registry_number=None,
            disclosure_number=None,
            title=title,
            drug=drug,
            indication=indication,
            protocol_summary=summary,
            sponsor=None,
            first_published_date=event_date,
            last_updated_date=page_updated or event_date,
            detail_url=str(detail_url),
            raw_hash=self.hash_payload(
                {
                    "feed": feed.feed_name,
                    "title": title,
                    "drug": drug,
                    "indication": indication,
                    "summary": summary,
                    "event_date": event_date.isoformat() if event_date else None,
                    "detail_url": detail_url,
                }
            ),
        )

    def _build_title(self, feed: _FeedConfig, row: dict) -> str:
        if feed.feed_name == "oncology_notifications":
            return str(row.get("Webpage") or feed.page_label)
        drug = self._extract_drug_name(feed, row)
        indication = self._extract_indication(feed, row)
        if drug and indication:
            return f"{feed.page_label}: {drug} - {indication}"
        if drug:
            return f"{feed.page_label}: {drug}"
        return feed.page_label

    def _extract_drug_name(self, feed: _FeedConfig, row: dict) -> str | None:
        if feed.feed_name == "oncology_notifications":
            return self._extract_drug_from_text(str(row.get("Description") or ""))
        return self._clean_value(str(row.get("Drug Name") or ""))

    def _extract_indication(self, feed: _FeedConfig, row: dict) -> str | None:
        if feed.feed_name == "oncology_notifications":
            return self._clean_value(str(row.get("Description") or ""))
        return self._clean_value(
            str(
                row.get("Accelerated Approval (AA) Indication")
                or row.get("Accelerated Approval Indication")
                or ""
            )
        )

    def _build_summary(self, feed: _FeedConfig, row: dict) -> str | None:
        parts: list[str] = [feed.page_label]
        if feed.feed_name == "oncology_notifications":
            return self._clean_value(str(row.get("Description") or ""))

        accelerated_date = row.get("AA Date") or row.get("Accelerated Approval Date")
        if accelerated_date:
            parts.append(f"Accelerated approval date: {accelerated_date}")

        if feed.feed_name == "ongoing_cancer_accelerated_approvals":
            requirement = self._clean_value(
                str(row.get("AA Post-Marketing Requirement") or "")
            )
            projected_completion = self._clean_value(
                str(row.get("Original Projected Completion 1") or "")
            )
            if requirement:
                parts.append(f"Post-marketing requirement: {requirement}")
            if projected_completion:
                parts.append(
                    f"Original projected completion: {projected_completion}"
                )
        elif feed.feed_name == "verified_cancer_accelerated_approvals":
            traditional_date = self._clean_value(
                str(row.get("Traditional Approval Date") or "")
            )
            if traditional_date:
                parts.append(f"Traditional approval date: {traditional_date}")
        elif feed.feed_name == "withdrawn_cancer_accelerated_approvals":
            withdrawal_date = self._clean_value(str(row.get("Withdrawal Date 1") or ""))
            if withdrawal_date:
                parts.append(f"Withdrawal date: {withdrawal_date}")
        elif feed.feed_name == "other_cancer_accelerated_approvals":
            status = self._clean_value(str(row.get("Current Status 1") or ""))
            if status:
                parts.append(f"Current status: {status}")

        return " | ".join(part for part in parts if part)

    def _normalize_header(self, value: str) -> str:
        return " ".join(value.replace("\xa0", " ").split())

    def _extract_content_current_date(self, html: str) -> date | None:
        soup = BeautifulSoup(html, "lxml")
        time_tag = soup.select_one("time")
        if time_tag is None:
            return None
        return parse_us_date(time_tag.get_text(" ", strip=True))

    def _parse_us_date(self, value: str | None) -> date | None:
        return parse_us_date(value)

    def _clean_value(self, value: str | None) -> str | None:
        if not value:
            return None
        cleaned = " ".join(value.split())
        return cleaned or None

    def _extract_drug_from_text(self, description: str) -> str | None:
        marker = "approved "
        if marker in description:
            after_marker = description.split(marker, 1)[1]
            drug_part = after_marker.split("(", 1)[0].strip(" ,.")
            return drug_part or None
        return None

    def _detail_slug(self, detail_url: str) -> str:
        path = urlparse(detail_url).path.rstrip("/")
        if not path:
            return self.hash_payload(detail_url)
        return path.rsplit("/", 1)[-1]
