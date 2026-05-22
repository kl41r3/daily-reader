"""Render published issues to a static site (index + archive pages + Atom feed)."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .. import config
from ..models import Issue
from .feed import build_feed

log = logging.getLogger(__name__)

SIDEBAR_LIMIT = 80  # most recent issues shown in the nav


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(config.TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _common(recent: list[Issue]) -> dict:
    return {
        "site_title": config.SITE_TITLE,
        "site_tagline": config.SITE_TAGLINE,
        "base_url": config.SITE_BASE_URL,
        "recent": recent,
    }


def build_site(issues: list[Issue], *, out_dir: Path | None = None) -> Path:
    """Generate the full static site. `issues` should be newest-first."""
    out = out_dir or config.SITE_DIR
    if not issues:
        raise ValueError("No issues to build; run the pipeline first.")

    out.mkdir(parents=True, exist_ok=True)
    (out / "archive").mkdir(exist_ok=True)

    # Static assets.
    static_out = out / "static"
    if static_out.exists():
        shutil.rmtree(static_out)
    shutil.copytree(config.STATIC_DIR, static_out)

    env = _env()
    tmpl = env.get_template("issue.html")
    recent = issues[:SIDEBAR_LIMIT]
    common = _common(recent)

    # Index = latest issue, at site root (rel="").
    latest = issues[0]
    (out / "index.html").write_text(
        tmpl.render(issue=latest, current_slug=latest.slug, rel="", **common),
        encoding="utf-8",
    )

    # Archive page per issue (rel="../").
    for issue in issues:
        (out / "archive" / f"{issue.slug}.html").write_text(
            tmpl.render(issue=issue, current_slug=issue.slug, rel="../", **common),
            encoding="utf-8",
        )

    build_feed(issues, out / "feed.xml")
    log.info("Built site: %d issues -> %s", len(issues), out)
    return out
