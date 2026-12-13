#!/usr/bin/env python3
"""Shared CaDiCaL budget helpers: a deterministic conflict cap plus a wall guard.

A positive conflict cap (``--conflicts N`` or ``AFFINITY_ENGINE_CONFLICTS``)
makes every solver query reproducible; the wall-clock ``seconds`` stays only as
a hang guard and is enlarged whenever a conflict cap replaces the time budget.
"""
import os

CONFLICT_HANG_SECONDS = int(os.environ.get('AFFINITY_ENGINE_HANG_SECONDS', '600') or '600')


def resolve_conflicts(value, default=0):
    """A nonnegative conflict cap from ``value``; ``0``/None falls back to the env."""
    raw = value if value else os.environ.get('AFFINITY_ENGINE_CONFLICTS', '0')
    raw = raw or '0'
    try:
        n = int(raw)
    except (TypeError, ValueError):
        raise ValueError('AFFINITY_ENGINE_CONFLICTS must be an integer')
    if n < 0:
        raise ValueError('conflict budget must be nonnegative')
    return n


def budget_args(conflicts):
    """``['-c', N]`` when a positive conflict cap is requested, else ``[]``."""
    n = resolve_conflicts(conflicts)
    return ['-c', str(n)] if n > 0 else []


def hang_seconds(conflicts, seconds):
    """Wall-clock guard, enlarged when a conflict cap replaces the time budget."""
    return max(seconds, CONFLICT_HANG_SECONDS) if resolve_conflicts(conflicts) > 0 else seconds
