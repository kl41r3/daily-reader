"""Schema-validated data structures. External/LLM data is parsed into these
before use, so the rest of the code can trust its inputs.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, HttpUrl


class WorkRef(BaseModel):
    """A candidate work in the curation pool (immutable record)."""

    model_config = {"frozen": True}

    source_kind: str  # "gutenberg" | "marginalian"
    source_id: str  # gutenberg id, or marginalian slug/url
    title: str
    author: str
    author_death_year: int | None = None
    genre: str = "prose"  # prose | poetry | essay | speech | story
    download_count: int = 0  # popularity / canon signal
    text_url: str | None = None  # where to fetch the full text


class Link(BaseModel):
    model_config = {"frozen": True}

    title: str
    url: HttpUrl


class Annotation(BaseModel):
    """One hard sentence/phrase explained for word-by-word reading."""

    model_config = {"frozen": True}

    quote: str = Field(..., description="The exact difficult phrase from the passage.")
    note: str = Field(..., description="Plain-English unpacking of meaning/syntax.")


class Extraction(BaseModel):
    """The LLM's structured output for a chosen work."""

    model_config = {"frozen": True}

    passage: str = Field(..., description="Verbatim excerpt, unaltered.")
    context_note: str = Field(
        "", description="<=2 sentences locating the passage. No praise, no fluff."
    )
    # For quoted sources (e.g. Marginalian): the real author/work being quoted,
    # used for the byline instead of the aggregator's headline. Empty for books.
    attributed_author: str = ""
    attributed_title: str = ""
    annotations: list[Annotation] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
    word_count: int = 0


class Issue(BaseModel):
    """One published day. Serialized to data/issues/<date>.json and rendered to HTML."""

    model_config = {"frozen": True}

    date: date
    slug: str  # stable id, e.g. 2026-05-21
    source_kind: str
    title: str
    author: str
    genre: str
    source_url: str | None = None
    passage: str
    context_note: str = ""
    annotations: list[Annotation] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)
