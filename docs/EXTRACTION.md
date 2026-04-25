# Extraction Notes

This repository is a sanitized extraction of Vera Memory 2.0.

## What was included

- Core local retrieval engine:
  - `enhanced_memory.py`
  - `memory_db.py`
  - `memory_shards.py`
- CLI wrapper:
  - `memory-cli.sh`
- Regression and operations scripts:
  - `scripts/memory-golden-test.py`
  - `scripts/memory-health-gate.sh`
  - `scripts/memory-rebuild.sh`
- Thin compatibility package:
  - `memory_platform/`
- Synthetic sample memory and golden queries.

## What was intentionally excluded

- Private memory files.
- Telegram/Gmail history.
- Generated `vector_memory/` index.
- Raw dashboard/web UI.
- Local proactive extensions.
- Homelab-specific secrets, tokens, addresses and credentials.

## Current architecture caveat

The engine still preserves legacy entry points for compatibility. The long-term plan is to move implementation from `enhanced_memory.py` into `memory_platform/` modules behind the existing golden suite.
