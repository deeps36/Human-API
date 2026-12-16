"""Explainable readiness scoring. Rules live in readiness_rules.yaml."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

from human_api.core.facts import FieldVersion
from human_api.core.normalize import normalize
from human_api.core.types import IssueType


class FieldRule(BaseModel):
    weight: float = Field(gt=0)
    required: bool = True
    allowed: list[str] | None = None
    min_length: int | None = Field(default=None, ge=1)
    description: str = ""


class IssueTypeRules(BaseModel):
    fields: dict[str, FieldRule]

    @model_validator(mode="after")
    def _has_required_field(self) -> IssueTypeRules:
        if not any(rule.required for rule in self.fields.values()):
            raise ValueError("an issue type needs at least one required field")
        return self


class ReadinessRules(BaseModel):
    threshold: float = Field(gt=0, le=1)
    issue_types: dict[IssueType, IssueTypeRules]

    @model_validator(mode="after")
    def _covers_every_issue_type(self) -> ReadinessRules:
        missing = set(IssueType) - set(self.issue_types)
        if missing:
            raise ValueError(f"no readiness rules for: {sorted(missing)}")
        return self


def load_rules(path: str | Path | None = None) -> ReadinessRules:
    if path is None:
        text = (
            resources.files("human_api.core")
            .joinpath("readiness_rules.yaml")
            .read_text(encoding="utf-8")
        )
    else:
        text = Path(path).read_text(encoding="utf-8")
    return ReadinessRules.model_validate(yaml.safe_load(text))


class FieldState(StrEnum):
    PRESENT = "present"
    MISSING = "missing"
    INVALID = "invalid"


@dataclass(frozen=True)
class FieldScore:
    name: str
    weight: float
    earned: float
    required: bool
    state: FieldState
    agreed: bool
    reason: str


@dataclass(frozen=True)
class ReadinessReport:
    issue_type: IssueType
    score: float
    threshold: float
    fields: tuple[FieldScore, ...]

    def _names(self, state: FieldState, *, required: bool | None = None) -> list[str]:
        return [
            f.name
            for f in self.fields
            if f.state is state and (required is None or f.required is required)
        ]

    @property
    def missing_required(self) -> list[str]:
        return self._names(FieldState.MISSING, required=True)

    @property
    def missing_optional(self) -> list[str]:
        return self._names(FieldState.MISSING, required=False)

    @property
    def invalid(self) -> dict[str, str]:
        return {f.name: f.reason for f in self.fields if f.state is FieldState.INVALID}

    @property
    def invalid_required(self) -> list[str]:
        return self._names(FieldState.INVALID, required=True)

    @property
    def blocking_fields(self) -> list[str]:
        """Required fields that are missing or invalid, in rule order."""
        return [f.name for f in self.fields if f.required and f.state is not FieldState.PRESENT]

    @property
    def unconfirmed_required(self) -> list[str]:
        return [
            f.name
            for f in self.fields
            if f.required and f.state is FieldState.PRESENT and not f.agreed
        ]

    @property
    def complete(self) -> bool:
        return not self.blocking_fields

    @property
    def meets_threshold(self) -> bool:
        return self.score >= self.threshold

    @property
    def ready_to_draft(self) -> bool:
        return self.complete and self.meets_threshold and not self.unconfirmed_required

    def explain(self) -> list[str]:
        lines = [f"score {self.score:.2f} (threshold {self.threshold:.2f})"]
        for f in self.fields:
            kind = "required" if f.required else "optional"
            lines.append(f"{f.name} [{kind}]: +{f.earned:g}/{f.weight:g} {f.reason}")
        return lines


def evaluate(
    rules: ReadinessRules, issue_type: IssueType, facts: Mapping[str, FieldVersion]
) -> ReadinessReport:
    type_rules = rules.issue_types[issue_type]
    scores: list[FieldScore] = []
    for name, rule in type_rules.fields.items():
        fact = facts.get(name)
        if fact is None:
            scores.append(
                FieldScore(
                    name, rule.weight, 0, rule.required, FieldState.MISSING, False, "missing"
                )
            )
            continue
        problem = _validate(name, rule, fact)
        if problem:
            scores.append(
                FieldScore(
                    name, rule.weight, 0, rule.required, FieldState.INVALID, fact.agreed, problem
                )
            )
            continue
        status = "agreed" if fact.agreed else "proposed, not yet agreed"
        scores.append(
            FieldScore(
                name,
                rule.weight,
                rule.weight,
                rule.required,
                FieldState.PRESENT,
                fact.agreed,
                f"present ({status})",
            )
        )
    total = sum(s.weight for s in scores)
    earned = sum(s.earned for s in scores)
    return ReadinessReport(
        issue_type=issue_type,
        score=round(earned / total, 4),
        threshold=rules.threshold,
        fields=tuple(scores),
    )


def _validate(name: str, rule: FieldRule, fact: FieldVersion) -> str | None:
    if rule.allowed is not None:
        allowed = {normalize(name, a) for a in rule.allowed}
        if fact.normalized not in allowed:
            return f"invalid: {fact.value!r} is not one of {', '.join(rule.allowed)}"
    if rule.min_length is not None and len(fact.value.strip()) < rule.min_length:
        return f"invalid: too short, needs at least {rule.min_length} characters"
    return None
