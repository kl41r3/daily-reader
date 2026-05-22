"""Daily orchestration: refresh pool -> pick a work -> extract -> save -> rebuild site.

Idempotent per day: if today's issue already exists, we only rebuild the site.
Designed to be run by cron. Failures in pool refresh are non-fatal (we can still
serve from the existing pool); a failed extraction falls back to another work.
"""

from __future__ import annotations

import argparse
import logging
from datetime import date

from . import config
from .curate import extract, state
from .models import Issue
from .sources import gutenberg, marginalian
from .store import has_issue, load_all_issues, save_issue

log = logging.getLogger(__name__)

MAX_PICK_ATTEMPTS = 5


def refresh_pool(conn) -> None:
    """Pull fresh metadata from both sources into the candidate pool."""
    works = []
    try:
        works += gutenberg.fetch_pool(pages_per_topic=2)
    except Exception as exc:  # noqa: BLE001
        log.warning("Gutenberg pool refresh failed: %s", exc)
    try:
        works += marginalian.fetch_recent(limit=30)
    except Exception as exc:  # noqa: BLE001
        log.warning("Marginalian refresh failed: %s", exc)
    if works:
        n = state.upsert_works(conn, works)
        log.info("Pool refreshed: upserted %d works; %s", n, state.pool_stats(conn))


def _make_issue(work, extraction, slug: str, today: date) -> Issue:
    # Prefer the real quoted author/work (Marginalian) over the aggregator headline.
    title = extraction.attributed_title or work.title
    author = extraction.attributed_author or work.author
    return Issue(
        date=today,
        slug=slug,
        source_kind=work.source_kind,
        title=title,
        author=author,
        genre=work.genre,
        source_url=work.text_url,
        passage=extraction.passage,
        context_note=extraction.context_note,
        annotations=extraction.annotations,
        links=extraction.links,
    )


def produce_today(conn, *, today: date | None = None) -> Issue | None:
    """Select a work and extract a passage for today. Returns None if already done."""
    today = today or date.today()
    slug = today.isoformat()
    if has_issue(slug):
        log.info("Issue %s already exists; skipping extraction.", slug)
        return None

    tried: set[tuple[str, str]] = set()
    for attempt in range(MAX_PICK_ATTEMPTS):
        work = state.pick_work(conn)
        if work is None:
            log.error("Candidate pool exhausted.")
            return None
        if (work.source_kind, work.source_id) in tried:
            continue
        tried.add((work.source_kind, work.source_id))
        try:
            if work.source_kind == "marginalian":
                text = marginalian.fetch_text(work)
                if not marginalian.has_quotes(text):
                    raise ValueError("No embedded quotes in article")
                ext = extract.extract_from_article(work, text)
            else:
                text = gutenberg.fetch_text(work)
                ext = extract.extract_from_book(work, text)
        except Exception as exc:  # noqa: BLE001
            log.warning("Attempt %d (%s) failed: %s", attempt + 1, work.title, exc)
            continue

        issue = _make_issue(work, ext, slug, today)
        save_issue(issue)
        state.mark_served(conn, slug, work)
        log.info("Published %s: %s — %s (%d words)", slug, issue.title, issue.author, ext.word_count)
        return issue

    log.error("All %d pick attempts failed.", MAX_PICK_ATTEMPTS)
    return None


def rebuild_site() -> None:
    from .build.site import build_site

    issues = load_all_issues()
    if issues:
        build_site(issues)


def run_daily() -> None:
    conn = state.connect()
    try:
        refresh_pool(conn)
        produce_today(conn)
    finally:
        conn.close()
    rebuild_site()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Daily Reading pipeline")
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["run", "build", "pool", "stats"],
        help="run: full daily; build: re-render site; pool: refresh pool only; stats: show counts",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    if args.command == "run":
        run_daily()
    elif args.command == "build":
        rebuild_site()
    elif args.command == "pool":
        conn = state.connect()
        try:
            refresh_pool(conn)
        finally:
            conn.close()
    elif args.command == "stats":
        conn = state.connect()
        try:
            print(state.pool_stats(conn))
        finally:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
