"""Public compatibility API for Vera Memory Platform.

Do not move implementation here yet. This wrapper lets future code import from
`memory_platform` while existing scripts continue to use `enhanced_memory.py`.
"""
from __future__ import annotations

from enhanced_memory import (  # noqa: F401
    distill_daily_memory,
    log_experience,
    memory_search,
    memory_unified_search,
    remember_item,
    should_auto_search,
    soft_forget,
)
