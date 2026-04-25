#!/usr/bin/env python3
"""Golden query tests for Enhanced Memory.

These tests intentionally validate top-path/content usefulness rather than legacy
category equality, because Ranking v2 can improve answers while changing category.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get('VERA_MEMORY_WORKSPACE', os.getcwd()))
sys.path.insert(0, str(ROOT))

from enhanced_memory import _smart_memory  # noqa: E402


def any_contains(haystack: str, needles: list[str]) -> bool:
    text = haystack.lower()
    return any(n.lower() in text for n in needles)


def run_suite(path: Path, topk: int = 5) -> int:
    cases = json.loads(path.read_text())
    failures: list[str] = []

    print(f"🧪 Memory golden queries: {len(cases)} cases")
    for i, case in enumerate(cases, 1):
        query = case['query']
        results = _smart_memory.search(query, topk=topk, min_similarity=0.01)
        top = results[0] if results else None
        status = '✅'
        reasons: list[str] = []

        if not top:
            status = '❌'
            reasons.append('no results')
        else:
            path_text = top.get('path', '')
            content = top.get('content', '')
            score = float(top.get('score', 0))
            why = ','.join(top.get('why', []))

            if score < float(case.get('min_score', 0)):
                status = '❌'
                reasons.append(f"score {score:.3f} < {case.get('min_score')}")
            if not any_contains(path_text, case.get('expected_path_contains_any', [])):
                status = '❌'
                reasons.append(f"unexpected path {path_text}")
            if not any_contains(content, case.get('expected_content_contains_any', [])):
                status = '❌'
                reasons.append('content missing expected signal')
            for forbidden in case.get('forbidden_top_why_contains', []):
                if forbidden.lower() in why.lower():
                    status = '❌'
                    reasons.append(f"forbidden why marker: {forbidden}")

        if top:
            print(f"{status} {query:36s} → {top.get('path')} ({top.get('score', 0):.3f})")
            if top.get('why'):
                print(f"   why: {', '.join(top['why'])}")
        else:
            print(f"{status} {query:36s} → no result")

        if reasons:
            failures.append(f"case {i} '{query}': " + '; '.join(reasons))

    if failures:
        print("\n❌ Failures:")
        for failure in failures:
            print(f"   - {failure}")
        return 1

    print("\n✅ Golden query suite passed")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--suite', default=str(ROOT / 'memory' / 'golden-queries.json'))
    parser.add_argument('--topk', type=int, default=5)
    args = parser.parse_args()
    return run_suite(Path(args.suite), topk=args.topk)


if __name__ == '__main__':
    raise SystemExit(main())
