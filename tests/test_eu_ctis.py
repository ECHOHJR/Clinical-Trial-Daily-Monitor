from __future__ import annotations

from datetime import date

from clinical_monitor.config import Settings
from clinical_monitor.sources.eu_ctis import EUCtisSource


def test_map_trial_extracts_expected_fields() -> None:
    source = EUCtisSource(Settings())
    trial = {
        "ctNumber": "2025-000001-00-00",
        "ctTitle": "Public trial title",
        "conditions": "Condition A",
        "sponsor": "List Sponsor",
        "product": "List Product",
        "trialPhase": "Therapeutic confirmatory  (Phase III)",
        "primaryEndPoint": "List Primary Endpoint",
        "lastPublicationUpdate": "09/05/2026",
        "lastUpdated": "08/05/2026",
    }
    detail = {
        "ctNumber": "2025-000001-00-00",
        "decisionDate": "2026-05-08T10:15:00.000",
        "publishDate": "2026-05-09T03:32:45.826012022",
        "authorizedApplication": {
            "authorizedPartI": {
                "products": [{"name": "Detailed Product"}],
                "sponsors": [
                    {"organisation": {"name": "Detailed Sponsor"}},
                ],
                "trialDetails": {
                    "clinicalTrialIdentifiers": {
                        "fullTitle": "Detailed trial title",
                    },
                    "trialInformation": {
                        "medicalCondition": {
                            "partIMedicalConditions": [
                                {"medicalCondition": "Condition A"},
                                {"medicalCondition": "Condition B"},
                            ]
                        },
                        "trialObjective": {
                            "mainObjective": "Main objective text",
                        },
                        "endPoint": {
                            "primaryEndPoints": [
                                {"endPoint": "Primary endpoint 1"},
                                {"endPoint": "Primary endpoint 2"},
                            ],
                            "secondaryEndPoints": [
                                {"endPoint": "Secondary endpoint 1"},
                            ],
                        },
                    },
                },
            }
        },
    }

    record = source._map_trial(trial, detail)

    assert record.source == "eu_ctis"
    assert record.source_record_id == "2025-000001-00-00"
    assert record.registry_number == "2025-000001-00-00"
    assert record.title == "Detailed trial title"
    assert record.drug == "Detailed Product"
    assert record.indication == "Condition A | Condition B"
    assert record.protocol_summary == "Main objective text"
    assert record.study_phase == "Therapeutic confirmatory  (Phase III)"
    assert record.primary_endpoint == "Primary endpoint 1 | Primary endpoint 2"
    assert record.secondary_endpoint == "Secondary endpoint 1"
    assert record.sponsor == "Detailed Sponsor"
    assert record.first_published_date == date(2026, 5, 9)
    assert record.last_updated_date == date(2026, 5, 8)
    assert record.detail_url == "https://euclinicaltrials.eu/ctis-public/view/2025-000001-00-00?lang=en"
    assert record.raw_hash


def test_map_trial_falls_back_to_list_fields_when_detail_is_sparse() -> None:
    source = EUCtisSource(Settings())
    trial = {
        "ctNumber": "2025-000002-00-00",
        "ctTitle": "Fallback public title",
        "conditions": "Fallback condition",
        "sponsor": "Fallback sponsor",
        "product": "Fallback product",
        "trialPhase": "Phase I",
        "primaryEndPoint": "Fallback primary endpoint",
        "lastPublicationUpdate": "09/05/2026",
        "lastUpdated": "08/05/2026",
    }
    detail = {
        "ctNumber": "2025-000002-00-00",
        "authorizedApplication": {"authorizedPartI": {"trialDetails": {"trialInformation": {}}}},
    }

    record = source._map_trial(trial, detail)

    assert record.title == "Fallback public title"
    assert record.drug == "Fallback product"
    assert record.indication == "Fallback condition"
    assert record.study_phase == "Phase I"
    assert record.primary_endpoint == "Fallback primary endpoint"
    assert record.sponsor == "Fallback sponsor"
    assert record.first_published_date == date(2026, 5, 9)
    assert record.last_updated_date == date(2026, 5, 8)