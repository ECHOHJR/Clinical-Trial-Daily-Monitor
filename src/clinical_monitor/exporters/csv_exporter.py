from __future__ import annotations

import csv
from pathlib import Path
import re
from typing import Iterable

from clinical_monitor.models import NormalizedRecord

from .title_translation import translate_registry_title


from clinical_monitor.constants import PHASE_PATTERN_STRING


EXPORT_FIELDNAMES = ["source_subtype", *NormalizedRecord.model_fields.keys(), "title_zh_cn"]

PHASE_PATTERN = re.compile(PHASE_PATTERN_STRING, re.IGNORECASE)


def build_title_translation_map(records: Iterable[NormalizedRecord]) -> dict[str, str | None]:
    translation_map: dict[str, str | None] = {}
    for record in records:
        title = (record.title or "").strip()
        if not title or title in translation_map:
            continue
        translation_map[title] = translate_registry_title(record)
    return translation_map


def _build_export_payload(
    record: NormalizedRecord,
    *,
    title_translations: dict[str, str | None] | None = None,
) -> dict:
    payload = record.model_dump(mode="json")
    if not payload.get("study_phase"):
        payload["study_phase"] = _infer_study_phase(record)
    payload["source_subtype"] = _derive_source_subtype(record)
    payload["title_zh_cn"] = _resolve_title_translation(record, title_translations)
    return payload


def _resolve_title_translation(
    record: NormalizedRecord,
    title_translations: dict[str, str | None] | None,
) -> str | None:
    if title_translations is None:
        return translate_registry_title(record)

    title = (record.title or "").strip()
    if not title:
        return None
    return title_translations.get(title)


def _infer_study_phase(record: NormalizedRecord) -> str | None:
    for value in (record.protocol_summary, record.title, record.primary_endpoint, record.secondary_endpoint):
        if not value:
            continue
        match = PHASE_PATTERN.search(value)
        if match:
            return match.group(0).replace(" ", "")
    return None


def _derive_source_subtype(record: NormalizedRecord) -> str | None:
    if record.source != "cde":
        return None
    subtype, _, _ = record.source_record_id.partition(":")
    return subtype or None


def export_records_to_csv(
    records: Iterable[NormalizedRecord],
    target_path: Path,
    *,
    title_translations: dict[str, str | None] | None = None,
) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    with target_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPORT_FIELDNAMES)
        writer.writeheader()
        for record in records:
            writer.writerow(_build_export_payload(record, title_translations=title_translations))
