# Contributing

Contributions are welcome, with one strong rule: do not include private memory.

## Development setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Before opening a PR

Run:

```bash
python3 -m py_compile enhanced_memory.py memory_db.py memory_shards.py memory_platform/*.py scripts/memory-golden-test.py
./memory-cli.sh rebuild
./memory-cli.sh golden-test
./scripts/memory-health-gate.sh
```

Run a secret scan:

```bash
grep -RInE "TOKEN|SECRET|API_KEY|password|passwd|Bearer|192\.168\.|@gmail|telegram" . \
  --exclude-dir=.git --exclude-dir=vector_memory --exclude='*.pyc'
```

## Code principles

- Keep source memory as Markdown.
- Prefer explainable ranking over black boxes.
- Keep legacy CLI behavior stable unless there is a migration note.
- Add or update golden queries for retrieval behavior changes.
- Do not introduce hosted services as mandatory dependencies.
- Do not add a web UI without explicit privacy/auth design.

## Refactor policy

This repo still has a large legacy-compatible `enhanced_memory.py`. Refactor with
a strangler-fig approach:

1. Add tests/golden coverage first.
2. Move one subsystem into `memory_platform/`.
3. Keep old imports/CLI as wrappers.
4. Run health gate.
5. Document migration notes.
