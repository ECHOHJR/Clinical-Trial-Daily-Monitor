from __future__ import annotations

from datetime import date
from pathlib import Path
import pytest

import httpx
from openpyxl import Workbook
from openpyxl import load_workbook

from clinical_monitor.config import Settings
from clinical_monitor.exporters.csv_exporter import _build_export_payload
from clinical_monitor.exporters import export_daily_report, summarize_daily_report
from clinical_monitor.exporters.xlsx_exporter import export_records_to_xlsx
from clinical_monitor.models import NormalizedRecord
from clinical_monitor.storage import Database


def test_export_daily_report_writes_csv_and_xlsx_when_requested(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        export_oncology_only=False,
        export_pharma_sponsor_only=False,
    )
    monkeypatch.setattr(
        "clinical_monitor.exporters.csv_exporter.translate_registry_title",
        lambda record: f"CN:{record.title}" if record.source in {"clinicaltrials_gov", "fda"} else None,
    )
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000001",
                registry_number="NCT00000001",
                title="Trial one",
                drug="Drug A",
                indication="Condition A",
                protocol_summary="Summary A",
                study_phase="Phase 2",
                sponsor="Sponsor A",
                first_published_date=date(2026, 5, 11),
            ),
            NormalizedRecord(
                source="cde",
                source_record_id="priority_include:abc",
                disclosure_number="ABC",
                title="CDE disclosure",
                drug="Drug B",
                indication="Condition B",
                sponsor="Sponsor B",
                first_published_date=date(2026, 5, 11),
            ),
            NormalizedRecord(
                source="fda",
                source_record_id="fda:abc",
                title="FDA approval announcement",
                sponsor=None,
                first_published_date=date(2026, 5, 11),
            ),
            NormalizedRecord(
                source="chictr",
                source_record_id="ChiCTR2600000001",
                registry_number="ChiCTR2600000001",
                title="Other day trial",
                first_published_date=date(2026, 5, 10),
            ),
            NormalizedRecord(
                source="nmpa_approval",
                source_record_id="nmpa-page:CYHB2500001",
                disclosure_number="CYHB2500001",
                title="Filtered out NMPA record",
                drug="Drug C",
                sponsor="Sponsor C",
                first_published_date=date(2026, 5, 11),
            ),
            NormalizedRecord(
                source="nmpa_approval",
                source_record_id="nmpa-page:CXH2500002",
                disclosure_number="CXH2500002",
                title="Included NMPA record",
                drug="Drug D",
                sponsor="Sponsor D",
                first_published_date=date(2026, 5, 11),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 11), include_csv=True)

    assert report.record_count == 4
    assert report.csv_path.exists()
    assert report.xlsx_path.exists()

    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert "source_subtype" in csv_text
    assert "title_zh_cn" in csv_text
    assert "NCT00000001" in csv_text
    assert "CN:Trial one" in csv_text
    assert "ABC" in csv_text
    assert "CN:FDA approval announcement" in csv_text
    assert "priority_include" in csv_text
    assert "ChiCTR2600000001" not in csv_text
    assert "Included NMPA record" in csv_text
    assert "CXH2500002" in csv_text
    assert "Filtered out NMPA record" not in csv_text
    assert "CYHB2500001" not in csv_text

    workbook = load_workbook(report.xlsx_path)
    summary_sheet = workbook["summary"]
    records_sheet = workbook["records"]

    assert summary_sheet["A1"].value == "report_date"
    assert summary_sheet["B1"].value == "2026-05-11"
    assert summary_sheet["A2"].value == "total_records"
    assert summary_sheet["B2"].value == 4
    summary_counts = {
        summary_sheet[f"A{row}"].value: summary_sheet[f"B{row}"].value
        for row in range(5, 12)
    }
    assert summary_counts == {
        "clinicaltrials_gov": 1,
        "eu_ctis": 0,
        "fda": 1,
        "china_drug_trials": 0,
        "chictr": 0,
        "cde": 1,
        "nmpa_approval": 1,
    }
    assert records_sheet["A1"].value == "source_subtype"
    assert records_sheet["A2"].value == "priority_include"
    assert records_sheet["B2"].value == "cde"
    assert records_sheet["A3"].value is None
    assert records_sheet["B3"].value == "clinicaltrials_gov"
    assert records_sheet["B4"].value == "fda"
    assert records_sheet["J1"].value == "study_phase"
    assert records_sheet["J3"].value == "Phase 2"
    assert records_sheet["S4"].value == "CN:FDA approval announcement"
    assert records_sheet["B5"].value == "nmpa_approval"
    assert records_sheet["S1"].value == "title_zh_cn"
    assert records_sheet["S3"].value == "CN:Trial one"
    assert records_sheet["B2"].fill.fgColor.rgb == "00FDEBD0"
    assert records_sheet["C2"].fill.fgColor.rgb == "00FDEBD0"
    assert records_sheet["A2"].fill.fill_type is None
    assert records_sheet["D2"].fill.fill_type is None


def test_export_daily_report_keeps_only_oncology_related_records_by_default(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        nmpa_acceptance_filter=None,
        export_pharma_sponsor_only=False,
        export_exclude_equivalence_trials=False,
    )
    monkeypatch.setattr("clinical_monitor.exporters.csv_exporter.translate_registry_title", lambda record: None)
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000001",
                registry_number="NCT00000001",
                title="Phase 3 study in metastatic breast cancer",
                drug="Drug A",
                indication="HER2-positive breast cancer",
                sponsor="Sponsor A",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000002",
                registry_number="NCT00000002",
                title="Phase 2 study in rheumatoid arthritis",
                drug="Drug B",
                indication="Rheumatoid arthritis",
                sponsor="Sponsor B",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="cde",
                source_record_id="breakthrough_include:abc",
                disclosure_number="ABC",
                title="纳入突破性治疗: 示例药物 - 晚期实体瘤",
                drug="示例药物",
                indication="晚期实体瘤",
                sponsor="Sponsor C",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12), include_csv=True)

    assert report.record_count == 2
    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert "NCT00000001" in csv_text
    assert "NCT00000002" not in csv_text
    assert "晚期实体瘤" in csv_text


def test_export_daily_report_excludes_traditional_chinese_medicine_by_default(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        nmpa_acceptance_filter=None,
        export_oncology_only=False,
        export_pharma_sponsor_only=False,
        export_exclude_equivalence_trials=False,
    )
    monkeypatch.setattr("clinical_monitor.exporters.csv_exporter.translate_registry_title", lambda record: None)
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000011",
                registry_number="NCT00000011",
                title="Study of herbal formula in solid tumors",
                drug="中药复方颗粒",
                indication="晚期实体瘤",
                sponsor="Sponsor A",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000012",
                registry_number="NCT00000012",
                title="Study of targeted therapy in solid tumors",
                drug="Targeted Drug",
                indication="晚期实体瘤",
                sponsor="Sponsor B",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12), include_csv=True)

    assert report.record_count == 1
    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert "NCT00000011" not in csv_text
    assert "中药复方颗粒" not in csv_text
    assert "NCT00000012" in csv_text


def test_summarize_daily_report_returns_per_source_captured_and_exported_counts(tmp_path) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        nmpa_acceptance_filter=None,
        export_oncology_only=True,
        export_pharma_sponsor_only=True,
        export_exclude_equivalence_trials=False,
    )
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU-1",
                registry_number="EU-1",
                title="Phase 2 study in metastatic cancer",
                indication="metastatic cancer",
                sponsor="Example Pharma Ltd",
                first_published_date=date(2026, 5, 26),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU-2",
                registry_number="EU-2",
                title="Phase 2 study in asthma",
                indication="asthma",
                sponsor="Example Pharma Ltd",
                first_published_date=date(2026, 5, 26),
            ),
            NormalizedRecord(
                source="cde",
                source_record_id="priority_include:1",
                disclosure_number="ABC",
                title="纳入优先审评: 示例药物 - 晚期实体瘤",
                indication="晚期实体瘤",
                sponsor="示例药业有限公司",
                first_published_date=date(2026, 5, 26),
            ),
        ]
    )

    summary = summarize_daily_report(settings, date(2026, 5, 26))

    assert summary.total_captured_count == 3
    assert summary.total_exported_count == 2
    summary_by_source = {item.source: item for item in summary.sources}
    assert summary_by_source["eu_ctis"].captured_count == 2
    assert summary_by_source["eu_ctis"].exported_count == 1
    assert summary_by_source["cde"].captured_count == 1
    assert summary_by_source["cde"].exported_count == 1
    assert summary_by_source["clinicaltrials_gov"].captured_count == 0
    assert summary_by_source["clinicaltrials_gov"].exported_count == 0


def test_export_records_to_xlsx_does_not_bold_neuroblastoma_false_positive(tmp_path) -> None:
    target_path = tmp_path / "records.xlsx"

    export_records_to_xlsx(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000021",
                registry_number="NCT00000021",
                title="Study in Neuroblastoma or ganglioneuroblastoma (nodular or intermixed)",
                indication="Neuroblastoma",
                sponsor="Sponsor A",
            )
        ],
        target_path,
        "2026-05-20",
    )

    workbook = load_workbook(target_path)
    records_sheet = workbook["records"]

    assert records_sheet["D2"].value == "NCT00000021"
    assert records_sheet["D2"].font.bold is False


def test_export_records_to_xlsx_saves_to_numbered_name_when_target_is_locked(tmp_path, monkeypatch, caplog) -> None:
    target_path = tmp_path / "daily_records_2026-06-05.xlsx"
    fallback_path = tmp_path / "daily_records_2026-06-05(1).xlsx"
    original_save = Workbook.save

    def flaky_save(self, filename):
        path = Path(filename)
        if path == target_path:
            raise PermissionError(13, "Permission denied", str(filename))
        return original_save(self, filename)

    monkeypatch.setattr("clinical_monitor.exporters.xlsx_exporter.Workbook.save", flaky_save)

    with caplog.at_level("WARNING"):
        actual_path = export_records_to_xlsx(
            [
                NormalizedRecord(
                    source="clinicaltrials_gov",
                    source_record_id="NCT00000031",
                    registry_number="NCT00000031",
                    title="Locked export case",
                    sponsor="Sponsor A",
                )
            ],
            target_path,
            "2026-06-05",
        )

    assert actual_path == fallback_path
    assert fallback_path.exists()
    assert "Export target is in use" in caplog.text


def test_export_daily_report_keeps_only_pharma_sponsors_by_default(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        nmpa_acceptance_filter=None,
        export_oncology_only=False,
        export_exclude_equivalence_trials=False,
    )
    monkeypatch.setattr("clinical_monitor.exporters.csv_exporter.translate_registry_title", lambda record: None)
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000011",
                registry_number="NCT00000011",
                title="Phase 2 study in cancer",
                sponsor="Shandong New Time Pharmaceutical Co., LTD",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU20260001",
                registry_number="EU20260001",
                title="Phase 2 study in metastatic cancer",
                sponsor="Merck Sharp & Dohme LLC",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="china_drug_trials",
                source_record_id="CTR20260000",
                registry_number="CTR20260000",
                title="实体瘤研究",
                sponsor="神州细胞工程有限公司",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000013",
                registry_number="NCT00000013",
                title="Phase 2 study in cancer",
                sponsor="Unknown Sponsor",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000012",
                registry_number="NCT00000012",
                title="Phase 2 study in cancer",
                sponsor="University of Washington",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000014",
                registry_number="NCT00000014",
                title="Phase 2 study in cancer",
                sponsor="Marc Donath",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000015",
                registry_number="NCT00000015",
                title="Phase 2 study in cancer",
                sponsor="Jun Gong, MD",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000016",
                registry_number="NCT00000016",
                title="Phase 2 study in cancer",
                sponsor="Jane Smith, Ph. D.",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="china_drug_trials",
                source_record_id="CTR20260001",
                registry_number="CTR20260001",
                title="实体瘤研究",
                sponsor="示例医药有限公司",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="china_drug_trials",
                source_record_id="CTR20261674",
                registry_number="CTR20261674",
                title="晚期非小细胞肺癌研究",
                sponsor="Boehringer Ingelheim International GmbH / Almac Clinical Services, LLC",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="chictr",
                source_record_id="ChiCTR2600000099",
                registry_number="ChiCTR2600000099",
                title="实体瘤研究",
                sponsor="中山大学肿瘤防治中心",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU20260002",
                registry_number="EU20260002",
                title="Phase 2 study in cancer",
                sponsor="CISSS de Chaudière-Appalaches",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU20260003",
                registry_number="EU20260003",
                title="Phase 2 study in cancer",
                sponsor="IRCCS Azienda Ospedaliero-Universitaria di Bologna",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU20260004",
                registry_number="EU20260004",
                title="Phase 2 study in cancer",
                sponsor="Erasmus Universitair Medisch Centrum Rotterdam (Erasmus MC)",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU20260005",
                registry_number="EU20260005",
                title="Phase 2 study in cancer",
                sponsor="HUS-yhtymae",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT07582887",
                registry_number="NCT07582887",
                title="Phase 2 study in cancer",
                sponsor="Fundación Pública Andaluza para la Investigación Biomédica Andalucía Oriental",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT07583719",
                registry_number="NCT07583719",
                title="Phase 2 study in cancer",
                sponsor="Universidad Francisco de Vitoria",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT07583979",
                registry_number="NCT07583979",
                title="Phase 2 study in cancer",
                sponsor="National Cancer Centre, Singapore",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT07584668",
                registry_number="NCT07584668",
                title="Phase 2 study in cancer",
                sponsor="National Medical Research Radiological Centre of the Ministry of Health of Russia",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU20260006",
                registry_number="2025-524077-16-00",
                title="Phase 2 study in cancer",
                sponsor="G.O.I.R.C. Gruppo Oncologico Italiano Di Ricerca Clinica",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12), include_csv=True)

    assert report.record_count == 5
    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert "Shandong New Time Pharmaceutical Co., LTD" in csv_text
    assert "Merck Sharp & Dohme LLC" in csv_text
    assert "神州细胞工程有限公司" in csv_text
    assert "示例医药有限公司" in csv_text
    assert "CTR20261674" in csv_text
    assert "Almac Clinical Services, LLC" in csv_text
    assert "Unknown Sponsor" not in csv_text
    assert "University of Washington" not in csv_text
    assert "中山大学肿瘤防治中心" not in csv_text
    assert "Marc Donath" not in csv_text
    assert "Jun Gong, MD" not in csv_text
    assert "Jane Smith, Ph. D." not in csv_text
    assert "CISSS de Chaudière-Appalaches" not in csv_text
    assert "IRCCS Azienda Ospedaliero-Universitaria di Bologna" not in csv_text
    assert "Erasmus Universitair Medisch Centrum Rotterdam (Erasmus MC)" not in csv_text
    assert "HUS-yhtymae" not in csv_text
    assert "Fundación Pública Andaluza para la Investigación Biomédica Andalucía Oriental" not in csv_text
    assert "Universidad Francisco de Vitoria" not in csv_text
    assert "National Cancer Centre, Singapore" not in csv_text
    assert "National Medical Research Radiological Centre of the Ministry of Health of Russia" not in csv_text
    assert "G.O.I.R.C. Gruppo Oncologico Italiano Di Ricerca Clinica" not in csv_text


def test_build_export_payload_adds_title_translation_for_english_registry_titles(monkeypatch) -> None:
    monkeypatch.setattr(
        "clinical_monitor.exporters.csv_exporter.translate_registry_title",
        lambda record: "转移性乳腺癌III期研究",
    )
    record = NormalizedRecord(
        source="clinicaltrials_gov",
        source_record_id="NCT00000003",
        registry_number="NCT00000003",
        title="Phase 3 study in metastatic breast cancer",
        first_published_date=date(2026, 5, 12),
    )

    payload = _build_export_payload(record)

    assert payload["title"] == "Phase 3 study in metastatic breast cancer"
    assert payload["title_zh_cn"] == "转移性乳腺癌III期研究"


def test_export_daily_report_translates_duplicate_titles_once(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        export_oncology_only=False,
        export_pharma_sponsor_only=False,
    )
    calls: list[str] = []

    def _fake_translate(record: NormalizedRecord) -> str | None:
        calls.append(record.title)
        return f"CN:{record.title}"

    monkeypatch.setattr(
        "clinical_monitor.exporters.csv_exporter.translate_registry_title",
        _fake_translate,
    )
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00001001",
                registry_number="NCT00001001",
                title="Duplicate English title",
                sponsor="Sponsor A",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="eu_ctis",
                source_record_id="EU-duplicate-1",
                registry_number="EU-duplicate-1",
                title="Duplicate English title",
                sponsor="Sponsor B",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12), include_csv=True)

    assert calls == ["Duplicate English title"]
    assert report.translation_seconds >= 0
    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert csv_text.count("CN:Duplicate English title") == 2


def test_translate_registry_title_returns_none_when_translation_disabled(monkeypatch) -> None:
    from clinical_monitor.exporters import title_translation

    title_translation._translation_cache_path.cache_clear()
    title_translation._load_translation_cache.cache_clear()
    title_translation._translate_text_to_zh_cn.cache_clear()
    monkeypatch.setenv("CLINICAL_MONITOR_EXPORT_TRANSLATE_TITLES", "false")

    record = NormalizedRecord(
        source="clinicaltrials_gov",
        source_record_id="NCT00000003",
        registry_number="NCT00000003",
        title="Phase 3 study in metastatic breast cancer",
        first_published_date=date(2026, 5, 12),
    )

    assert title_translation.translate_registry_title(record) is None


def test_translate_text_retries_after_transient_http_failure(monkeypatch, tmp_path) -> None:
    from clinical_monitor.exporters import title_translation

    title_translation._translation_cache_path.cache_clear()
    title_translation._load_translation_cache.cache_clear()
    title_translation._translate_text_to_zh_cn.cache_clear()
    monkeypatch.setenv("CLINICAL_MONITOR_TRANSLATION_CACHE_PATH", str(tmp_path / "translation_cache.json"))

    responses = iter([
        httpx.ConnectError("temporary network issue"),
        [[["测试翻译", "test translation", None, None, 1]]],
    ])

    class _Response:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return next(responses)

    def _fake_get(*args, **kwargs):
        result = next(responses)
        if isinstance(result, Exception):
            raise result
        return _ResponseWithPayload(result)

    class _ResponseWithPayload:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self):
            return self._payload

    monkeypatch.setattr("clinical_monitor.exporters.title_translation.httpx.get", _fake_get)
    monkeypatch.setattr("clinical_monitor.exporters.title_translation.time.sleep", lambda seconds: None)

    assert title_translation._translate_text_to_zh_cn("test translation") == "测试翻译"


def test_build_export_payload_backfills_study_phase_from_text(monkeypatch) -> None:
    monkeypatch.setattr(
        "clinical_monitor.exporters.csv_exporter.translate_registry_title",
        lambda record: None,
    )
    record = NormalizedRecord(
        source="china_drug_trials",
        source_record_id="CTR20261876",
        registry_number="CTR20261876",
        title="一项在晚期实体瘤患者中开展的Ⅰ/Ⅱ期研究",
        protocol_summary="这是一项针对晚期实体瘤患者的Ⅰ/Ⅱ期研究",
        first_published_date=date(2026, 5, 13),
    )

    payload = _build_export_payload(record)

    assert payload["study_phase"] == "Ⅰ/Ⅱ期"


def test_build_export_payload_does_not_translate_china_registry_titles(monkeypatch) -> None:
    monkeypatch.setattr(
        "clinical_monitor.exporters.csv_exporter.translate_registry_title",
        lambda record: None,
    )
    china_record = NormalizedRecord(
        source="china_drug_trials",
        source_record_id="CTR20269999",
        registry_number="CTR20269999",
        title="某制剂 BE study",
        first_published_date=date(2026, 5, 12),
    )
    chictr_record = NormalizedRecord(
        source="chictr",
        source_record_id="ChiCTR2699999999",
        registry_number="ChiCTR2699999999",
        title="某研究 PK study",
        first_published_date=date(2026, 5, 12),
    )

    china_payload = _build_export_payload(china_record)
    chictr_payload = _build_export_payload(chictr_record)

    assert china_payload["title_zh_cn"] is None
    assert chictr_payload["title_zh_cn"] is None


def test_export_daily_report_applies_sponsor_filter_only_to_registry_sources(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        nmpa_acceptance_filter=None,
        export_oncology_only=False,
        export_exclude_equivalence_trials=False,
    )
    monkeypatch.setattr("clinical_monitor.exporters.csv_exporter.translate_registry_title", lambda record: None)
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000100",
                registry_number="NCT00000100",
                title="Phase 2 study in cancer",
                sponsor="University of Washington",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="cde",
                source_record_id="breakthrough_include:test",
                disclosure_number="ABC",
                title="纳入突破性治疗: 示例药物 - 晚期实体瘤",
                sponsor="University of Washington",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="fda",
                source_record_id="fda:test",
                title="FDA approval for oncology drug",
                sponsor="Marc Donath",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="nmpa_approval",
                source_record_id="nmpa:test",
                disclosure_number="CXH2500002",
                title="NMPA approval notice",
                sponsor="IRCCS Azienda Ospedaliero-Universitaria di Bologna",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12), include_csv=True)

    assert report.record_count == 3
    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert "NCT00000100" not in csv_text
    assert "breakthrough_include:test" in csv_text
    assert "fda:test" in csv_text
    assert "nmpa:test" in csv_text


def test_export_daily_report_skips_oncology_filter_for_fda_and_nmpa(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        nmpa_acceptance_filter=r"^CXH",
    )
    monkeypatch.setattr("clinical_monitor.exporters.csv_exporter.translate_registry_title", lambda record: None)
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="fda",
                source_record_id="fda:no-keyword",
                title="FDA approval announcement",
                sponsor="Sponsor A",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="nmpa_approval",
                source_record_id="nmpa:kept",
                disclosure_number="CXH2500002",
                title="NMPA approval notice",
                sponsor="Sponsor B",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="nmpa_approval",
                source_record_id="nmpa:filtered",
                disclosure_number="CYHB2500001",
                title="NMPA approval notice",
                sponsor="Sponsor C",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000200",
                registry_number="NCT00000200",
                title="Phase 2 study in autoimmune disease",
                sponsor="Unknown Sponsor",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12), include_csv=True)

    assert report.record_count == 2
    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert "fda:no-keyword" in csv_text
    assert "nmpa:kept" in csv_text
    assert "nmpa:filtered" not in csv_text
    assert "NCT00000200" not in csv_text


def test_export_daily_report_excludes_equivalence_trials_only_for_registry_sources(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        nmpa_acceptance_filter=None,
        export_oncology_only=False,
        export_pharma_sponsor_only=False,
    )
    monkeypatch.setattr("clinical_monitor.exporters.csv_exporter.translate_registry_title", lambda record: None)
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000300",
                registry_number="NCT00000300",
                title="Bioequivalence study of Drug A in healthy participants",
                sponsor="Unknown Sponsor",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="china_drug_trials",
                source_record_id="CTR20260088",
                registry_number="CTR20260088",
                title="某制剂生物等效性试验",
                sponsor="示例医药有限公司",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000301",
                registry_number="NCT00000301",
                title="Phase 2 study in metastatic breast cancer",
                sponsor="Unknown Sponsor",
                first_published_date=date(2026, 5, 12),
            ),
            NormalizedRecord(
                source="cde",
                source_record_id="breakthrough_include:eq",
                disclosure_number="EQ",
                title="纳入突破性治疗: 生物等效评价相关说明",
                sponsor="Sponsor A",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12), include_csv=True)

    assert report.record_count == 2
    csv_text = report.csv_path.read_text(encoding="utf-8")
    assert "NCT00000300" not in csv_text
    assert "CTR20260088" not in csv_text
    assert "NCT00000301" in csv_text
    assert "breakthrough_include:eq" in csv_text


def test_export_daily_report_writes_only_xlsx_by_default(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "clinical_monitor.db"
    export_dir = tmp_path / "exports"
    settings = Settings(
        db_path=db_path,
        export_dir=export_dir,
        export_oncology_only=False,
        export_pharma_sponsor_only=False,
    )
    monkeypatch.setattr(
        "clinical_monitor.exporters.csv_exporter.translate_registry_title",
        lambda record: None,
    )
    database = Database(db_path)
    database.initialize()
    database.upsert_records(
        [
            NormalizedRecord(
                source="clinicaltrials_gov",
                source_record_id="NCT00000001",
                registry_number="NCT00000001",
                title="Trial one",
                sponsor="Sponsor A",
                first_published_date=date(2026, 5, 12),
            ),
        ]
    )

    report = export_daily_report(settings, date(2026, 5, 12))

    assert report.csv_path is None
    assert not (export_dir / "daily_records_2026-05-12.csv").exists()
    assert report.xlsx_path.exists()
    assert report.record_count == 1