"""The Marginalian source.

Maria Popova's essays embed primary-source literary/poetic quotations (blockquotes).
Those embedded quotes are the "fine grain" we want; the blog's own framing is kept
only as light context. We fetch recent articles from the RSS feed, then expose the
article body (with blockquotes marked) so the extractor can pull the best quotation.
"""

from __future__ import annotations

import logging

from bs4 import BeautifulSoup

from ..http import get_text
from ..models import WorkRef

log = logging.getLogger(__name__)

FEED_URL = "https://www.themarginalian.org/feed/"
QUOTE_OPEN = "<<QUOTE>>"
QUOTE_CLOSE = "<</QUOTE>>"


def fetch_recent(*, limit: int = 30) -> list[WorkRef]:
    """Return recent Marginalian articles as candidate works."""
    try:
        xml = get_text(FEED_URL)
    except Exception as exc:  # noqa: BLE001
        log.warning("Marginalian feed fetch failed: %s", exc)
        return []

    soup = BeautifulSoup(xml, "xml")
    works: list[WorkRef] = []
    for item in soup.find_all("item")[:limit]:
        link = (item.find("link").text if item.find("link") else "").strip()
        title = (item.find("title").text if item.find("title") else "").strip()
        if not link or not title:
            continue
        works.append(
            WorkRef(
                source_kind="marginalian",
                source_id=link,
                title=title,
                author="via The Marginalian",
                genre="essay",
                # Recency as a soft popularity proxy; feed order is newest-first.
                download_count=max(0, limit - len(works)),
                text_url=link,
            )
        )
    log.info("Fetched %d recent Marginalian articles", len(works))
    return works


def _content_node(soup: BeautifulSoup):
    for sel in ("div.article-content", "article", "div.entry-content", "main"):
        node = soup.select_one(sel)
        if node:
            return node
    return soup.body or soup


def fetch_text(work: WorkRef) -> str:
    """Return the article body as plain text, with blockquotes wrapped in markers
    so the extractor can prefer quoted primary-source material over commentary.
    """
    if not work.text_url:
        raise ValueError("Marginalian work has no URL")
    html = get_text(work.text_url)
    soup = BeautifulSoup(html, "lxml")
    node = _content_node(soup)

    # Drop noise.
    for junk in node.select("script, style, figure, figcaption, .newsletter, .donate, aside"):
        junk.decompose()

    # Mark blockquotes inline.
    for bq in node.find_all("blockquote"):
        text = bq.get_text(" ", strip=True)
        bq.replace_with(f"\n{QUOTE_OPEN}\n{text}\n{QUOTE_CLOSE}\n")

    text = node.get_text("\n", strip=True)
    # Tidy excessive blank lines.
    lines = [ln.strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def has_quotes(article_text: str) -> bool:
    return QUOTE_OPEN in article_text
