"""Experiment registry. Each module exposes CATEGORY and build(seed) -> list[Scenario]."""

from __future__ import annotations

from . import authority, contamination, correction, echo, temporal

# Ordered by how directly the expected outcome follows from the documents.
REGISTRY = {m.CATEGORY: m for m in (echo, temporal, authority, correction, contamination)}


def build_all(seeds: list[int], categories: list[str] | None = None):
    out = []
    for cat, mod in REGISTRY.items():
        if categories and cat not in categories:
            continue
        for s in seeds:
            out.extend(mod.build(s))
    return out
