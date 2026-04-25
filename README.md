# Local Memory Platform

> Local-first, Markdown-native memory retrieval for personal agents and automation.

Local Memory Platform turns a folder of Markdown notes into a searchable memory
system with hybrid TF-IDF/BM25 retrieval, SQLite metadata, explainable ranking,
telemetry, soft-forget lifecycle notes and golden-query regression tests.

It is designed for people who want useful agent memory without sending their
private notes to hosted embedding APIs.

## Why this exists

Most agent memory systems fail in boring ways:

- they depend on external embedding providers;
- they hide why a result ranked highly;
- they silently rot as notes evolve;
- they make deletion/destructive cleanup too easy;
- they have no regression tests for retrieval quality.

This project optimizes for the opposite:

- **local-first** indexing;
- **plain Markdown** as source of truth;
- **raw, inspectable results**;
- **explainable scores**;
- **soft-forget/deprecation instead of destructive deletion**;
- **golden queries** to catch retrieval regressions.

## Features

- Markdown-first memory: `MEMORY.md` + `memory/*.md`
- Hybrid search: TF-IDF semantic-ish similarity + BM25 exact matching
- Explainable ranking:
  - `score`
  - `tfidf_score`
  - `bm25_score`
  - `legacy_score`
  - `score_parts`
  - `why`
- SQLite metadata store:
  - indexed files/chunks
  - rebuild history
  - search telemetry
  - lifecycle memory items
- Soft-forget/deprecation workflow
- Daily distillation helper
- Golden query regression tests
- Health gate for CI/cron
- No hosted embeddings required

## Quick start

```bash
git clone <your-repo-url> local-memory-platform
cd local-memory-platform

python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Build the local index
./memory-cli.sh rebuild

# Search your memory
./memory-cli.sh search "cloudflare tunnel 502 error"

# Run diagnostics + regression tests
./scripts/memory-health-gate.sh
```

Expected search output looks like:

```text
🔍 Found 3 results in 20ms:

1. [HIGH] memory/example-services.md#0 (score: 0.629)
   🧭 why: semantic:0.20, exact:1.00, entities:cloudflare, trusted-source
   📊 parts: semantic=0.30, exact=1.00, recency=1.00, ...
   💬 "Tengo en memoria que..."
   # Example Services ...
```

## Workspace layout

```text
.
├── MEMORY.md                    # optional curated long-term memory
├── memory/                      # Markdown notes, runbooks, daily logs
│   ├── README.md
│   ├── example-services.md
│   └── golden-queries.json      # retrieval regression suite
├── vector_memory/               # generated index and SQLite DB (gitignored)
├── enhanced_memory.py           # legacy-compatible CLI/engine entry point
├── memory_db.py                 # SQLite metadata/lifecycle/telemetry
├── memory_shards.py             # optional category shard support
├── memory-cli.sh                # shell CLI
├── memory_platform/             # compatibility package for future refactor
└── scripts/
    ├── memory-golden-test.py
    ├── memory-health-gate.sh
    └── memory-rebuild.sh
```

Use another folder as the workspace with:

```bash
export VERA_MEMORY_WORKSPACE=/path/to/your/memory-workspace
```

## Basic workflow

### 1. Add memory

Write Markdown in `memory/`:

```markdown
# Service: Jellyfin

- Host: docker-server
- Compose path: `/srv/stacks/media/docker-compose.yml`
- If playback buffers, check container health and transcoding logs.
```

Or keep high-signal durable facts in `MEMORY.md`.

### 2. Rebuild index

```bash
./memory-cli.sh rebuild
```

### 3. Search

```bash
./memory-cli.sh search "jellyfin playback buffering transcoding"
```

### 4. Add regression tests

Edit `memory/golden-queries.json`:

```json
[
  {
    "query": "jellyfin playback buffering",
    "expected_path_contains_any": ["jellyfin", "media"],
    "expected_content_contains_any": ["transcoding", "playback"],
    "min_score": 0.2
  }
]
```

Then run:

```bash
./memory-cli.sh golden-test
```

## CLI reference

Core commands:

```bash
./memory-cli.sh search "query"      # search memory
./memory-cli.sh log "desc"          # append an experience to today's daily note
./memory-cli.sh unified "query"     # vector + optional local sources
```

System commands:

```bash
./memory-cli.sh health               # quick health summary
./memory-cli.sh status               # detailed status
./memory-cli.sh doctor               # diagnostics
./memory-cli.sh rebuild              # incremental rebuild
./memory-cli.sh telemetry            # recent search stats
./memory-cli.sh golden-test          # regression suite
./memory-cli.sh backup               # local backup of index/scripts
```

Lifecycle commands:

```bash
./memory-cli.sh remember "fact"                # durable item
./memory-cli.sh forget "old pattern" "reason" # soft-deprecate; does not delete
./memory-cli.sh distill                        # summarize a daily note
```

Health gate:

```bash
./scripts/memory-health-gate.sh
./scripts/memory-health-gate.sh --distill --backup
```

## Soft-forget model

`forget` does **not** erase history. It records a deprecation item and lets the
ranker down-rank stale matching content while allowing the deprecation note to
surface as corrective context.

Example:

```bash
./memory-cli.sh forget "old docker path /opt/stacks" "moved to /srv/stacks"
```

This preserves auditability and avoids the classic memory bug: deleting the
thing you later need to understand why answers changed.

## Golden query philosophy

Golden queries should test usefulness, not exact internal categories.

Good checks:

- expected top path contains `cloudflare-tunnel`
- expected content contains `502` and `cloudflared`
- minimum score is above `0.2`

Brittle checks:

- result category must be exactly `troubleshooting`
- result must be chunk `#3`
- score must equal a specific float

Retrieval improves over time; tests should catch bad answers, not harmless
ranking implementation changes.

## Privacy and safety

This repository should contain only code and synthetic examples.

Do **not** commit:

- real `memory/*.md` with private data;
- generated `vector_memory/` databases;
- `.env` files;
- API keys, tokens, passwords;
- private chat/email exports;
- production runbooks with secrets.

Run a scan before publishing:

```bash
grep -RInE "TOKEN|SECRET|API_KEY|password|passwd|Bearer|192\.168\.|@gmail|telegram" . \
  --exclude-dir=.git --exclude-dir=vector_memory --exclude='*.pyc'
```

See [`SECURITY.md`](SECURITY.md).

## Architecture

High-level flow:

```text
Markdown files
   │
   ▼
chunking + metadata extraction
   │
   ├── TF-IDF sparse vectors
   ├── BM25 exact-match index
   └── SQLite metadata DB
          │
          ├── files/chunks
          ├── search telemetry
          ├── rebuild history
          └── lifecycle/deprecation items
   │
   ▼
explainable ranking
   │
   ▼
raw results with score_parts + why
```

More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Current status

This is a cleaned public extraction from a working private memory system. The
legacy-compatible `enhanced_memory.py` entry point is intentionally preserved.
The next evolution is to move internals gradually into `memory_platform/` while
keeping the CLI stable and golden tests green.

## Roadmap

- Package internals fully under `memory_platform/`
- Add pytest-based tests around golden suite and lifecycle behavior
- Add import/export utilities for common note systems
- Add optional web/API server behind explicit auth
- Add configurable entity extraction instead of built-in defaults
- Improve contradiction/supersession workflows

## License

MIT. See [`LICENSE`](LICENSE).
