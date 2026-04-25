# Architecture

Local Memory Platform is intentionally boring infrastructure: Markdown in,
explainable search results out.

## Goals

1. Keep source-of-truth memory human-editable.
2. Avoid hosted embedding dependencies.
3. Make ranking inspectable.
4. Preserve history through deprecation instead of destructive deletion.
5. Detect retrieval regressions with golden queries.

## Main components

```text
memory-cli.sh
   │
   ▼
enhanced_memory.py
   ├── SmartMemory
   ├── BM25
   ├── ranking helpers
   ├── lifecycle commands
   └── CLI commands
       │
       ├── memory_db.py
       │     └── SQLite metadata, telemetry, lifecycle
       │
       └── memory_shards.py
             └── optional category shards + cache
```

`memory_platform/` currently exists as a compatibility package. New code should
prefer importing from it, but implementation is still mostly in
`enhanced_memory.py` until the refactor is completed.

## Indexing pipeline

```text
1. Discover Markdown files
2. Classify file category
3. Split files into chunks
4. Extract lightweight metadata
   - path
   - category
   - tags
   - header context
   - char count
   - preview
5. Build sparse TF-IDF matrix
6. Build BM25 index
7. Sync chunk metadata to SQLite
8. Save generated artifacts in vector_memory/
```

Generated artifacts are local and should not be committed.

## Search pipeline

```text
query
  │
  ├── TF-IDF cosine similarity
  ├── BM25 exact/token matching
  ├── entity extraction
  ├── recency/source/role/criticality signals
  ├── deprecation penalty
  ▼
explainable_rank()
  ▼
sorted raw results
```

Each result includes:

- `score`
- `tfidf_score`
- `bm25_score`
- `legacy_score`
- `score_parts`
- `why`
- `path`
- `category`
- `tags`
- `content`

## Ranking signals

The current ranking model combines:

- semantic-ish TF-IDF similarity;
- BM25/exact matching;
- entity overlap;
- recency;
- criticality markers;
- source trust;
- role/decision/lesson hints;
- deprecation penalty.

The intended behavior is: exact useful matches dominate, operationally important
or trusted docs get small boosts, and deprecated content is down-ranked without
being erased.

## SQLite schema

SQLite stores operational metadata, not source-of-truth content.

Important tables:

- `files`
- `chunks`
- `categories`
- `rebuild_history`
- `search_telemetry`
- `memory_items`

`memory_items` supports lightweight lifecycle records:

- `fact`
- `lesson`
- `rule`
- `decision`
- `deprecation`
- `distillation`

## Soft-forget lifecycle

Deleting memory is risky. Instead, `forget` records a deprecation item:

```text
Deprecated pattern '<pattern>': <reason>
```

During ranking, matching stale content receives a penalty. Deprecation notes
are not penalized, so searches can surface the correction.

## Golden query tests

Golden queries live in `memory/golden-queries.json` and assert that important
queries return useful top results.

They validate:

- top path contains one of expected substrings;
- top content contains one of expected signals;
- score is above a minimum threshold;
- optional forbidden `why` markers are absent.

This is deliberately less brittle than exact score/chunk assertions.

## Health gate

`scripts/memory-health-gate.sh` runs:

1. `memory-cli.sh health`
2. `memory-cli.sh doctor`
3. `memory-cli.sh golden-test`

Optional flags:

- `--distill`
- `--backup`

Use this in CI or cron once your golden suite is stable.

## Refactor direction

The private system this was extracted from grew organically. The safe refactor
path is a strangler-fig approach:

1. Keep `enhanced_memory.py` behavior stable.
2. Add/expand golden tests.
3. Move one subsystem at a time into `memory_platform/`:
   - config
   - ingestion/chunking
   - ranking
   - storage
   - telemetry
   - lifecycle
4. Keep old CLI commands as wrappers.
5. Require health gate to pass after each move.
