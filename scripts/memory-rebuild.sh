#!/bin/bash
# Periodic memory index rebuild (cron job)
# Runs incremental rebuild - only processes changed files.
# Guarded with flock to prevent cron/heartbeat/manual overlap.

set -euo pipefail

ROOT="${VERA_MEMORY_WORKSPACE:-$(pwd)}"
LOCK_FILE="/tmp/vera-memory-rebuild.lock"
LOG_FILE="/tmp/memory-rebuild.log"

cd "$ROOT"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] rebuild skipped: lock already held" >> "$LOG_FILE"
  exit 0
fi

python3 enhanced_memory.py rebuild >> "$LOG_FILE" 2>&1
