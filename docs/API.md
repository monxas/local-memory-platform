# Python API

The public Python API is intentionally small while the internal refactor is in
progress.

Prefer importing from `memory_platform`:

```python
from memory_platform import memory_search, memory_unified_search

results = memory_search("cloudflare tunnel 502", max_results=5)
for result in results:
    print(result["path"], result["score"], result.get("why"))
```

## Functions

### `memory_search(query, max_results=5)`

Returns vector/BM25 search results from the local index.

### `memory_unified_search(query, max_results=5)`

Returns combined local sources where configured. In the public extraction this is
mostly useful as a compatibility function.

### `log_experience(description, details=None, commands=None, lessons=None, tags=None)`

Appends an experience entry to `memory/YYYY-MM-DD.md`.

### `remember_item(content, item_type='fact', confidence='HIGH', tags=None)`

Records a durable lifecycle item.

### `soft_forget(pattern, reason)`

Records a deprecation pattern. Does not delete historical content.

### `distill_daily_memory(date_str=None)`

Creates a distilled daily note under `memory/distilled/`.

### `should_auto_search(message_text)`

Compatibility helper for agent integrations that decide whether to search
memory before answering.

## Result shape

Typical search result:

```python
{
    "score": 0.63,
    "tfidf_score": 0.31,
    "bm25_score": 1.0,
    "legacy_score": 0.82,
    "score_parts": {
        "semantic": 0.5,
        "exact": 1.0,
        "recency": 0.2,
        "source_trust": 0.85,
        "deprecation_penalty": 1.0
    },
    "why": ["semantic:0.31", "exact:1.00", "trusted-source"],
    "path": "memory/example-services.md#0",
    "category": "service",
    "content": "..."
}
```
