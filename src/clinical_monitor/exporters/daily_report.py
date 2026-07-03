from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
from time import perf_counter
import unicodedata

from clinical_monitor.config import Settings
from clinical_monitor.models import NormalizedRecord
from clinical_monitor.sources.base import ALL_SOURCE_NAMES
from clinical_monitor.storage import Database

from .csv_exporter import build_title_translation_map, export_records_to_csv
from .xlsx_exporter import export_records_to_xlsx


SPONSOR_FILTER_SOURCES = frozenset(
    {
        "clinicaltrials_gov",
        "eu_ctis",
        "china_drug_trials",
        "chictr",
    }
)
ONCOLOGY_FILTER_EXCLUDED_SOURCES = frozenset(
    {
        "fda",
        "nmpa_approval",
        "nmpa_innovation_drug",
    }
)
NON_ONCOLOGY_TUMOR_PHRASES = (
    re.compile(r"tumou?r\s+necrosis\s+factor(?:-alpha|\s*alpha)?", re.IGNORECASE),
    re.compile(r"tnf(?:-alpha|\s*alpha)?", re.IGNORECASE),
)


@dataclass(frozen=True)
class DailyReportPaths:
    report_date: date
    csv_path: Path | None
    xlsx_path: Path
    record_count: int
    translation_seconds: float = 0.0


@dataclass(frozen=True)
class DailySourceSummary:
    source: str
    captured_count: int
    exported_count: int


@dataclass(frozen=True)
class DailyReportSummary:
    report_date: date
    total_captured_count: int
    total_exported_count: int
    sources: list[DailySourceSummary]


def export_daily_report(
    settings: Settings,
    report_date: date | None = None,
    *,
    include_csv: bool = False,
) -> DailyReportPaths:
    target_date = report_date or date.today()
    database = Database(settings.db_path)
    database.initialize()
    visible_records = _filter_visible_sources(
        database.get_records_by_first_published_date(target_date)
    )
    records = _filter_report_records(visible_records, settings)

    translation_started_at = perf_counter()
    title_translations = build_title_translation_map(records)
    translation_seconds = round(perf_counter() - translation_started_at, 3)

    csv_path = settings.export_dir / f"daily_records_{target_date.isoformat()}.csv"
    target_xlsx_path = settings.export_dir / f"daily_records_{target_date.isoformat()}.xlsx"

    if include_csv:
        export_records_to_csv(records, csv_path, title_translations=title_translations)
    xlsx_path = export_records_to_xlsx(
        records,
        target_xlsx_path,
        target_date.isoformat(),
        title_translations=title_translations,
    )

    return DailyReportPaths(
        report_date=target_date,
        csv_path=csv_path if include_csv else None,
        xlsx_path=xlsx_path,
        record_count=len(records),
        translation_seconds=translation_seconds,
    )


def summarize_daily_report(settings: Settings, report_date: date | None = None) -> DailyReportSummary:
    target_date = report_date or date.today()
    database = Database(settings.db_path)
    database.initialize()
    captured_records = _filter_visible_sources(
        database.get_records_by_first_published_date(target_date)
    )
    exported_records = _filter_report_records(captured_records, settings)

    captured_counts = Counter(record.source for record in captured_records)
    exported_counts = Counter(record.source for record in exported_records)

    sources = [
        DailySourceSummary(
            source=source_name,
            captured_count=captured_counts.get(source_name, 0),
            exported_count=exported_counts.get(source_name, 0),
        )
        for source_name in ALL_SOURCE_NAMES
    ]

    return DailyReportSummary(
        report_date=target_date,
        total_captured_count=len(captured_records),
        total_exported_count=len(exported_records),
        sources=sources,
    )


def _filter_visible_sources(records: list[NormalizedRecord]) -> list[NormalizedRecord]:
    return [record for record in records if record.source in ALL_SOURCE_NAMES]


def _filter_report_records(
    records: list[NormalizedRecord],
    settings: Settings,
) -> list[NormalizedRecord]:
    acceptance_pattern = (
        re.compile(settings.nmpa_acceptance_filter)
        if settings.nmpa_acceptance_filter
        else None
    )
    oncology_pattern = (
        re.compile(settings.oncology_keyword_pattern, re.IGNORECASE)
        if settings.export_oncology_only and settings.oncology_keyword_pattern
        else None
    )
    equivalence_pattern = (
        re.compile(settings.equivalence_trial_pattern, re.IGNORECASE)
        if settings.export_exclude_equivalence_trials and settings.equivalence_trial_pattern
        else None
    )
    traditional_chinese_medicine_pattern = (
        re.compile(settings.traditional_chinese_medicine_pattern, re.IGNORECASE)
        if (
            settings.export_exclude_traditional_chinese_medicine
            and settings.traditional_chinese_medicine_pattern
        )
        else None
    )
    pharma_sponsor_exclude_pattern = (
        re.compile(settings.pharma_sponsor_exclude_pattern, re.IGNORECASE)
        if settings.export_pharma_sponsor_only and settings.pharma_sponsor_exclude_pattern
        else None
    )
    pharma_sponsor_include_pattern = (
        re.compile(settings.pharma_sponsor_include_pattern, re.IGNORECASE)
        if settings.export_pharma_sponsor_only and settings.pharma_sponsor_include_pattern
        else None
    )

    filtered_records: list[NormalizedRecord] = []
    for record in records:
        if acceptance_pattern is not None and record.source == "nmpa_approval":
            acceptance_number = record.disclosure_number or ""
            if not acceptance_pattern.search(acceptance_number):
                continue

        if (
            oncology_pattern is not None
            and record.source not in ONCOLOGY_FILTER_EXCLUDED_SOURCES
            and not _matches_oncology_filter(record, oncology_pattern)
        ):
            continue

        if (
            equivalence_pattern is not None
            and record.source in SPONSOR_FILTER_SOURCES
            and _matches_equivalence_filter(record, equivalence_pattern)
        ):
            continue

        if (
            traditional_chinese_medicine_pattern is not None
            and _matches_traditional_chinese_medicine_filter(record, traditional_chinese_medicine_pattern)
        ):
            continue

        if (
            pharma_sponsor_exclude_pattern is not None
            and record.source in SPONSOR_FILTER_SOURCES
            and not _passes_sponsor_exclusion_filter(
                record,
                pharma_sponsor_exclude_pattern,
                pharma_sponsor_include_pattern,
            )
        ):
            continue

        filtered_records.append(record)

    return filtered_records


def _matches_oncology_filter(record: NormalizedRecord, oncology_pattern: re.Pattern[str]) -> bool:
    searchable_text = "\n".join(
        value
        for value in (
            record.title,
            record.drug,
            record.indication,
            record.protocol_summary,
            record.primary_endpoint,
            record.secondary_endpoint,
        )
        if value
    )
    sanitized_text = searchable_text
    for phrase_pattern in NON_ONCOLOGY_TUMOR_PHRASES:
        sanitized_text = phrase_pattern.sub(" ", sanitized_text)
    return bool(oncology_pattern.search(sanitized_text))


def _matches_equivalence_filter(record: NormalizedRecord, equivalence_pattern: re.Pattern[str]) -> bool:
    searchable_text = "\n".join(
        value
        for value in (
            record.title,
            record.indication,
            record.protocol_summary,
            record.primary_endpoint,
            record.secondary_endpoint,
        )
        if value
    )
    return bool(equivalence_pattern.search(searchable_text))


def _matches_traditional_chinese_medicine_filter(
    record: NormalizedRecord,
    traditional_chinese_medicine_pattern: re.Pattern[str],
) -> bool:
    searchable_text = "\n".join(
        value
        for value in (
            record.title,
            record.drug,
            record.indication,
            record.protocol_summary,
            record.primary_endpoint,
            record.secondary_endpoint,
        )
        if value
    )
    return bool(traditional_chinese_medicine_pattern.search(searchable_text))


def _passes_sponsor_exclusion_filter(
    record: NormalizedRecord,
    pharma_sponsor_exclude_pattern: re.Pattern[str],
    pharma_sponsor_include_pattern: re.Pattern[str] | None = None,
) -> bool:
    sponsor = (record.sponsor or "").strip()
    if not sponsor:
        return True
    if _looks_like_person_name(sponsor):
        return False
    normalized_sponsor = _normalize_sponsor_text(sponsor)
    sponsor_haystack = f"{sponsor.lower()}\n{normalized_sponsor}" if normalized_sponsor else sponsor.lower()
    if (
        record.source == "chictr"
        and pharma_sponsor_include_pattern is not None
        and pharma_sponsor_include_pattern.search(sponsor_haystack)
    ):
        return True
    if pharma_sponsor_include_pattern is not None and not pharma_sponsor_include_pattern.search(sponsor_haystack):
        return False
    return not bool(pharma_sponsor_exclude_pattern.search(sponsor_haystack))


def _normalize_sponsor_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return ascii_text.lower()


def _looks_like_person_name(sponsor: str) -> bool:
    normalized = sponsor.strip()
    if not normalized:
        return False

    if re.match(r"^(?:prof(?:essor)?|dr)\.?\s+", normalized, flags=re.IGNORECASE):
        return True

    if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", normalized):
        return True

    cleaned = re.sub(r"\b(dr|prof|professor)\.?\s+", "", normalized, flags=re.IGNORECASE)
    cleaned = re.sub(
        (
            r",?\s*\b("
            r"m\.?\s*d\.?|"
            r"ph\.?\s*d\.?|"
            r"m\.?\s*sc\.?|"
            r"m\.?\s*s\.?|"
            r"m\.?\s*p\.?\s*h\.?|"
            r"m\.?\s*b\.?\s*b\.?\s*s\.?|"
            r"f\.?\s*r\.?\s*c\.?\s*p\.?|"
            r"f\.?\s*a\.?\s*c\.?\s*s\.?"
            r")\b\.?"
        ),
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = cleaned.strip()
    if not cleaned:
        return False

    tokens = [token for token in re.split(r"\s+", cleaned) if token]
    if not 2 <= len(tokens) <= 4:
        return False

    organization_like_tokens = {
        "sponsor",
        "company",
        "co",
        "inc",
        "corp",
        "corporation",
        "ltd",
        "llc",
        "llp",
        "lp",
        "plc",
        "ag",
        "sa",
        "sas",
        "bv",
        "nv",
        "gmbh",
        "inc",
        "ltd",
        "llc",
        "plc",
        "group",
        "holdings",
        "health",
        "medical",
        "pharma",
        "pharmaceutical",
        "pharmaceuticals",
        "therapeutics",
        "biotech",
        "biologics",
        "bioengineering",
        "biosciences",
    }

    for token in tokens:
        if not re.fullmatch(r"[A-Za-z][A-Za-z'\.-]*", token):
            return False
        if token.lower() in {"and", "of", "the"}:
            return False
        if token.lower() in {"de", "di", "van", "von"}:
            continue
        if token.lower().rstrip(".") in organization_like_tokens:
            return False
    return True