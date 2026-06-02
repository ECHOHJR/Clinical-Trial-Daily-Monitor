from __future__ import annotations

from datetime import date
from pathlib import Path
import re
from typing import Iterable
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from clinical_monitor.models import NormalizedRecord

from .nmpa_approval import BASE_URL, DEFAULT_LOOKBACK_DAYS, NMPAApprovalSource


LIST_URL = "https://www.nmpa.gov.cn/yaopin/index.html"
DETAIL_PATH_PATTERN = re.compile(r"/zhuanti/cxylqx/cxypxx/\d+\.html$")
LIST_DATE_PATTERN = re.compile(r"\((\d{4})-(\d{2})-(\d{2})\)")
TITLE_DRUG_PATTERN = re.compile(r"批准(?P<drug>.+?)上市")
INDICATION_PATTERN = re.compile(r"适用于(?P<indication>.+?患者)")
SPONSOR_PATTERN = re.compile(r"批准(?P<sponsor>.+?)申报的")


class NMPAInnovationDrugSource(NMPAApprovalSource):
    source_name = "nmpa_innovation_drug"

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
            yield self._map_item(item, detail, detail_html)
            self.throttle()

    def _parse_list_items(self, html: str) -> list[dict[str, str | date]]:
        soup = BeautifulSoup(html, "lxml")
        items: list[dict[str, str | date]] = []
        seen: set[str] = set()

        for item in soup.select(".py-list-box li"):
            link = item.select_one("a[href]")
            date_node = item.select_one("span")
            if link is None or date_node is None:
                continue

            title = self._clean_text(link.get_text(" ", strip=True))
            href = link.get("href", "")
            if not title or not href:
                continue

            detail_url = urljoin(LIST_URL, href)
            if DETAIL_PATH_PATTERN.search(urlparse(detail_url).path) is None:
                continue

            published_date = self._extract_list_date(date_node.get_text(" ", strip=True))
            detail_slug = self._detail_slug(detail_url)
            if published_date is None or detail_slug in seen:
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
            soup.select_one('meta[name="ArticleTitle"]') and soup.select_one('meta[name="ArticleTitle"]').get("content")
        ) or self._clean_text((soup.select_one("h2.title") or soup.select_one("title") or soup.new_tag("span")).get_text(" ", strip=True))

        published_date = self._extract_meta_date(
            soup.select_one('meta[name="PubDate"]') and soup.select_one('meta[name="PubDate"]').get("content")
        )

        content_node = soup.select_one(".text")
        content_text = self._clean_multiline_text(content_node.get_text("\n", strip=True) if content_node else None)

        sponsor = self._extract_match(SPONSOR_PATTERN, content_text)
        indication = self._extract_match(INDICATION_PATTERN, content_text)
        drug = self._extract_match(TITLE_DRUG_PATTERN, title)

        return {
            "title": title,
            "published_date": published_date,
            "content_text": content_text,
            "drug": drug,
            "sponsor": sponsor,
            "indication": indication,
        }

    def _map_item(
        self,
        item: dict[str, str | date],
        detail: dict[str, object],
        detail_html: str,
    ) -> NormalizedRecord:
        detail_url = str(item["detail_url"])
        published_date = detail.get("published_date") if isinstance(detail.get("published_date"), date) else item["published_date"]
        return NormalizedRecord(
            source=self.source_name,
            source_record_id=self._detail_slug(detail_url),
            title=str(detail.get("title") or item["title"]),
            drug=str(detail.get("drug")) if detail.get("drug") else None,
            indication=str(detail.get("indication")) if detail.get("indication") else None,
            protocol_summary=str(detail.get("content_text")) if detail.get("content_text") else None,
            sponsor=str(detail.get("sponsor")) if detail.get("sponsor") else None,
            first_published_date=published_date if isinstance(published_date, date) else None,
            last_updated_date=published_date if isinstance(published_date, date) else None,
            detail_url=detail_url,
            raw_hash=self.hash_payload(detail_html),
        )

    def _extract_list_date(self, text: str | None) -> date | None:
        if not text:
            return None
        match = LIST_DATE_PATTERN.search(text)
        if match is None:
            return None
        year, month, day = match.groups()
        return date(int(year), int(month), int(day))

    def _extract_meta_date(self, text: str | None) -> date | None:
        cleaned = self._clean_text(text)
        if not cleaned:
            return None
        iso_candidate = cleaned[:10]
        try:
            return date.fromisoformat(iso_candidate)
        except ValueError:
            pass
        return self._extract_date(cleaned)

    def _extract_match(self, pattern: re.Pattern[str], value: str | None) -> str | None:
        cleaned = self._clean_text(value)
        if not cleaned:
            return None
        match = pattern.search(cleaned)
        if match is None:
            return None
        return self._clean_text(match.group(1))