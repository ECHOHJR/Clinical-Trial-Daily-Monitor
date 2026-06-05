from __future__ import annotations

from collections import Counter
from copy import copy
import logging
from pathlib import Path
from typing import Iterable

from openpyxl import Workbook
from openpyxl.styles import PatternFill

from clinical_monitor.models import NormalizedRecord
from clinical_monitor.exporters.csv_exporter import EXPORT_FIELDNAMES, _build_export_payload
from clinical_monitor.sources.base import ALL_SOURCE_NAMES


logger = logging.getLogger(__name__)


SOURCE_ROW_FILLS = {
    "cde": PatternFill(fill_type="solid", fgColor="FDEBD0"),
    "china_drug_trials": PatternFill(fill_type="solid", fgColor="E8F8F5"),
    "clinicaltrials_gov": PatternFill(fill_type="solid", fgColor="EAF2F8"),
    "eu_ctis": PatternFill(fill_type="solid", fgColor="FCF3CF"),
    "fda": PatternFill(fill_type="solid", fgColor="F9EBEA"),
    "chictr": PatternFill(fill_type="solid", fgColor="F4ECF7"),
    "nmpa_approval": PatternFill(fill_type="solid", fgColor="FEF5E7"),
}

SOURCE_COLORED_RECORD_FIELDS = ("source", "source_record_id")

GASTROINTESTINAL_ONCOLOGY_KEYWORDS = (
    "消化道",
    "食管",
    "胃癌",
    "胃食管",
    "结直肠",
    "结肠",
    "直肠",
    "小肠",
    "十二指肠",
    "胰腺",
    "肝癌",
    "肝细胞",
    "胆道",
    "胆管",
    "胆囊",
    "esophag",
    "gastroesoph",
    "gastrointestinal",
    "gastroe",
    "stomach",
    "gastric",
    "colorectal",
    "colon",
    "rectal",
    "rectum",
    "duoden",
    "small bowel",
    "pancrea",
    "hepatocellular",
    "liver cancer",
    "biliary",
    "cholangio",
    "gallbladder",
)


def export_records_to_xlsx(
    records: Iterable[NormalizedRecord],
    target_path: Path,
    report_date: str,
    *,
    title_translations: dict[str, str | None] | None = None,
) -> Path:
    record_list = list(records)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "summary"
    summary_sheet.append(["report_date", report_date])
    summary_sheet.append(["total_records", len(record_list)])
    summary_sheet.append([])
    summary_sheet.append(["source", "count"])
    source_counts = Counter(record.source for record in record_list)
    for source in ALL_SOURCE_NAMES:
        summary_sheet.append([source, source_counts.get(source, 0)])

    _apply_summary_source_fills(summary_sheet)

    records_sheet = workbook.create_sheet("records")
    records_sheet.append(EXPORT_FIELDNAMES)
    for record in record_list:
        payload = _build_export_payload(record, title_translations=title_translations)
        records_sheet.append([payload.get(field) for field in EXPORT_FIELDNAMES])

    _apply_source_row_fills(records_sheet)
    _apply_gastrointestinal_oncology_bold(records_sheet)

    try:
        workbook.save(target_path)
        return target_path
    except PermissionError:
        fallback_path = _next_available_export_path(target_path)
        workbook.save(fallback_path)
        logger.warning(
            "Export target is in use, wrote XLSX to %s instead of %s.",
            fallback_path,
            target_path,
        )
        return fallback_path


def _next_available_export_path(target_path: Path) -> Path:
    stem = target_path.stem
    suffix = target_path.suffix
    parent = target_path.parent

    for index in range(1, 1000):
        candidate = parent / f"{stem}({index}){suffix}"
        if not candidate.exists():
            return candidate

    raise RuntimeError(f"Unable to find an available fallback export path for {target_path}")


def _apply_summary_source_fills(summary_sheet) -> None:
    for row_index in range(5, summary_sheet.max_row + 1):
        source = summary_sheet.cell(row=row_index, column=1).value
        fill = SOURCE_ROW_FILLS.get(source)
        if fill is None:
            continue
        summary_sheet.cell(row=row_index, column=1).fill = fill
        summary_sheet.cell(row=row_index, column=2).fill = fill


def _apply_source_row_fills(records_sheet) -> None:
    source_column_index = EXPORT_FIELDNAMES.index("source") + 1
    colored_column_indexes = [EXPORT_FIELDNAMES.index(name) + 1 for name in SOURCE_COLORED_RECORD_FIELDS]
    for row_index in range(2, records_sheet.max_row + 1):
        source = records_sheet.cell(row=row_index, column=source_column_index).value
        fill = SOURCE_ROW_FILLS.get(source)
        if fill is None:
            continue
        for column_index in colored_column_indexes:
            records_sheet.cell(row=row_index, column=column_index).fill = fill


def _apply_gastrointestinal_oncology_bold(records_sheet) -> None:
    search_columns = ("title", "indication", "protocol_summary")
    search_indices = [EXPORT_FIELDNAMES.index(name) + 1 for name in search_columns]

    for row_index in range(2, records_sheet.max_row + 1):
        haystack = "\n".join(
            str(records_sheet.cell(row=row_index, column=column_index).value or "")
            for column_index in search_indices
        ).lower()
        if not any(keyword in haystack for keyword in GASTROINTESTINAL_ONCOLOGY_KEYWORDS):
            continue

        for column_index in range(1, records_sheet.max_column + 1):
            cell = records_sheet.cell(row=row_index, column=column_index)
            font = copy(cell.font)
            font.bold = True
            cell.font = font