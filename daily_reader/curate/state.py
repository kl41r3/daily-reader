"""SQLite-backed curation state: the candidate pool and the served history.

Selection strategy (how the LLM "explores" the corpus like a curious human):
- Works are weighted by download_count (canon signal), so we naturally start from
  the most-read works and descend into deeper cuts over time.
- Selection is weighted-random, not argmax, so the daily pick has serendipity.
- Genre/source buckets rotate by weight so the diet stays varied.
- Served works never repeat; an author has a cooldown so no two close days share a voice.
"""

from __future__ import annotations

import logging
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from ..config import CURATION
from ..models import WorkRef

log = logging.getLogger(__name__)

# Relative weights for picking the day's bucket. Tunable; missing buckets are skipped.
# Heavily weighted toward reality-grounded writing: speeches, letters, literary nonfiction,
# and sharp fiction. Abstract-leaning sources (pure essay collections without narrative
# grounding) are kept lower; the LLM's taste filter provides a second pass.
BUCKET_WEIGHTS: dict[str, float] = {
    # Reality-grounded primary documents and nonfiction.
    "gutenberg:speech": 5.0,
    "gutenberg:letter": 4.0,
    "gutenberg:nonfiction": 4.0,   # History, travel, biography, science, war
    # Fiction: sharp prose, scenes, dialogue, atmosphere.
    "gutenberg:story": 4.0,
    "gutenberg:prose": 3.0,
    # Essays (literary nonfiction, memoir fragments — LLM filters for concreteness).
    "gutenberg:essay": 3.0,
    # Poetry (carefully selected; LLM rejects abstract/ornamental).
    "gutenberg:poetry": 2.0,
    # Marginalian as discovery engine for primary texts (not commentary).
    "marginalian:essay": 2.0,
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS works (
    source_kind TEXT NOT NULL,
    source_id   TEXT NOT NULL,
    title       TEXT NOT NULL,
    author      TEXT NOT NULL,
    author_death_year INTEGER,
    genre       TEXT NOT NULL,
    download_count INTEGER NOT NULL DEFAULT 0,
    text_url    TEXT,
    added_at    TEXT NOT NULL,
    PRIMARY KEY (source_kind, source_id)
);
CREATE TABLE IF NOT EXISTS served (
    slug        TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    source_id   TEXT NOT NULL,
    author      TEXT NOT NULL,
    served_at   TEXT NOT NULL
);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or CURATION_DB_PATH()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def CURATION_DB_PATH() -> Path:  # indirection so tests can monkeypatch config
    from ..config import STATE_DB

    return STATE_DB


def upsert_works(conn: sqlite3.Connection, works: list[WorkRef]) -> int:
    """Insert new works, refresh download_count/text_url for known ones."""
    now = date.today().isoformat()
    rows = [
        (
            w.source_kind, w.source_id, w.title, w.author, w.author_death_year,
            w.genre, w.download_count, w.text_url, now,
        )
        for w in works
    ]
    conn.executemany(
        """
        INSERT INTO works (source_kind, source_id, title, author, author_death_year,
                           genre, download_count, text_url, added_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_kind, source_id) DO UPDATE SET
            download_count=excluded.download_count,
            text_url=excluded.text_url,
            title=excluded.title
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def _bucket(kind: str, genre: str) -> str:
    return f"{kind}:{genre}"


def _recent_authors(conn: sqlite3.Connection, cooldown_days: int) -> set[str]:
    cutoff = (date.today() - timedelta(days=cooldown_days)).isoformat()
    cur = conn.execute("SELECT DISTINCT author FROM served WHERE served_at >= ?", (cutoff,))
    return {r["author"] for r in cur.fetchall()}


def _served_ids(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    cur = conn.execute("SELECT source_kind, source_id FROM served")
    return {(r["source_kind"], r["source_id"]) for r in cur.fetchall()}


def pick_work(conn: sqlite3.Connection, *, rng: random.Random | None = None) -> WorkRef | None:
    """Choose the next work to feature, honoring dedup, author cooldown, and bucket rotation."""
    rng = rng or random.Random()
    served = _served_ids(conn)
    cooled = _recent_authors(conn, CURATION.author_cooldown_days)

    cur = conn.execute("SELECT * FROM works")
    candidates: list[WorkRef] = []
    for r in cur.fetchall():
        if (r["source_kind"], r["source_id"]) in served:
            continue
        if r["author"] in cooled and r["source_kind"] != "marginalian":
            continue
        candidates.append(_row_to_work(r))

    if not candidates:
        return None

    # Group into buckets that still have candidates, pick a bucket by weight.
    by_bucket: dict[str, list[WorkRef]] = {}
    for w in candidates:
        by_bucket.setdefault(_bucket(w.source_kind, w.genre), []).append(w)

    # Only buckets with positive weight are eligible (excluded ones are skipped).
    buckets = [b for b in by_bucket if BUCKET_WEIGHTS.get(b, 1.0) > 0]
    if not buckets:
        return None
    weights = [BUCKET_WEIGHTS.get(b, 1.0) for b in buckets]
    bucket = rng.choices(buckets, weights=weights, k=1)[0]

    # Within the bucket, weighted-random by a flattened popularity score for serendipity.
    pool = by_bucket[bucket]
    scores = [max(1.0, w.download_count) ** 0.5 for w in pool]
    return rng.choices(pool, weights=scores, k=1)[0]


def mark_served(conn: sqlite3.Connection, slug: str, work: WorkRef) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO served (slug, source_kind, source_id, author, served_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (slug, work.source_kind, work.source_id, work.author, date.today().isoformat()),
    )
    conn.commit()


def _row_to_work(r: sqlite3.Row) -> WorkRef:
    return WorkRef(
        source_kind=r["source_kind"],
        source_id=r["source_id"],
        title=r["title"],
        author=r["author"],
        author_death_year=r["author_death_year"],
        genre=r["genre"],
        download_count=r["download_count"],
        text_url=r["text_url"],
    )


def pool_stats(conn: sqlite3.Connection) -> dict[str, int]:
    total = conn.execute("SELECT COUNT(*) AS n FROM works").fetchone()["n"]
    served = conn.execute("SELECT COUNT(*) AS n FROM served").fetchone()["n"]
    return {"works": total, "served": served}
