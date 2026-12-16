from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from human_api.core.readiness import ReadinessRules
from human_api.core.types import IssueType

UNKNOWN_TYPE = "unknown"


class ExtractedField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    value: str
    evidence: str


class ExtractionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    issue_type: str
    fields: list[ExtractedField]

    def parsed_issue_type(self) -> IssueType | None:
        try:
            return IssueType(self.issue_type)
        except ValueError:
            return None


def all_field_names(rules: ReadinessRules) -> list[str]:
    names: dict[str, None] = {}
    for type_rules in rules.issue_types.values():
        for name in type_rules.fields:
            names[name] = None
    return list(names)


def json_schema(rules: ReadinessRules) -> dict[str, Any]:
    """JSON schema for structured outputs. Strict: no extra keys anywhere."""
    return {
        "type": "object",
        "properties": {
            "issue_type": {
                "type": "string",
                "enum": [t.value for t in IssueType] + [UNKNOWN_TYPE],
            },
            "fields": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": all_field_names(rules)},
                        "value": {"type": "string"},
                        "evidence": {"type": "string"},
                    },
                    "required": ["name", "value", "evidence"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["issue_type", "fields"],
        "additionalProperties": False,
    }
