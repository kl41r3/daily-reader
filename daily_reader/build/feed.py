"""Atom feed generation from published issues."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from feedgen.feed import FeedGenerator

from .. import config
from ..models import Issue


def _entry_html(issue: Issue) -> str:
    parts: list[str] = []
    if issue.context_note:
        parts.append(f"<p><em>{escape(issue.context_note)}</em></p>")
    for para in issue.passage.split("\n\n"):
        parts.append(f"<p>{escape(para.strip())}</p>")
    if issue.links:
        items = "".join(
            f'<li><a href="{escape(str(l.url))}">{escape(l.title)}</a></li>' for l in issue.links
        )
        parts.append(f"<p>Further reading:</p><ul>{items}</ul>")
    return "\n".join(parts)


def build_feed(issues: list[Issue], out_path: Path, *, base_url: str | None = None) -> Path:
    base = (base_url or config.SITE_BASE_URL).rstrip("/")
    fg = FeedGenerator()
    fg.id(f"{base}/")
    fg.title(config.SITE_TITLE)
    fg.subtitle(config.SITE_TAGLINE)
    fg.author({"name": config.SITE_AUTHOR})
    fg.link(href=f"{base}/", rel="alternate")
    fg.link(href=f"{base}/feed.xml", rel="self")
    fg.language("en")
    fg.updated(datetime.now(timezone.utc))

    # feedgen prepends entries, so add oldest first to keep newest on top.
    for issue in sorted(issues, key=lambda i: i.slug):
        url = f"{base}/archive/{issue.slug}.html"
        fe = fg.add_entry()
        fe.id(url)
        fe.title(f"{issue.title} — {issue.author}")
        fe.link(href=url)
        fe.content(_entry_html(issue), type="html")
        published = datetime.combine(issue.date, datetime.min.time(), tzinfo=timezone.utc)
        fe.published(published)
        fe.updated(published)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fg.atom_file(str(out_path), pretty=True)
    return out_path
