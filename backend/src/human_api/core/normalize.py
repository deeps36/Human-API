"""Value normalization, so "Prod" and "production." count as the same fact."""

_ENVIRONMENT_ALIASES = {
    "prod": "production",
    "prd": "production",
    "live": "production",
    "production": "production",
    "stg": "staging",
    "stage": "staging",
    "staging": "staging",
    "uat": "uat",
    "qa": "qa",
    "test": "qa",
    "dev": "development",
    "development": "development",
    "local": "local",
}

_FIELD_ALIASES: dict[str, dict[str, str]] = {
    "environment": _ENVIRONMENT_ALIASES,
}

_EDGE_PUNCTUATION = " .,;:!?\"'"


def normalize(field: str, value: str) -> str:
    """Lowercase, collapse whitespace, trim edge punctuation, apply field aliases."""
    text = " ".join(str(value).split()).lower().strip(_EDGE_PUNCTUATION)
    aliases = _FIELD_ALIASES.get(field)
    if aliases:
        text = aliases.get(text, text)
    return text
