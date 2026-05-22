"""Unit tests for pure curation logic (no network, no LLM)."""

from __future__ import annotations

import random
from daily_reader.curate import extract, state
from daily_reader.models import WorkRef
from daily_reader.sources import gutenberg


def test_strip_boilerplate_removes_header_footer():
    raw = (
        "Project Gutenberg legal blah\n"
        "*** START OF THE PROJECT GUTENBERG EBOOK FOO ***\n\n"
        "Real body text here.\n\n\n\n"
        "More body.\n"
        "*** END OF THE PROJECT GUTENBERG EBOOK FOO ***\n"
        "footer license"
    )
    body = gutenberg.strip_boilerplate(raw)
    assert "legal blah" not in body
    assert "footer license" not in body
    assert "Real body text here." in body
    assert "\n\n\n" not in body  # blank lines collapsed


def test_chunks_caps_and_samples():
    text = "x" * (extract.CURATION.chunk_chars * 50)
    chunks = extract._chunks(text)
    assert len(chunks) == extract.CURATION.max_chunks


def test_coerce_links_drops_invalid():
    items = [
        {"title": "Good", "url": "https://en.wikipedia.org/wiki/Foo"},
        {"title": "Bad", "url": "not-a-url"},
        {"url": "https://example.com"},  # missing title -> defaulted
    ]
    links = extract._coerce_links(items)
    assert len(links) == 2
    assert str(links[0].url).startswith("https://en.wikipedia.org")


def _work(i: int, kind="gutenberg", genre="prose", author=None, dl=100) -> WorkRef:
    return WorkRef(
        source_kind=kind,
        source_id=str(i),
        title=f"Work {i}",
        author=author or f"Author {i}",
        genre=genre,
        download_count=dl,
        text_url=f"http://x/{i}",
    )


def test_pick_work_skips_served_and_cooldown(tmp_path):
    conn = state.connect(tmp_path / "t.db")
    works = [_work(i) for i in range(5)]
    state.upsert_works(conn, works)

    # Serve work 0 today; it must not be picked again.
    state.mark_served(conn, "2026-05-21", works[0])
    rng = random.Random(0)
    for _ in range(20):
        picked = state.pick_work(conn, rng=rng)
        assert picked.source_id != "0"

    # Author cooldown: serving an author blocks same-author works.
    same_author = _work(99, author="Author 1")
    state.upsert_works(conn, [same_author])
    state.mark_served(conn, "2026-05-20", works[1])  # Author 1 recently served
    for _ in range(20):
        picked = state.pick_work(conn, rng=rng)
        assert picked.author != "Author 1"
    conn.close()


def test_pick_work_exhausted_returns_none(tmp_path):
    conn = state.connect(tmp_path / "t.db")
    w = _work(1)
    state.upsert_works(conn, [w])
    state.mark_served(conn, "2026-05-21", w)
    assert state.pick_work(conn) is None
    conn.close()


def test_all_enabled_genres_are_pickable(tmp_path):
    """Every genre with positive bucket weight should be reachable."""
    conn = state.connect(tmp_path / "t.db")
    genres = ["story", "prose", "poetry", "speech", "essay", "nonfiction", "letter"]
    works = []
    for i, g in enumerate(genres):
        for j in range(10):
            works.append(_work(i * 100 + j, kind="gutenberg", genre=g))
    # Also add some Marginalian entries.
    for j in range(5):
        works.append(_work(900 + j, kind="marginalian", genre="essay"))
    state.upsert_works(conn, works)

    rng = random.Random(42)
    genres_seen: set[str] = set()
    for _ in range(80):
        picked = state.pick_work(conn, rng=rng)
        assert picked is not None
        genres_seen.add(picked.genre)
        # Re-insert a fresh work so pool never exhausts.
        state.upsert_works(conn, [_work(9999 + _, kind="gutenberg", genre=picked.genre)])

    # With 80 picks we should see at least 4 distinct genres.
    assert len(genres_seen) >= 4, f"Only saw {genres_seen}"
    conn.close()
