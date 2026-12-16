"""Code-side verification of extractor output: the 'code disposes' half."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pydantic import ValidationError

from human_api.core.normalize import normalize
from human_api.core.readiness import ReadinessRules
from human_api.core.types import IssueType
from human_api.extraction.schema import ExtractedField, ExtractionPayload, all_field_names


@dataclass
class ValidationReport:
    issue_type: IssueType | None = None
    accepted: list[ExtractedField] = field(default_factory=list)
    rejected: list[tuple[ExtractedField, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and not self.rejected

    def feedback(self) -> str:
        lines = list(self.errors)
        for item, reason in self.rejected:
            lines.append(f"field {item.name!r} rejected: {reason}")
        return "\n".join(lines)


def _squash(text: str) -> str:
    return " ".join(text.lower().split())


def allowed_fields(rules: ReadinessRules, issue_type: IssueType | None) -> set[str]:
    if issue_type is None:
        return set(all_field_names(rules))
    return set(rules.issue_types[issue_type].fields)


def validate_output(
    raw: str | dict,
    *,
    message: str,
    rules: ReadinessRules,
    thread_issue_type: IssueType | None,
) -> ValidationReport:
    report = ValidationReport()
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        payload = ExtractionPayload.model_validate(data)
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        report.errors.append(f"output does not match the schema: {exc}".splitlines()[0])
        return report

    report.issue_type = payload.parsed_issue_type()
    effective_type = thread_issue_type or report.issue_type
    allowed = allowed_fields(rules, effective_type)
    haystack = _squash(message)
    seen: set[str] = set()

    for item in payload.fields:
        reason = None
        if item.name not in allowed:
            reason = f"not a field for {effective_type.value if effective_type else 'any type'}"
        elif item.name in seen:
            reason = "duplicate field"
        elif not normalize(item.name, item.value):
            reason = "empty value"
        elif not item.evidence.strip():
            reason = "missing evidence quote"
        elif _squash(item.evidence) not in haystack:
            reason = "evidence is not a verbatim quote from the message"
        if reason:
            report.rejected.append((item, reason))
        else:
            seen.add(item.name)
            report.accepted.append(
                ExtractedField(name=item.name, value=item.value.strip(), evidence=item.evidence)
            )
    return report
