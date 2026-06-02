from __future__ import annotations

from datetime import date
from typing import Iterable

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import BaseSource
from clinical_monitor.sources.date_parsers import parse_iso_date


SEARCH_URL = "https://euclinicaltrials.eu/ctis-public-api/search"
RETRIEVE_URL_TEMPLATE = "https://euclinicaltrials.eu/ctis-public-api/retrieve/{trial_number}"
DETAIL_URL_TEMPLATE = "https://euclinicaltrials.eu/ctis-public/view/{trial_number}?lang=en"
DEFAULT_LOOKBACK_DAYS = 1
PAGE_SIZE = 100


def _empty_search_criteria() -> dict[str, None]:
    return {
        "containAll": None,
        "containAny": None,
        "containNot": None,
        "title": None,
        "number": None,
        "status": None,
        "medicalCondition": None,
        "sponsor": None,
        "endPoint": None,
        "productName": None,
        "productRole": None,
        "populationType": None,
        "orphanDesignation": None,
        "msc": None,
        "ageGroupCode": None,
        "therapeuticAreaCode": None,
        "trialPhaseCode": None,
        "sponsorTypeCode": None,
        "gender": None,
        "eeaStartDateFrom": None,
        "eeaStartDateTo": None,
        "eeaEndDateFrom": None,
        "eeaEndDateTo": None,
        "protocolCode": None,
        "rareDisease": None,
        "pip": None,
        "haveOrphanDesignation": None,
        "hasStudyResults": None,
        "hasClinicalStudyReport": None,
        "isLowIntervention": None,
        "hasSeriousBreach": None,
        "hasUnexpectedEvent": None,
        "hasUrgentSafetyMeasure": None,
        "isTransitioned": None,
        "eudraCtCode": None,
        "trialRegion": None,
        "vulnerablePopulation": None,
        "mscStatus": None,
    }


class EUCtisSource(BaseSource):
    source_name = "eu_ctis"

    def fetch_records(self) -> Iterable[NormalizedRecord]:
        start_date, end_date = self.resolve_date_window(DEFAULT_LOOKBACK_DAYS)
        page = 1
        should_continue = True

        with self.get_client() as client:
            while should_continue:
                payload = {
                    "pagination": {"page": page, "size": PAGE_SIZE},
                    "sort": {"property": "lastPublicationUpdate", "direction": "DESC"},
                    "searchCriteria": _empty_search_criteria(),
                }
                response = self.request_with_retry(client, "POST", SEARCH_URL, json=payload)
                search_data = response.json()

                trials = search_data.get("data", [])
                if not trials:
                    break

                for trial in trials:
                    publication_date = self._parse_list_date(trial.get("lastPublicationUpdate"))
                    if self.is_after_window(publication_date, end_date):
                        continue
                    if self.is_before_window(publication_date, start_date):
                        should_continue = False
                        break

                    detail = self._fetch_detail(client, trial["ctNumber"])
                    yield self._map_trial(trial, detail)
                    self.throttle()

                pagination = search_data.get("pagination", {})
                if not pagination.get("nextPage"):
                    break
                page += 1

    def _fetch_detail(self, client, trial_number: str) -> dict:
        response = self.request_with_retry(
            client, "GET", RETRIEVE_URL_TEMPLATE.format(trial_number=trial_number),
        )
        return response.json()

    def _map_trial(self, trial: dict, detail: dict) -> NormalizedRecord:
        authorized_part = detail.get("authorizedApplication", {}).get("authorizedPartI", {})
        trial_details = authorized_part.get("trialDetails", {})
        identifiers = trial_details.get("clinicalTrialIdentifiers", {})
        trial_info = trial_details.get("trialInformation", {})
        objectives = trial_info.get("trialObjective", {})
        endpoints = trial_info.get("endPoint", {})

        trial_number = detail.get("ctNumber") or trial.get("ctNumber")
        title = (
            identifiers.get("fullTitle")
            or identifiers.get("publicTitle")
            or trial.get("ctTitle")
            or trial_number
        )
        publish_date = parse_iso_date(detail.get("publishDate"))
        last_updated = parse_iso_date(detail.get("decisionDate")) or self._parse_list_date(
            trial.get("lastUpdated")
        )

        return NormalizedRecord(
            source=self.source_name,
            source_record_id=trial_number,
            registry_number=trial_number,
            title=title,
            drug=self._extract_product(trial, authorized_part),
            indication=self._extract_condition(trial, trial_info),
            protocol_summary=objectives.get("mainObjective") or trial.get("ctTitle"),
            study_phase=trial.get("trialPhase"),
            primary_endpoint=self._join_endpoint_values(endpoints.get("primaryEndPoints", []), "endPoint")
            or trial.get("primaryEndPoint"),
            secondary_endpoint=self._join_endpoint_values(
                endpoints.get("secondaryEndPoints", []), "endPoint"
            ),
            sponsor=self._extract_sponsor(trial, authorized_part),
            first_published_date=publish_date or self._parse_list_date(trial.get("lastPublicationUpdate")),
            last_updated_date=last_updated,
            detail_url=DETAIL_URL_TEMPLATE.format(trial_number=trial_number),
            raw_hash=self.hash_payload(detail),
        )

    def _extract_product(self, trial: dict, authorized_part: dict) -> str | None:
        products = authorized_part.get("products", [])
        names: list[str] = []
        for product in products:
            for key in ("name", "productName", "medicineName"):
                value = product.get(key)
                if value:
                    names.append(str(value))
        if not names and trial.get("product"):
            names.append(trial["product"])
        return self._join_values(names)

    def _extract_condition(self, trial: dict, trial_info: dict) -> str | None:
        medical_condition = trial_info.get("medicalCondition", {})
        conditions = [
            item.get("medicalCondition", "")
            for item in medical_condition.get("partIMedicalConditions", [])
            if item.get("medicalCondition")
        ]
        if not conditions and trial.get("conditions"):
            conditions.append(trial["conditions"])
        return self._join_values(conditions)

    def _extract_sponsor(self, trial: dict, authorized_part: dict) -> str | None:
        sponsors = authorized_part.get("sponsors", [])
        names = [
            sponsor.get("organisation", {}).get("name", "")
            for sponsor in sponsors
            if sponsor.get("organisation", {}).get("name")
        ]
        if not names and trial.get("sponsor"):
            names.append(trial["sponsor"])
        return self._join_values(names)

    def _join_endpoint_values(self, endpoints: list[dict], key: str) -> str | None:
        return self._join_values([item.get(key, "") for item in endpoints])

    def _join_values(self, values: list[str]) -> str | None:
        cleaned = [value.strip() for value in values if value and value.strip()]
        if not cleaned:
            return None
        return " | ".join(cleaned)

    def _parse_list_date(self, value: str | None) -> date | None:
        if not value:
            return None
        day, month, year = value.split("/")
        return date(int(year), int(month), int(day))

    def _parse_iso_date(self, value: str | None) -> date | None:
        return parse_iso_date(value)
