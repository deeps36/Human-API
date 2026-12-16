"""Clarifying questions from missing fields. Deterministic templates, one grouped message."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from human_api.core.readiness import ReadinessRules
from human_api.core.types import IssueType

_TEMPLATES: dict[str, str] = {
    "service": "Which service or system is affected?",
    "service_or_feature": "Which service or feature is broken?",
    "environment": "Which environment is it happening in ({allowed})?",
    "since_when": "When did it start?",
    "user_impact": "Who is affected, and how badly?",
    "owner": "Who should own this: a person or a team?",
    "steps_to_reproduce": "What are the steps to reproduce it?",
    "expected": "What did you expect to happen?",
    "actual": "What happened instead?",
    "problem_statement": "What problem would this solve?",
    "who_it_helps": "Who would this help?",
    "desired_outcome": "What would success look like?",
    "error_message": "Is there an exact error message?",
    "frequency": "Does it happen every time, or only sometimes?",
    "examples": "Any examples or references?",
    "priority_reason": "Why does it matter now?",
}


def question_for(name: str, rules: ReadinessRules, issue_type: IssueType) -> str:
    rule = rules.issue_types[issue_type].fields.get(name)
    allowed = ", ".join(rule.allowed) if rule and rule.allowed else ""
    template = _TEMPLATES.get(name)
    if template:
        return template.format(allowed=allowed)
    return f"{rule.description if rule else name.replace('_', ' ')}?"


def build_clarification(
    fields: Sequence[str],
    rules: ReadinessRules,
    issue_type: IssueType,
    *,
    round_number: int,
    max_rounds: int,
    invalid: Mapping[str, str] | None = None,
) -> str:
    invalid = invalid or {}
    lines = [f"To act on this I need a few details (round {round_number} of {max_rounds}):"]
    for i, name in enumerate(fields, start=1):
        question = question_for(name, rules, issue_type)
        if name in invalid:
            question += f" (the current answer is {invalid[name].removeprefix('invalid: ')})"
        lines.append(f"{i}. {question}")
    lines.append("Partial answers are fine.")
    return "\n".join(lines)


def build_confirmation_summary(facts: Mapping[str, str]) -> str:
    lines = ["Here is what I have. Reply 'confirm' to agree all of it, or correct anything:"]
    lines += [f"- {name.replace('_', ' ').capitalize()}: {value}" for name, value in facts.items()]
    return "\n".join(lines)
