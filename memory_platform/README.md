# memory_platform

Compatibility package for the ADR-005 local memory platform refactor.

## Current phase

This package is intentionally thin. It re-exports stable APIs from
`enhanced_memory.py` so new code can depend on `memory_platform` while old entry
points remain untouched.

## Rule

No behavioral changes in wrapper commits. Move implementation module-by-module
only after golden tests pass.
