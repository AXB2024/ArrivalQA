"""Ordering of software version strings."""

import re


def version_sort_key(version: str) -> list[tuple[int, int | str]]:
    """Sort 2026.9.1 before 2026.10.0: numeric parts as numbers."""
    return [(0, int(part)) if part.isdigit() else (1, part) for part in re.split(r"[.+-]", version)]
