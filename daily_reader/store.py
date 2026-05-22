"""Persistence for published issues: one JSON file per day under data/issues/.

Issues are immutable once written; rebuilding the site only reads them.
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import ISSUES_DIR
from .models import Issue


def issue_path(slug: str, *, issues_dir: Path | None = None) -> Path:
    return (issues_dir or ISSUES_DIR) / f"{slug}.json"


def save_issue(issue: Issue, *, issues_dir: Path | None = None) -> Path:
    d = issues_dir or ISSUES_DIR
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{issue.slug}.json"
    path.write_text(issue.model_dump_json(indent=2), encoding="utf-8")
    return path


def load_issue(path: Path) -> Issue:
    return Issue.model_validate_json(path.read_text(encoding="utf-8"))


def load_all_issues(*, issues_dir: Path | None = None) -> list[Issue]:
    """All issues, newest first."""
    d = issues_dir or ISSUES_DIR
    if not d.exists():
        return []
    issues = [load_issue(p) for p in d.glob("*.json")]
    return sorted(issues, key=lambda i: i.slug, reverse=True)


def has_issue(slug: str, *, issues_dir: Path | None = None) -> bool:
    return issue_path(slug, issues_dir=issues_dir).exists()
