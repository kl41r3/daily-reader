"""Gutenberg source via the Gutendex catalog API + gutenberg.org plain text.

We use Gutendex for metadata (it exposes download_count, a strong canon signal),
restrict to English public-domain works, and bias toward authors whose era reads
as modern English.
"""

from __future__ import annotations

import logging
import re

from ..config import CURATION
from ..http import get_json, get_text
from ..models import WorkRef

log = logging.getLogger(__name__)

GUTENDEX = "https://gutendex.com/books/"

# Topic -> our genre bucket. Gutendex `topic` matches subjects + bookshelves.
# Expanded to cover the preferred genres: speeches, letters, literary nonfiction,
# historical writing, travel, science, biography, war correspondence.
TOPIC_GENRES: dict[str, str] = {
    # Fiction
    "fiction": "prose",
    "short stories": "story",
    # Poetry
    "poetry": "poetry",
    # Reality-grounded nonfiction and primary documents
    "speeches": "speech",
    "essays": "essay",
    "biography": "nonfiction",
    "history": "nonfiction",
    "travel": "nonfiction",
    "science": "nonfiction",
    "war": "nonfiction",
    "letters": "letter",
}

_BOILERPLATE_START = re.compile(
    r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", re.IGNORECASE
)
_BOILERPLATE_END = re.compile(
    r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK.*?\*\*\*", re.IGNORECASE
)


def _pick_text_url(formats: dict[str, str]) -> str | None:
    """Prefer a UTF-8 plain-text format; fall back to any text/plain."""
    for mime, url in formats.items():
        if mime.startswith("text/plain") and "utf-8" in mime.lower():
            return url
    for mime, url in formats.items():
        if mime.startswith("text/plain"):
            return url
    return None


_REFERENCE_PATTERNS = re.compile(
    r"(factbook|almanac|dictionary|encyclopedia|catalogue|index|"
    r"annual report|bulletin|gazetteer|hand.?book|manual|"
    r"specifications|regulations|ordinances|by.?laws)",
    re.IGNORECASE,
)


def _eligible(book: dict, min_death_year: int) -> bool:
    if book.get("media_type") != "Text":
        return False
    if "en" not in (book.get("languages") or []):
        return False
    if book.get("copyright") is True:  # keep public domain only
        return False
    # Exclude translations — we want original English composition only.
    if book.get("translators"):
        return False
    # Exclude reference / non-literary works.
    title = book.get("title") or ""
    if _REFERENCE_PATTERNS.search(title):
        return False
    authors = book.get("authors") or []
    if not authors:
        return False
    # At least one author whose death year reads as modern English (or unknown).
    for a in authors:
        dy = a.get("death_year")
        if dy is None or dy >= min_death_year:
            return True
    return False


def _to_workref(book: dict, genre: str) -> WorkRef | None:
    text_url = _pick_text_url(book.get("formats") or {})
    if not text_url:
        return None
    authors = book.get("authors") or [{}]
    author = authors[0].get("name") or "Unknown"
    return WorkRef(
        source_kind="gutenberg",
        source_id=str(book["id"]),
        title=book.get("title", "Untitled").strip(),
        author=author,
        author_death_year=authors[0].get("death_year"),
        genre=genre,
        download_count=int(book.get("download_count") or 0),
        text_url=text_url,
    )


def fetch_pool(
    *, pages_per_topic: int = 2, min_death_year: int | None = None
) -> list[WorkRef]:
    """Build a diverse candidate pool across genres, sorted by popularity.

    Gutendex returns results sorted by download_count desc by default, so paging
    a couple of pages per topic gives the canonical, most-read works first.
    """
    min_death_year = min_death_year or CURATION.min_author_death_year
    seen_ids: set[str] = set()
    pool: list[WorkRef] = []

    for topic, genre in TOPIC_GENRES.items():
        url: str | None = f"{GUTENDEX}?languages=en&copyright=false&topic={topic.replace(' ', '%20')}"
        for _ in range(pages_per_topic):
            if not url:
                break
            try:
                data = get_json(url)
            except Exception as exc:  # noqa: BLE001 - network is best-effort
                log.warning("Gutendex fetch failed for topic %s: %s", topic, exc)
                break
            for book in data.get("results", []):
                if not _eligible(book, min_death_year):
                    continue
                ref = _to_workref(book, genre)
                if ref and ref.source_id not in seen_ids:
                    seen_ids.add(ref.source_id)
                    pool.append(ref)
            url = data.get("next")

    log.info("Built Gutenberg pool: %d works across %d topics", len(pool), len(TOPIC_GENRES))
    return pool


def strip_boilerplate(raw: str) -> str:
    """Remove Project Gutenberg header/footer; return just the work's text."""
    start = _BOILERPLATE_START.search(raw)
    end = _BOILERPLATE_END.search(raw)
    body = raw[start.end() : end.start()] if start and end else raw
    # Collapse the 3+ blank lines Gutenberg uses, keep paragraph breaks.
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    return body


def fetch_text(work: WorkRef) -> str:
    if not work.text_url:
        raise ValueError(f"Work {work.source_id} has no text URL")
    raw = get_text(work.text_url)
    return strip_boilerplate(raw)
