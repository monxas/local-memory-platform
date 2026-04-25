# Usage Guide

## Installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Configure workspace

By default, commands run against the current repo folder.

For a separate memory folder:

```bash
export VERA_MEMORY_WORKSPACE=/path/to/my-memory
```

That folder should contain:

```text
MEMORY.md
memory/
  golden-queries.json
  *.md
```

## Add notes

Create Markdown files under `memory/`:

```bash
mkdir -p memory
cat > memory/example.md <<'MD'
# Example Runbook

If service X fails with timeout, check DNS, upstream health and logs.
MD
```

## Rebuild

```bash
./memory-cli.sh rebuild
```

Force full rebuild:

```bash
python3 enhanced_memory.py rebuild --full
```

## Search

```bash
./memory-cli.sh search "service X timeout DNS"
```

The output is intentionally raw and inspectable.

## Log an experience

```bash
./memory-cli.sh log \
  "Fixed service X timeout" \
  "Root cause was stale DNS cache" \
  "systemctl restart dnsmasq" \
  "Check DNS before rebuilding containers" \
  "dns,service-x,troubleshooting"
```

This appends to `memory/YYYY-MM-DD.md`.

## Remember a durable item

```bash
./memory-cli.sh remember "Service X lives on docker-host-1 and uses port 8080"
```

## Soft-forget stale information

```bash
./memory-cli.sh forget "Service X uses port 8080" "Moved to port 9090"
```

This records a deprecation; it does not delete files.

## Distill a daily note

```bash
./memory-cli.sh distill
./memory-cli.sh distill 2026-04-25
```

Distilled files are written to `memory/distilled/`.

## Telemetry

```bash
./memory-cli.sh telemetry
```

Use this to find zero-result queries and weak retrieval patterns.

## Golden tests

Edit `memory/golden-queries.json`:

```json
[
  {
    "query": "service X timeout DNS",
    "expected_path_contains_any": ["example"],
    "expected_content_contains_any": ["DNS", "timeout"],
    "min_score": 0.2
  }
]
```

Run:

```bash
./memory-cli.sh golden-test
```

## Health gate

```bash
./scripts/memory-health-gate.sh
```

For scheduled maintenance:

```bash
./scripts/memory-health-gate.sh --distill --backup
```

## Suggested cron

After your golden suite is stable:

```cron
# Rebuild index every 4 hours
0 */4 * * * cd /path/to/local-memory-platform && ./scripts/memory-rebuild.sh >/dev/null 2>&1

# Daily health gate
15 6 * * * cd /path/to/local-memory-platform && ./scripts/memory-health-gate.sh --quiet >> logs/memory-health-gate.log 2>&1
```

Do not schedule `--backup` too aggressively unless you have retention cleanup.
