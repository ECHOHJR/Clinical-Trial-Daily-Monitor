from __future__ import annotations

import json
from collections.abc import Iterable
from functools import lru_cache
import re
from threading import Lock
import time

import httpx

from clinical_monitor.config import load_settings
from clinical_monitor.models import NormalizedRecord


REGISTRY_SOURCES = frozenset(
    {
        "clinicaltrials_gov",
        "eu_ctis",
        "fda",
    }
)
_CJK_RE = re.compile(r"[\u3400-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_TRANSLATION_CACHE_LOCK = Lock()
TRANSLATION_REQUEST_ATTEMPTS = 3
TRANSLATION_RETRY_BACKOFF_SECONDS = 1.0


def translate_registry_title(record: NormalizedRecord) -> str | None:
    title = get_registry_title_lookup_key(record)
    if title is None:
        return None

    return _translate_text_to_zh_cn(title)


def get_registry_title_lookup_key(record: NormalizedRecord) -> str | None:
    settings = load_settings()
    if not settings.export_translate_titles:
        return None

    if record.source not in REGISTRY_SOURCES:
        return None

    title = (record.title or "").strip()
    if not title or _CJK_RE.search(title) or not _LATIN_RE.search(title):
        return None

    return title


def build_registry_title_translations(records: Iterable[NormalizedRecord]) -> dict[str, str | None]:
    unique_titles = list(
        dict.fromkeys(
            title
            for record in records
            if (title := get_registry_title_lookup_key(record)) is not None
        )
    )
    if not unique_titles:
        return {}

    with _TRANSLATION_CACHE_LOCK:
        cache = _load_translation_cache()
        updated = False
        for title in unique_titles:
            if title in cache:
                continue
            cache[title] = _translate_text_to_zh_cn_uncached(title)
            updated = True
        if updated:
            _save_translation_cache(cache)
            _translate_text_to_zh_cn.cache_clear()

        return {title: cache.get(title) for title in unique_titles}


@lru_cache(maxsize=1)
def _translation_cache_path():
    return load_settings().translation_cache_path


@lru_cache(maxsize=1)
def _load_translation_cache() -> dict[str, str | None]:
    cache_path = _translation_cache_path()
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {
        str(key): value
        for key, value in payload.items()
        if isinstance(key, str) and (value is None or isinstance(value, str))
    }


def _save_translation_cache(cache: dict[str, str | None]) -> None:
    cache_path = _translation_cache_path()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(cache, ensure_ascii=False, sort_keys=True, indent=2),
        encoding="utf-8",
    )


@lru_cache(maxsize=512)
def _translate_text_to_zh_cn(text: str) -> str | None:
    with _TRANSLATION_CACHE_LOCK:
        cache = _load_translation_cache()
        if text in cache:
            return cache[text]

    translated_text = _translate_text_to_zh_cn_uncached(text)

    with _TRANSLATION_CACHE_LOCK:
        cache = _load_translation_cache()
        cache[text] = translated_text
        _save_translation_cache(cache)

    return translated_text


def _translate_text_to_zh_cn_uncached(text: str) -> str | None:
    try:
        payload = _request_translation_payload(text)
    except (httpx.HTTPError, ValueError):
        return None

    segments = payload[0] if isinstance(payload, list) and payload else []
    translated_text = "".join(
        segment[0]
        for segment in segments
        if isinstance(segment, list) and segment and isinstance(segment[0], str)
    ).strip()
    if not translated_text or translated_text == text:
        translated_text = None

    return translated_text


def _request_translation_payload(text: str) -> list | dict:
    last_exception: httpx.HTTPError | None = None
    for attempt in range(1, TRANSLATION_REQUEST_ATTEMPTS + 1):
        try:
            response = httpx.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": "auto",
                    "tl": "zh-CN",
                    "dt": "t",
                    "q": text,
                },
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/136.0.0.0 Safari/537.36"
                    )
                },
                timeout=15.0,
                follow_redirects=True,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            last_exception = exc
            if attempt >= TRANSLATION_REQUEST_ATTEMPTS:
                break
            time.sleep(TRANSLATION_RETRY_BACKOFF_SECONDS * attempt)
    assert last_exception is not None
    raise last_exception