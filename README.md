# Local Memory Platform

Local-first memory retrieval for agents and personal automation.

It indexes Markdown notes into a local SQLite-backed vector/BM25 store and
returns raw, explainable search results — no hosted embeddings required.

## Features

- Markdown-first memory (`memory/*.md`, `MEMORY.md`)
- TF-IDF + BM25 hybrid retrieval
- Explainable ranking (`why`, `score_parts`, `legacy_score`)
- SQLite metadata, rebuild history and search telemetry
- Soft-forget / deprecation lifecycle notes
- Golden query regression tests
- Health gate script for CI/cron

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# build index
./memory-cli.sh rebuild

# search
./memory-cli.sh search "cloudflare tunnel 502 error"

# run health gates
./scripts/memory-health-gate.sh
```

## Workspace layout

```text
MEMORY.md                  # optional long-term curated memory
memory/*.md                # daily notes, runbooks, docs
memory/golden-queries.json # retrieval regression suite
vector_memory/             # generated index + SQLite DB
```

Set a custom workspace with:

```bash
export VERA_MEMORY_WORKSPACE=/path/to/workspace
```

## Safety / privacy

This project is designed for local use. Do not commit your real memory files,
API keys, private chat logs, or generated `vector_memory/` databases to a public
repo.

## Current extraction status

This is an extraction from Vera Memory 2.0. Legacy entry points are preserved for
compatibility while the code is gradually moved into `memory_platform/`.
