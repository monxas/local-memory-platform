# Golden Queries

Golden queries are regression tests for retrieval quality.

They answer: “for this important user query, does the top result look useful?”

## File format

`memory/golden-queries.json`:

```json
[
  {
    "query": "cloudflare tunnel 502 error",
    "expected_path_contains_any": ["cloudflare", "example-services"],
    "expected_content_contains_any": ["502", "cloudflared", "tunnel"],
    "min_score": 0.2
  }
]
```

## Fields

| Field | Required | Meaning |
|---|---:|---|
| `query` | yes | Search text to run |
| `expected_path_contains_any` | yes | Top result path must contain one substring |
| `expected_content_contains_any` | yes | Top result content must contain one substring |
| `min_score` | no | Minimum acceptable top score |
| `forbidden_top_why_contains` | no | Fails if `why` contains unwanted markers |

## Run

```bash
./memory-cli.sh golden-test
```

or directly:

```bash
python3 scripts/memory-golden-test.py --suite memory/golden-queries.json
```

## Good tests

Good tests are stable and user-centered:

```json
{
  "query": "docker compose media stack sonarr radarr",
  "expected_path_contains_any": ["media", "services"],
  "expected_content_contains_any": ["Sonarr", "Radarr", "docker-compose"],
  "min_score": 0.2
}
```

## Bad tests

Avoid tests coupled to implementation details:

- exact float scores;
- exact chunk numbers;
- exact category names;
- assuming only one correct document can answer.

## Suggested suite size

For a personal memory workspace:

- 5 queries: smoke test
- 20–30 queries: useful regression net
- 50+ queries: serious production memory

Cover areas that matter: infra, services, credentials locations, runbooks,
policies, decisions, and personal preferences.
