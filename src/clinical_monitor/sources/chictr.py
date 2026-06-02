from __future__ import annotations

import re
from datetime import date
from typing import Iterable

from bs4 import BeautifulSoup

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource


from clinical_monitor.constants import DEFAULT_USER_AGENT, STEALTH_SCRIPT
from clinical_monitor.sources.date_parsers import parse_iso_date, parse_slash_date


HOME_URL = "https://www.chictr.org.cn/searchproj.html"
BASE_URL = "https://www.chictr.org.cn"
DETAIL_URL_TEMPLATE = "https://www.chictr.org.cn/showproj.html?proj={project_id}"
DEFAULT_LOOKBACK_DAYS = 1


class ChiCTRSource(BaseSource):
    source_name = "chictr"

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)
        current_page = 1
        should_continue = True

        with self.get_client() as client:
            while should_continue:
                list_html = self._fetch_list_html(client, current_page)
                rows, total_pages = self._parse_list_html(list_html)
                if not rows:
                    break

                for row in rows:
                    if self.is_after_window(row["registration_date"], end_date):
                        continue
                    if self.is_before_window(row["registration_date"], start_date):
                        should_continue = False
                        break

                    detail_html = self._fetch_detail_html(client, row["project_id"])
                    yield self._map_record(row, detail_html)
                    self.throttle()

                if not should_continue or current_page >= total_pages:
                    break

                current_page += 1
                self.throttle()

    def _fetch_list_html(self, client, current_page: int) -> str:
        path = f"/searchproj.html?page={current_page}&btngo=btn"
        return self._fetch_html(client, path)

    def _fetch_detail_html(self, client, project_id: str) -> str:
        path = f"/showproj.html?proj={project_id}"
        return self._fetch_html(client, path)

    def _fetch_html(self, client, path: str) -> str:
        response = self.request_with_retry(
            client,
            "GET",
            f"{BASE_URL}{path}",
            headers={"Referer": HOME_URL, "User-Agent": DEFAULT_USER_AGENT},
        )
        return response.text

    def _parse_list_html(self, html: str) -> tuple[list[dict], int]:
        soup = BeautifulSoup(html, "lxml")
        rows: list[dict] = []

        for table_row in soup.select("table tr"):
            cells = table_row.find_all("td")
            if len(cells) < 5:
                continue

            detail_link = cells[2].select_one("a[href*='showproj.html?proj=']")
            if not detail_link:
                continue

            match = re.search(r"proj=(\d+)", detail_link.get("href", ""))
            if not match:
                continue

            registry_number = cells[1].get_text(" ", strip=True)
            title = detail_link.get_text(" ", strip=True)
            sponsor = cells[2].find("p").get_text(" ", strip=True) if cells[2].find("p") else None
            study_type = cells[3].get_text(" ", strip=True)
            registration_date = parse_slash_date(cells[4].get_text(" ", strip=True))

            rows.append(
                {
                    "project_id": match.group(1),
                    "registry_number": registry_number,
                    "title": title,
                    "sponsor": sponsor,
                    "study_type": study_type,
                    "registration_date": registration_date,
                }
            )

        total_pages = 1
        page_text = soup.get_text(" ", strip=True)
        page_match = re.search(r"共\s*(\d+)\s*页", page_text)
        if page_match:
            total_pages = int(page_match.group(1))

        return rows, total_pages

    def _map_record(self, row: dict, detail_html: str) -> NormalizedRecord:
        fields = self._extract_detail_fields(detail_html)
        display_title = fields.get("注册题目") or row["title"]
        scientific_title = fields.get("研究课题的正式科学名称")
        disease = fields.get("研究疾病")
        intervention = self._extract_intervention_summary(fields.get("干预措施"))
        drug = self._extract_drug_name(display_title, scientific_title, intervention)
        registration_date = parse_iso_date(fields.get("注册时间")) or row["registration_date"]
        updated_date = parse_iso_date(fields.get("最近更新日期")) or registration_date

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=row["registry_number"],
            registry_number=row["registry_number"],
            title=display_title or scientific_title or row["title"],
            drug=drug,
            indication=disease,
            protocol_summary=fields.get("研究目的") or scientific_title,
            study_phase=fields.get("Study phase"),
            primary_endpoint=fields.get("主要结局指标"),
            secondary_endpoint=fields.get("次要结局指标"),
            sponsor=fields.get("研究实施负责（组长）单位") or row["sponsor"],
            first_published_date=registration_date,
            last_updated_date=updated_date,
            detail_url=DETAIL_URL_TEMPLATE.format(project_id=row["project_id"]),
            raw_hash=self.hash_payload(detail_html),
        )

    def _extract_detail_fields(self, html: str) -> dict[str, str]:
        soup = BeautifulSoup(html, "lxml")
        fields: dict[str, str] = {}

        for table_row in soup.select("table tr"):
            cells = table_row.find_all("td")
            if len(cells) == 2:
                label = self._normalize_label(cells[0].get_text("\n", strip=True))
                value = self._clean_value(cells[1].get_text("\n", strip=True))
                if label and value:
                    fields.setdefault(label, value)
            elif len(cells) == 4:
                for index in (0, 2):
                    label = self._normalize_label(cells[index].get_text("\n", strip=True))
                    value = self._clean_value(cells[index + 1].get_text("\n", strip=True))
                    if label and value:
                        fields.setdefault(label, value)

        return fields

    def _normalize_label(self, raw_label: str) -> str:
        if not raw_label:
            return ""
        first_line = raw_label.split("\n", 1)[0].strip()
        first_line = first_line.replace("：", "").replace(":", "")
        return first_line

    def _clean_value(self, raw_value: str) -> str:
        return re.sub(r"\s+", " ", raw_value).strip()

    def _extract_intervention_summary(self, value: str | None) -> str | None:
        if not value:
            return None
        match = re.search(r"干预措施：\s*(.*?)\s*(?:干预措施代码：|Intervention：|$)", value)
        if match:
            return self._clean_value(match.group(1))
        return self._clean_value(value)

    def _extract_drug_name(
        self,
        display_title: str | None,
        scientific_title: str | None,
        intervention: str | None,
    ) -> str | None:
        for title in (display_title, scientific_title):
            if not title:
                continue
            match = re.match(r"^(.{1,80}?)治疗", title)
            if match:
                return self._clean_value(match.group(1))
        return intervention

    # Backward-compatible wrappers that delegate to shared date_parsers.
    def _parse_slash_date(self, value: str | None) -> date:
        return parse_slash_date(value)

    def _parse_iso_date(self, value: str | None) -> date | None:
        return parse_iso_date(value)
