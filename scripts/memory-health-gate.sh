#!/usr/bin/env bash
# Safe health gate for Vera Memory 2.0.
# Runs read-only diagnostics by default; optional distill/backup are explicit flags.
set -euo pipefail

WORKSPACE="${VERA_MEMORY_WORKSPACE:-${WORKSPACE:-$(pwd)}}"
LOG_DIR="$WORKSPACE/logs"
mkdir -p "$LOG_DIR"
LOG_FILE="$LOG_DIR/memory-health-gate.log"

RUN_DISTILL=0
RUN_BACKUP=0
QUIET=0

for arg in "$@"; do
  case "$arg" in
    --distill) RUN_DISTILL=1 ;;
    --backup) RUN_BACKUP=1 ;;
    --quiet) QUIET=1 ;;
    -h|--help)
      cat <<'EOF'
Usage: scripts/memory-health-gate.sh [--distill] [--backup] [--quiet]

Runs:
  - memory-cli.sh health
  - memory-cli.sh doctor
  - memory-cli.sh golden-test

Optional:
  --distill  Run memory-cli.sh distill after gates pass
  --backup   Run memory-cli.sh backup after gates pass
EOF
      exit 0
      ;;
    *) echo "Unknown arg: $arg" >&2; exit 2 ;;
  esac
done

cd "$WORKSPACE"
{
  echo "=== memory-health-gate $(date -Is) ==="
  echo "--- health ---"
  bash memory-cli.sh health
  echo "--- doctor ---"
  bash memory-cli.sh doctor
  echo "--- golden-test ---"
  bash memory-cli.sh golden-test
  if [[ "$RUN_DISTILL" == "1" ]]; then
    echo "--- distill ---"
    bash memory-cli.sh distill
  fi
  if [[ "$RUN_BACKUP" == "1" ]]; then
    echo "--- backup ---"
    bash memory-cli.sh backup
  fi
  echo "=== ok $(date -Is) ==="
} 2>&1 | tee -a "$LOG_FILE"

if [[ "$QUIET" == "1" ]]; then
  exit 0
fi

echo "Log: $LOG_FILE"
