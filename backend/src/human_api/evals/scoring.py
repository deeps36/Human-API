"""Fuzzy matching and metric helpers. Golden values keep the reporter's wording, so an
exact string match would under-count; normalised containment or token overlap counts."""

from __future__ import annotations

import re
from collections.abc import Iterable

from human_api.core.normalize import normalize

_STOP = {
    "the", "a", "an", "since", "in", "on", "at", "is", "are", "of", "to", "from", "for",
    "our", "its", "it", "this", "that", "be", "was", "were", "and", "or", "all",
}  # fmt: skip


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w.rstrip("s") for w in words if w not in _STOP} or set(words)


def values_match(field: str, expected: str, got: str | None) -> bool:
    if got is None:
        return False
    e, g = normalize(field, expected), normalize(field, got)
    if not e or not g:
        return False
    if e == g or e in g or g in e:
        return True
    te, tg = _tokens(e), _tokens(g)
    return bool(te and tg) and len(te & tg) / len(te | tg) >= 0.5


def text_contains(field: str, expected: str, text: str) -> bool:
    """Does a ticket text carry the expected value (normalised containment or overlap)?"""
    e = normalize(field, expected)
    t = " ".join(text.lower().split())
    if e in t:
        return True
    te = _tokens(e)
    return bool(te) and len(te & _tokens(t)) / len(te) >= 0.6


def ratio(num: float, den: float, empty: float = 1.0) -> float:
    return num / den if den else empty


def f1(p: float, r: float) -> float:
    return 2 * p * r / (p + r) if p + r else 0.0


def percentile(values: Iterable[float], q: float) -> float:
    data = sorted(values)
    if not data:
        return 0.0
    k = (len(data) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(data) - 1)
    return data[lo] + (data[hi] - data[lo]) * (k - lo)
