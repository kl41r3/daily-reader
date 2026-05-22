"""LLM passage extraction.

Books: map-reduce. We scan the work in chunks, ask for the most striking
self-contained passage per chunk, then pick and annotate the best overall.
Articles (Marginalian): one pass, preferring the embedded primary-source quote.

The model also produces a minimal context note, 1-3 hard-sentence annotations, and
1-2 Wikipedia/related links -- everything the daily reader needs for close reading.
"""

from __future__ import annotations

import logging
import re

from pydantic import ValidationError

from ..config import CURATION
from ..llm import chat_json
from ..models import Extraction, Link, WorkRef

log = logging.getLogger(__name__)

_VOICE = (
    "You curate one short passage per day for an advanced English reader who studies "
    "prose like a musician studies a score: slowly, structurally, rhythmically, precisely. "
    "Every text must survive microscopic reading — word by word, sentence by sentence. "
    "The reader is extremely sensitive to linguistic quality; bad prose is cognitive pollution.\n\n"
    "Choose ONLY writing that emerges from contact with reality: historical events, "
    "physical environments, human action, political reality, war, exploration, science, "
    "cities, nature, machinery, letters, field observation, travel, memory, concrete scenes. "
    "Language grounded in the real world — not floating in abstraction.\n\n"
    "REJECT outright:\n"
    "- Moralizing, life advice, abstract philosophy, 'how to live'\n"
    "- Motivational writing, inspirational prose, TED-talk style\n"
    "- Internet intellectualism, generic wisdom, therapeutic language\n"
    "- 'Smart chicken soup' — the author trying to improve the reader\n"
    "- AI-sounding rhythm, cliché, bloated prose, flattened English\n"
    "- Translations into English — original English composition only\n\n"
    "PREFER: precision, rhythm, structural elegance, memorable sentences, authentic voice, "
    "lexical density, reread value. Sharp, disciplined prose over ornamental prose. "
    "A vivid war dispatch or a razor-sharp letter beats a grand philosophical reflection."
)

_RULES = (
    "Rules:\n"
    "(1) Copy VERBATIM from the source — no edits, no introduced ellipses, no paraphrase.\n"
    "(2) Self-contained: must make sense standing alone.\n"
    f"(3) Length: {CURATION.passage_min_words}-{CURATION.passage_max_words} words.\n"
    "(4) Skip tables of contents, prefaces, license text, chapter headers.\n"
    "(5) REALITY OVER ABSTRACTION: reject passages that are mainly reflection, argument, "
    "moral instruction, or general statements about life — however eloquent. Choose writing "
    "grounded in events, places, actions, observations, physical detail.\n"
    "(6) ENGLISH QUALITY: prose must have precision, rhythm, structural integrity. "
    "Reject bloated, clichéd, or rhythmically flat writing.\n"
    "(7) NO TRANSLATIONS: the text must be originally composed in English.\n"
    "(8) NOTHING that feels like the author is trying to improve the reader."
)

_MAP_SYS = _VOICE + " Return strict JSON."
_REDUCE_SYS = _VOICE + " Return strict JSON."

_OUTPUT_SPEC = (
    'Return JSON: {"passage": str (verbatim), '
    '"context_note": str (<=2 sentences locating this passage — where, when, what is '
    'happening; factual, no praise, no adjectives like "beautiful" or "masterful"), '
    '"annotations": [{"quote": exact phrase from passage, "note": plain-English '
    'unpacking of meaning or syntax}] (1-3 items, only genuinely difficult phrases; '
    '[] if none), '
    '"links": [{"title": str, "url": str}] (1-2 genuinely useful further-reading links: '
    'a Wikipedia page, the full-text source, a reputable archive — whatever deepens '
    'understanding of this passage; prefer real stable URLs; omit rather than invent)}'
)


def _chunks(text: str) -> list[str]:
    size = CURATION.chunk_chars
    raw = [text[i : i + size] for i in range(0, len(text), size)]
    if len(raw) <= CURATION.max_chunks:
        return raw
    # Sample evenly across the work so we see beginning, middle, and end.
    step = len(raw) / CURATION.max_chunks
    return [raw[int(i * step)] for i in range(CURATION.max_chunks)]


def _map_chunk(work: WorkRef, chunk: str) -> str | None:
    user = (
        f"Work: {work.title} by {work.author}. {_RULES}\n\n"
        "From the TEXT below, choose the single best passage for close reading — "
        "reality-grounded, precise, rhythmically alive English prose. Return JSON "
        '{"passage": str, "approx_words": int}. '
        "If this chunk contains only abstract reflection, moral argument, or "
        'flattened prose with no concrete grounding in events/places/actions, '
        'return {"passage": ""}.\n\nTEXT:\n'
        + chunk
    )
    try:
        data = chat_json(_MAP_SYS, user, temperature=0.4)
    except Exception as exc:  # noqa: BLE001
        log.warning("map step failed: %s", exc)
        return None
    passage = (data.get("passage") or "").strip()
    return passage or None


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _verify_verbatim(passage: str, source: str) -> bool:
    return _normalize(passage)[:120] in _normalize(source)


def _coerce_links(items: list) -> list[Link]:
    links: list[Link] = []
    for it in items or []:
        try:
            links.append(Link(title=str(it.get("title", "")).strip() or "Reference", url=it["url"]))
        except (ValidationError, KeyError, TypeError):
            continue
    return links[:2]


def _finalize(data: dict, source_text: str) -> Extraction:
    passage = (data.get("passage") or "").strip()
    if not passage:
        raise ValueError("Extraction produced no passage")
    wc = len(passage.split())
    if wc < CURATION.passage_min_words:
        raise ValueError(
            f"Passage too short: {wc} words (min {CURATION.passage_min_words})"
        )
    if wc > CURATION.passage_max_words * 1.2:
        raise ValueError(
            f"Passage too long: {wc} words (max {CURATION.passage_max_words})"
        )
    if source_text and not _verify_verbatim(passage, source_text):
        log.warning("Passage may not be verbatim (kept anyway; check source).")
    annotations = []
    for a in data.get("annotations") or []:
        q, n = str(a.get("quote", "")).strip(), str(a.get("note", "")).strip()
        if q and n:
            annotations.append({"quote": q, "note": n})
    return Extraction(
        passage=passage,
        context_note=(data.get("context_note") or "").strip(),
        attributed_author=(data.get("attributed_author") or "").strip(),
        attributed_title=(data.get("attributed_title") or "").strip(),
        annotations=annotations,
        links=_coerce_links(data.get("links")),
        word_count=len(passage.split()),
    )


def extract_from_book(work: WorkRef, text: str) -> Extraction:
    candidates = [c for c in (_map_chunk(work, ch) for ch in _chunks(text)) if c]
    if not candidates:
        raise ValueError(f"No candidate passages found in {work.title}")

    numbered = "\n\n".join(f"[{i}]\n{c}" for i, c in enumerate(candidates))
    user = (
        f"Work: {work.title} by {work.author}. {_RULES}\n\n"
        "Below are candidate passages. Pick the SINGLE best one for close reading — "
        "reality-grounded, precise, rhythmically alive prose. Favor a vivid scene, "
        "a sharp dispatch, a memorable letter, a concrete observation over any "
        "reflective or general passage. Then "
        f"{_OUTPUT_SPEC}\n\nCANDIDATES:\n{numbered}"
    )
    data = chat_json(_REDUCE_SYS, user, temperature=0.4)
    return _finalize(data, text)


_ARTICLE_OUTPUT_SPEC = (
    'Return JSON: {"passage": str (verbatim PRIMARY-SOURCE quotation, '
    'NOT Maria Popova\'s own commentary), '
    '"attributed_author": str (the REAL author being quoted, e.g. "Bertrand Russell"), '
    '"attributed_title": str (title of the work the passage is from, or "" if unknown), '
    '"context_note": str (<=2 sentences naming that author/work and what the passage '
    'is about; factual, no praise), '
    '"annotations": [{"quote": exact phrase from passage, "note": plain-English unpacking}] '
    '(1-3 genuinely hard bits; [] if none), '
    '"links": [{"title": str, "url": str}] (1-2 real further-reading links; omit if unsure)}'
)


def extract_from_article(work: WorkRef, article_text: str) -> Extraction:
    """Use Marginalian as a discovery engine: find primary-source quotes, not commentary."""
    user = (
        f"Source: a Marginalian essay titled {work.title!r}. The text marks embedded "
        "quotations with <<QUOTE>> ... <</QUOTE>>. "
        "Your job is to find a PRIMARY-SOURCE passage worth reading slowly — the actual "
        "author being quoted (e.g. a letter, a memoir, a speech, a literary passage), "
        "NOT Maria Popova's own commentary or interpretation. "
        "CRITICAL: the quoted passage must be concrete and reality-grounded. If every "
        "quote in this article is abstract reflection, philosophy, opinion, or 'wisdom "
        'about life\', return {"passage": ""}. '
        f"{_RULES}\n\n{_ARTICLE_OUTPUT_SPEC}\n\nTEXT:\n{article_text}"
    )
    data = chat_json(_REDUCE_SYS, user, temperature=0.4)
    # The quoted passage won't match article whitespace exactly; skip strict verify.
    return _finalize(data, "")
