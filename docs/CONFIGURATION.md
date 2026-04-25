# Configuration

## Environment variables

### `VERA_MEMORY_WORKSPACE`

Path to the workspace containing `MEMORY.md`, `memory/` and `vector_memory/`.

```bash
export VERA_MEMORY_WORKSPACE=/path/to/workspace
```

If unset, most commands use the current repository directory.

### `VERA_MEMORY_DB`

Optional explicit SQLite DB path.

```bash
export VERA_MEMORY_DB=/path/to/vector_memory/memory.db
```

Normally you do not need this.

## Important directories

| Path | Purpose | Commit? |
|---|---|---|
| `MEMORY.md` | optional curated long-term memory | only if public/synthetic |
| `memory/*.md` | source notes/runbooks/daily logs | only if public/synthetic |
| `memory/golden-queries.json` | regression tests | yes |
| `vector_memory/` | generated index/SQLite | no |
| `logs/` | health gate logs | no |
| `backups/` | local backups | no |

## File classification

Files are categorized using path/name heuristics. Categories influence small
ranking boosts and diagnostics. Current broad categories include:

- infrastructure
- service
- troubleshooting
- scripts
- storage
- daily_notes
- long_term_memory
- knowledge

This is intentionally simple and can be customized in `enhanced_memory.py`.

## Ranking thresholds

Confidence labels are derived from scores:

- `HIGH`: score >= 0.3
- `MEDIUM`: score >= 0.1
- lower scores are usually weak context

Tune these only after adding golden queries.

## Dependencies

Runtime dependencies:

- Python 3.10+
- numpy
- scipy
- scikit-learn

No hosted embedding provider is required.
