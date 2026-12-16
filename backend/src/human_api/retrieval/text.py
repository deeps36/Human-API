"""Tokenization shared by keyword search, hashing embeddings and field matching."""

from __future__ import annotations

import re

_TOKEN = re.compile(r"[a-z0-9]+")

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "could",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "hi",
        "hello",
        "i",
        "im",
        "in",
        "is",
        "it",
        "its",
        "it's",
        "me",
        "my",
        "no",
        "not",
        "of",
        "on",
        "or",
        "our",
        "please",
        "pls",
        "so",
        "some",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "this",
        "to",
        "too",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yes",
        "just",
        "still",
        "also",
        "again",
        "any",
        "all",
        "ok",
        "okay",
        "team",
        "guys",
        "hey",
    ]
)

# Words that describe almost every software service and carry no identity.
GENERIC = frozenset(["api", "service", "svc", "app", "web", "system", "page", "flow", "server"])


def stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def tokens(text: str) -> list[str]:
    return [stem(t) for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]


def identity_tokens(text: str) -> set[str]:
    """Tokens that identify a service or feature: no stopwords, no generic words."""
    return {t for t in tokens(text) if t not in GENERIC}
