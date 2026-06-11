from __future__ import annotations

import re

from clinical_monitor.config import Settings
from clinical_monitor.exporters.daily_report import _matches_oncology_filter, _passes_sponsor_exclusion_filter
from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import run_cleanup_steps


def _build_record(sponsor: str) -> NormalizedRecord:
    return NormalizedRecord(
        source="eu_ctis",
        source_record_id="test-record",
        title="Test oncology study",
        sponsor=sponsor,
    )


def test_default_sponsor_exclusion_filters_reported_institutional_sponsors() -> None:
    settings = Settings()
    pattern = re.compile(settings.pharma_sponsor_exclude_pattern or "", re.IGNORECASE)

    assert not _passes_sponsor_exclusion_filter(
        _build_record("Alianza Multidisciplinar Para La Investigacion De Los Tumores Genitourinarios Guard"),
        pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Fundacio Sant Joan De Deu"),
        pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("NYU Langone Health"),
        pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Azienda Socio Sanitaria Territoriale degli Spedali Civili di Brescia"),
        pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Hadassah Medical Organization"),
        pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Medizinische Hochschule Brandenburg Theodor Fontane"),
        pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Prostate Cancer Clinical Trials Consortium"),
        pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Istituto Italiano di Tecnologia"),
        pattern,
    )


def test_default_sponsor_exclusion_filters_reported_person_name_sponsors() -> None:
    settings = Settings()
    pattern = re.compile(settings.pharma_sponsor_exclude_pattern or "", re.IGNORECASE)

    assert not _passes_sponsor_exclusion_filter(
        _build_record("prof. dr. Koen Van Laere"),
        pattern,
    )


def test_default_sponsor_exclusion_keeps_pharma_company_sponsor() -> None:
    settings = Settings()
    exclude_pattern = re.compile(settings.pharma_sponsor_exclude_pattern or "", re.IGNORECASE)
    include_pattern = re.compile(settings.pharma_sponsor_include_pattern or "", re.IGNORECASE)

    assert _passes_sponsor_exclusion_filter(
        _build_record("AstraZeneca Pharmaceuticals LP"),
        exclude_pattern,
        include_pattern,
    )
    assert _passes_sponsor_exclusion_filter(
        _build_record("赛诺菲（中国）投资有限公司"),
        exclude_pattern,
        include_pattern,
    )
    assert _passes_sponsor_exclusion_filter(
        _build_record("赛诺菲中国投资公司"),
        exclude_pattern,
        include_pattern,
    )
    assert _passes_sponsor_exclusion_filter(
        _build_record("北京加科思新药研发有限公司"),
        exclude_pattern,
        include_pattern,
    )
    assert _passes_sponsor_exclusion_filter(
        _build_record("上海某创新研发有限公司"),
        exclude_pattern,
        include_pattern,
    )
    assert _passes_sponsor_exclusion_filter(
        _build_record("Pfizer Inc."),
        exclude_pattern,
        include_pattern,
    )
    assert _passes_sponsor_exclusion_filter(
        _build_record("Sanofi SA"),
        exclude_pattern,
        include_pattern,
    )
    assert _passes_sponsor_exclusion_filter(
        _build_record("Novartis AG"),
        exclude_pattern,
        include_pattern,
    )


def test_default_sponsor_exclusion_filters_non_pharma_company_and_public_institution_sponsors() -> None:
    settings = Settings()
    exclude_pattern = re.compile(settings.pharma_sponsor_exclude_pattern or "", re.IGNORECASE)
    include_pattern = re.compile(settings.pharma_sponsor_include_pattern or "", re.IGNORECASE)

    assert not _passes_sponsor_exclusion_filter(
        _build_record("Neptune Medical"),
        exclude_pattern,
        include_pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Dalarna County Council, Sweden"),
        exclude_pattern,
        include_pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("Fondazione IRCCS Policlinico San Matteo di Pavia"),
        exclude_pattern,
        include_pattern,
    )
    assert not _passes_sponsor_exclusion_filter(
        _build_record("MSPU des 3 Provinces"),
        exclude_pattern,
        include_pattern,
    )


def test_chictr_keeps_mixed_institution_and_pharma_sponsor() -> None:
    settings = Settings()
    exclude_pattern = re.compile(settings.pharma_sponsor_exclude_pattern or "", re.IGNORECASE)
    include_pattern = re.compile(settings.pharma_sponsor_include_pattern or "", re.IGNORECASE)
    record = NormalizedRecord(
        source="chictr",
        source_record_id="test-record",
        title="Test oncology study",
        sponsor="Fudan University Shanghai Cancer Center | Jiangsu Hengrui Pharmaceuticals Co., Ltd.",
    )

    assert _passes_sponsor_exclusion_filter(
        record,
        exclude_pattern,
        include_pattern,
    )


def test_non_chictr_still_filters_mixed_institution_and_pharma_sponsor() -> None:
    settings = Settings()
    exclude_pattern = re.compile(settings.pharma_sponsor_exclude_pattern or "", re.IGNORECASE)
    include_pattern = re.compile(settings.pharma_sponsor_include_pattern or "", re.IGNORECASE)
    record = NormalizedRecord(
        source="eu_ctis",
        source_record_id="test-record",
        title="Test oncology study",
        sponsor="Fudan University Shanghai Cancer Center | Jiangsu Hengrui Pharmaceuticals Co., Ltd.",
    )

    assert not _passes_sponsor_exclusion_filter(
        record,
        exclude_pattern,
        include_pattern,
    )


def test_oncology_filter_ignores_tumor_necrosis_factor_false_positive() -> None:
    settings = Settings()
    oncology_pattern = re.compile(settings.oncology_keyword_pattern or "", re.IGNORECASE)
    record = NormalizedRecord(
        source="clinicaltrials_gov",
        source_record_id="NCT07605845",
        registry_number="NCT07605845",
        title="Initial Safety and Efficacy, Sequential Group, Adaptive Dose Study of GL-2045 Subcutaneous Injection Repeat Doses in Patients With Immune Thrombocytopenia",
        indication="Immune Thrombocytopenia",
        secondary_endpoint="Change from Baseline in Tumor Necrosis Factor-Alpha (TNF-alpha) Levels",
    )

    assert not _matches_oncology_filter(record, oncology_pattern)


def test_run_cleanup_steps_continues_after_cleanup_error(caplog) -> None:
    calls: list[str] = []

    def _fail() -> None:
        calls.append("fail")
        raise RuntimeError("cleanup failed")

    def _succeed() -> None:
        calls.append("succeed")

    run_cleanup_steps(
        "browser-test",
        [
            ("first", _fail),
            ("second", _succeed),
        ],
    )

    assert calls == ["fail", "succeed"]
    assert "browser-test cleanup failed for first" in caplog.text