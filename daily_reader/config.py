"""Central configuration. All paths and tunables live here (no hardcoded values elsewhere).

Secrets are loaded at runtime from env first, then a key file. They are never written
to the repo, logs, or generated output.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# --- Filesystem layout ----------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
ISSUES_DIR = DATA_DIR / "issues"  # one JSON per published day
SITE_DIR = PROJECT_ROOT / "site"  # generated static output (served by web server)
TEMPLATES_DIR = PROJECT_ROOT / "templates"
STATIC_DIR = PROJECT_ROOT / "static"
STATE_DB = DATA_DIR / "state.db"  # SQLite: candidate pool + served history

# --- Site identity --------------------------------------------------------

SITE_TITLE = "Daily Reading"
SITE_TAGLINE = "One passage a day, worth reading slowly."
# Public base URL of the deployed site; used for absolute links in the Atom feed.
SITE_BASE_URL = os.environ.get("DAILY_READER_BASE_URL", "http://localhost:8000").rstrip("/")
SITE_AUTHOR = "Daily Reading"


# --- LLM (DeepSeek, OpenAI-compatible) ------------------------------------

DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
# Default key-file location for local dev. On the server, set DEEPSEEK_API_KEY instead.
_DEFAULT_KEY_FILE = Path.home() / "ds-api.txt"


def load_api_key() -> str:
    """Return the DeepSeek API key from env or a key file. Never logged.

    Order: DEEPSEEK_API_KEY env var, then DEEPSEEK_API_KEY_FILE path, then the
    default ~/ds-api.txt. Raises with an actionable message if none is found.
    """
    env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env_key:
        return env_key

    key_file = Path(os.environ.get("DEEPSEEK_API_KEY_FILE", _DEFAULT_KEY_FILE))
    if key_file.is_file():
        key = key_file.read_text(encoding="utf-8").strip()
        if key:
            return key
        raise RuntimeError(f"Key file {key_file} is empty.")

    raise RuntimeError(
        "No DeepSeek API key found. Set DEEPSEEK_API_KEY, or DEEPSEEK_API_KEY_FILE, "
        f"or place the key at {_DEFAULT_KEY_FILE}."
    )


# --- Curation tunables ----------------------------------------------------


@dataclass(frozen=True)
class CurationConfig:
    """Knobs for selecting works and extracting passages.

    Public-domain canon only (Gutenberg = pre-~1929). We bias toward an era that
    reads as modern English, excluding the most archaic texts.
    """

    # Author must have died in or after this year to feel like modern English.
    min_author_death_year: int = 1850
    # Candidate pool size to maintain locally before we start serving.
    pool_target_size: int = 600
    # Don't reuse the same author within this many days.
    author_cooldown_days: int = 30
    # Passage length window (words) suited to close reading / silent recitation.
    passage_min_words: int = 90
    passage_max_words: int = 360
    # Map-reduce extraction: characters per chunk fed to the LLM.
    chunk_chars: int = 24_000
    # Max chunks sampled from a single (possibly huge) book.
    max_chunks: int = 20
    # HTTP politeness.
    http_timeout_s: float = 30.0
    user_agent: str = "daily-reader/0.1 (personal reading project)"


CURATION = CurationConfig()
