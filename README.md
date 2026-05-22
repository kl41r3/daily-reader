# Daily Reading

One close-reading-worthy English passage per day, served as a quiet RSS-reader-style
website plus an Atom feed. Built for silent recitation and word-by-word reading.

Sources (public-domain canon, ~1850–1928):
- **Project Gutenberg** via the Gutendex catalog API (metadata + plain text).
- **The Marginalian** — its embedded primary-source literary quotations.

## How curation works

The hard problem is staying *fresh* and *high quality* without enumerating the whole
corpus. The engine treats it like a curious human exploring a library:

1. **Pool** (`curate/state.py`, SQLite): both sources are pulled into a candidate pool.
   Gutenberg works carry `download_count` — a strong canon signal.
2. **Selection**: weighted-random (not argmax) so each day has serendipity; flattened by
   `sqrt(downloads)`. Genre/source **buckets rotate** by weight for variety. Served works
   never repeat, and each author has a cooldown so no two near days share a voice.
3. **Extraction** (`curate/extract.py`, DeepSeek): for books, a **map-reduce** scans the
   text in chunks, picks the most striking self-contained passage per chunk, then selects
   and annotates the best. For Marginalian articles, one pass prefers the quoted
   primary-source passage over the blog's commentary. Output: verbatim passage + a minimal
   context note + 1–3 hard-sentence annotations + 1–2 further-reading links.

## Usage

```bash
uv run python -m daily_reader.pipeline run     # full daily run (cron target)
uv run python -m daily_reader.pipeline build   # re-render site from saved issues
uv run python -m daily_reader.pipeline pool    # refresh candidate pool only
uv run python -m daily_reader.pipeline stats    # pool/served counts
uv run pytest                                   # unit tests (no network/LLM)
```

The DeepSeek key is read from `$DEEPSEEK_API_KEY`, else `$DEEPSEEK_API_KEY_FILE`, else
`~/ds-api.txt`. It is never written to the repo or output.

Set `DAILY_READER_BASE_URL` to the public site URL so the Atom feed uses absolute links.

## Output

- `data/issues/<date>.json` — one immutable issue per day.
- `data/state.db` — candidate pool + served history.
- `site/` — generated static site (`index.html`, `archive/<date>.html`, `feed.xml`).
  Serve `site/` with any static web server. Dark/light theme follows the OS and has a
  manual toggle.

## Deployment

Static-only on the server (no live backend): cron runs the pipeline and writes `site/`,
which a static web server serves. If a run fails, the previous day's site stays up.
See `deploy/` (added during deployment).
