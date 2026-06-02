from __future__ import annotations

from datetime import date

from clinical_monitor.config import Settings
from clinical_monitor.sources.clinicaltrials_gov import ClinicalTrialsGovSource, FIELDS


def test_fields_include_phase() -> None:
    assert "Phase" in FIELDS


def test_map_study_extracts_expected_fields() -> None:
    source = ClinicalTrialsGovSource(Settings())
    study = {
        "protocolSection": {
            "identificationModule": {
                "nctId": "NCT00000001",
                "briefTitle": "Brief title",
                "officialTitle": "Official title",
            },
            "statusModule": {
                "studyFirstPostDateStruct": {"date": "2026-05-08"},
                "lastUpdatePostDateStruct": {"date": "2026-05-09"},
            },
            "sponsorCollaboratorsModule": {
                "leadSponsor": {"name": "Example Sponsor"},
            },
            "descriptionModule": {
                "briefSummary": "Brief summary text",
            },
            "designModule": {
                "phases": ["PHASE1", "PHASE2"],
            },
            "conditionsModule": {
                "conditions": ["Condition A", "Condition B"],
            },
            "armsInterventionsModule": {
                "interventions": [
                    {"type": "DRUG", "name": "Drug A"},
                    {"type": "DEVICE", "name": "Device B"},
                ]
            },
            "outcomesModule": {
                "primaryOutcomes": [
                    {"measure": "Primary Measure", "timeFrame": "30 days"}
                ],
                "secondaryOutcomes": [
                    {"measure": "Secondary Measure", "timeFrame": "60 days"}
                ],
            },
        }
    }

    record = source._map_study(study)

    assert record.source == "clinicaltrials_gov"
    assert record.source_record_id == "NCT00000001"
    assert record.registry_number == "NCT00000001"
    assert record.title == "Official title"
    assert record.drug == "Drug A"
    assert record.indication == "Condition A | Condition B"
    assert record.protocol_summary == "Brief summary text"
    assert record.study_phase == "PHASE1 | PHASE2"
    assert record.primary_endpoint == "Primary Measure (30 days)"
    assert record.secondary_endpoint == "Secondary Measure (60 days)"
    assert record.sponsor == "Example Sponsor"
    assert record.first_published_date == date(2026, 5, 8)
    assert record.last_updated_date == date(2026, 5, 9)
    assert record.detail_url == "https://clinicaltrials.gov/study/NCT00000001"
    assert record.raw_hash


def test_map_study_falls_back_to_any_intervention_name_when_no_drug_exists() -> None:
    source = ClinicalTrialsGovSource(Settings())
    study = {
        "protocolSection": {
            "identificationModule": {
                "nctId": "NCT00000002",
                "briefTitle": "Fallback title",
            },
            "statusModule": {},
            "armsInterventionsModule": {
                "interventions": [
                    {"type": "DEVICE", "name": "Device Only"},
                ]
            },
            "outcomesModule": {},
        }
    }

    record = source._map_study(study)

    assert record.title == "Fallback title"
    assert record.drug == "Device Only"
    assert record.study_phase is None
    assert record.primary_endpoint is None
    assert record.secondary_endpoint is None