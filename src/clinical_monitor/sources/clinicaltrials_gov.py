from __future__ import annotations

from datetime import date
from typing import Iterable

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource
from clinical_monitor.sources.date_parsers import parse_iso_date


API_URL = "https://clinicaltrials.gov/api/v2/studies"
DETAIL_URL_TEMPLATE = "https://clinicaltrials.gov/study/{nct_id}"
DEFAULT_LOOKBACK_DAYS = 1
PAGE_SIZE = 100
FIELDS = (
    "NCTId,BriefTitle,OfficialTitle,Condition,InterventionName,InterventionType,"
    "LeadSponsorName,BriefSummary,DetailedDescription,PrimaryOutcomeMeasure,"
    "PrimaryOutcomeTimeFrame,SecondaryOutcomeMeasure,SecondaryOutcomeTimeFrame,"
    "StudyFirstPostDate,LastUpdatePostDate,Phase"
)


class ClinicalTrialsGovSource(BaseSource):
    source_name = "clinicaltrials_gov"

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)
        next_page_token: str | None = None
        should_continue = True

        with self.get_client() as client:
            while should_continue:
                params = {
                    "pageSize": str(PAGE_SIZE),
                    "fields": FIELDS,
                    "sort": "StudyFirstPostDate:desc",
                }
                if next_page_token:
                    params["pageToken"] = next_page_token

                response = self.request_with_retry(client, "GET", API_URL, params=params)
                payload = response.json()

                studies = payload.get("studies", [])
                if not studies:
                    break

                for study in studies:
                    record = self._map_study(study)
                    if self.is_after_window(record.first_published_date, end_date):
                        continue
                    if self.is_before_window(record.first_published_date, start_date):
                        should_continue = False
                        break
                    yield record

                next_page_token = payload.get("nextPageToken")
                if not next_page_token:
                    break
                self.throttle()

    def _map_study(self, study: dict) -> NormalizedRecord:
        protocol = study.get("protocolSection", {})
        identification = protocol.get("identificationModule", {})
        status = protocol.get("statusModule", {})
        sponsor_module = protocol.get("sponsorCollaboratorsModule", {})
        description = protocol.get("descriptionModule", {})
        conditions_module = protocol.get("conditionsModule", {})
        interventions_module = protocol.get("armsInterventionsModule", {})
        design_module = protocol.get("designModule", {})
        outcomes_module = protocol.get("outcomesModule", {})

        nct_id = identification.get("nctId", "")
        first_posted = parse_iso_date(
            status.get("studyFirstPostDateStruct", {}).get("date")
        )
        last_updated = parse_iso_date(
            status.get("lastUpdatePostDateStruct", {}).get("date")
        )

        interventions = interventions_module.get("interventions", [])
        drug_names = [
            item.get("name", "")
            for item in interventions
            if item.get("type") == "DRUG" and item.get("name")
        ]
        if not drug_names:
            drug_names = [item.get("name", "") for item in interventions if item.get("name")]

        primary_outcomes = outcomes_module.get("primaryOutcomes", [])
        secondary_outcomes = outcomes_module.get("secondaryOutcomes", [])

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=nct_id,
            registry_number=nct_id,
            title=identification.get("officialTitle") or identification.get("briefTitle") or nct_id,
            drug=self._join_values(drug_names),
            indication=self._join_values(conditions_module.get("conditions", [])),
            protocol_summary=(
                description.get("briefSummary")
                or description.get("detailedDescription")
            ),
            study_phase=self._join_values(design_module.get("phases", [])),
            primary_endpoint=self._join_outcomes(primary_outcomes),
            secondary_endpoint=self._join_outcomes(secondary_outcomes),
            sponsor=sponsor_module.get("leadSponsor", {}).get("name"),
            first_published_date=first_posted,
            last_updated_date=last_updated,
            detail_url=DETAIL_URL_TEMPLATE.format(nct_id=nct_id),
            raw_hash=self.hash_payload(study),
        )

    def _parse_date(self, value: str | None) -> date | None:
        return parse_iso_date(value)

    def _join_values(self, values: list[str]) -> str | None:
        cleaned = [value.strip() for value in values if value and value.strip()]
        if not cleaned:
            return None
        return " | ".join(cleaned)

    def _join_outcomes(self, outcomes: list[dict]) -> str | None:
        parts: list[str] = []
        for outcome in outcomes:
            measure = (outcome.get("measure") or "").strip()
            time_frame = (outcome.get("timeFrame") or "").strip()
            if measure and time_frame:
                parts.append(f"{measure} ({time_frame})")
            elif measure:
                parts.append(measure)
        if not parts:
            return None
        return " | ".join(parts)
