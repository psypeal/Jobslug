# Contributing to Jobslug

Keep contributions focused on read-only Liepin search and local ranking. The agent decides what evidence to supply. The connector may call only the official search operation. Do not add credentials, scraping, external relays, recruiter messaging, application actions or real job and CV data.

## Reproduce a change

Use Python 3.11 or later and uv. From the source root, run the commands below. Dependency installation may need a connection. The checks themselves use fictional data.

```sh
uv sync --locked
uv run --frozen ruff check src tests benchmarks scripts
uv run --frozen ruff format --check src tests benchmarks scripts
uv run --frozen mypy src
uv run --frozen python -m pytest -q
uv run --frozen python -m benchmarks.evaluate
uv run --frozen python -m benchmarks.cv_demo
uv run --frozen python -m benchmarks.detail_demo
uv run --frozen python scripts/check_stdio.py
uv run --frozen python scripts/prepare_release.py
```

For a ranking change, include a failing fictional example, its corrected outcome, and a test with the input order reversed. Show whether the change affects eligibility, review priority or a tie. Preserve the reason and references for each decision. The public fixtures measure regressions on known examples. Claims about broader job relevance need separate, independently judged examples.

### Compare rankings

The [five fictional cases](benchmarks/synthetic.json) require an explicit city. The evaluation compares group-aware nDCG@5 against first-seen and literal-title order and checks abstention separately. Run `uv run --frozen python -m benchmarks.evaluate --resolve-districts` to see where district inference changes the results.

To compare the same jobs across two builds, substitute the Python executable from a trusted prior installation.

```sh
uv run --frozen python -m benchmarks.cv_demo --snapshot | \
  uv run --frozen python -m benchmarks.cv_compare \
    --baseline-python /path/to/trusted/prior/bin/python
```

## Review a release draft

The preparation script uses a positive list of public files, checks documentation links and builds a source archive, wheel and source distribution in `dist/`. Review `release-files.txt` whenever files change. Run the offline example and CLI/MCP comparison from a fresh wheel installation outside the source tree. Inspect the file inventory, notices and checksums before tagging. Verify the repository history separately if one is used.

A local build never publishes a release. Confirm the project license, provider conditions, release scope and destination before publishing. Include no private research, access credentials, user data, development caches or raw provider results.
