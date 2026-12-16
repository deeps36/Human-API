import pytest

from human_api.core.normalize import normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Prod", "production"),
        ("production.", "production"),
        (" PRD ", "production"),
        ("stg", "staging"),
        ("Dev", "development"),
        ("test", "qa"),
    ],
)
def test_environment_aliases(raw: str, expected: str) -> None:
    assert normalize("environment", raw) == expected


def test_generic_fields_collapse_case_whitespace_and_edge_punctuation() -> None:
    assert normalize("service", "  Payments   API! ") == "payments api"


def test_aliases_apply_only_to_their_field() -> None:
    assert normalize("service", "prod") == "prod"
