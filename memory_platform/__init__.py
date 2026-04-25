"""Compatibility package for Vera Memory Platform.

This is the first non-invasive refactor layer: public imports live here while
legacy entry points (`enhanced_memory.py`, `memory-cli.sh`) remain canonical.
"""
from .api import (
    memory_search,
    memory_unified_search,
    log_experience,
    remember_item,
    soft_forget,
    distill_daily_memory,
    should_auto_search,
)

__all__ = [
    'memory_search',
    'memory_unified_search',
    'log_experience',
    'remember_item',
    'soft_forget',
    'distill_daily_memory',
    'should_auto_search',
]
