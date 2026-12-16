"""Extractors: LLM-backed with bounded retries, a deterministic heuristic baseline,
and a fallback wrapper that degrades to the heuristic when the provider fails."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from human_api.core.readiness import ReadinessRules
from human_api.core.types import IssueType
from human_api.extraction.providers import LLMProvider, ProviderError
from human_api.extraction.schema import UNKNOWN_TYPE, ExtractedField, json_schema
from human_api.extraction.validate import ValidationReport, allowed_fields, validate_output

# USD per million tokens (input, output). Used for cost-per-thread metrics.
PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICES_PER_MTOK.get(model, (0.0, 0.0))
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


@dataclass(frozen=True)
class ExtractionContext:
    message: str
    rules: ReadinessRules
    issue_type: IssueType | None = None
    author: str = ""
    known_facts: Mapping[str, str] = field(default_factory=dict)
    missing_fields: Sequence[str] = ()


@dataclass
class ExtractionOutcome:
    extractor: str
    issue_type: IssueType | None
    fields: list[ExtractedField]
    rejected: list[tuple[ExtractedField, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    attempts: int = 1
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    model: str = ""
    fallback_reason: str | None = None

    @property
    def cost_usd(self) -> float:
        return estimate_cost(self.model, self.input_tokens, self.output_tokens)

    def as_dict(self) -> dict[str, str]:
        return {f.name: f.value for f in self.fields}


class Extractor(Protocol):
    name: str

    def extract(self, ctx: ExtractionContext) -> ExtractionOutcome: ...


# ----- LLM extractor ---------------------------------------------------------

SYSTEM_PROMPT = """You read one chat message from an engineering team channel and extract \
facts about a software issue report.

Rules:
- Extract only what this message states. Do not guess, infer or fill gaps.
- For every field, `evidence` must be copied verbatim from the message: the exact words \
that state the value. Fields whose evidence is not found in the message are discarded.
- `value` is the fact in short, plain form, for example "production" or "payments-api".
- Use only field names that fit the issue type. Omit fields the message does not mention.
- `issue_type`: production_incident (something is broken now for users), bug_report \
(reproducible defect), feature_request (new capability), or unknown if the message \
does not make it clear. If the thread already has a type, repeat it."""


def build_prompt(ctx: ExtractionContext, feedback: str | None = None) -> str:
    type_name = ctx.issue_type.value if ctx.issue_type else "not decided yet"
    allowed = allowed_fields(ctx.rules, ctx.issue_type)
    field_lines = []
    for issue_type, type_rules in ctx.rules.issue_types.items():
        for name, rule in type_rules.fields.items():
            if name in allowed:
                extra = f" (one of: {', '.join(rule.allowed)})" if rule.allowed else ""
                field_lines.append(f"- {name} [{issue_type.value}]: {rule.description}{extra}")
    parts = [
        f"Thread issue type: {type_name}",
        "Fields:",
        *dict.fromkeys(field_lines),
        f"Facts already known: {json.dumps(dict(ctx.known_facts))}",
        f"Still missing: {', '.join(ctx.missing_fields) or 'nothing'}",
        f"Author: {ctx.author or 'unknown'}",
        "<message>",
        ctx.message,
        "</message>",
    ]
    if feedback:
        parts += [
            "",
            "Your previous answer was rejected for these reasons. Return corrected JSON:",
            feedback,
        ]
    return "\n".join(parts)


class LLMExtractor:
    def __init__(self, provider: LLMProvider, *, max_attempts: int = 3) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.provider = provider
        self.max_attempts = max_attempts
        self.name = f"llm:{provider.name}"

    def extract(self, ctx: ExtractionContext) -> ExtractionOutcome:
        schema = json_schema(ctx.rules)
        outcome = ExtractionOutcome(self.name, None, [], attempts=0, model=self.provider.model)
        best: ValidationReport | None = None
        feedback: str | None = None
        for _ in range(self.max_attempts):
            response = self.provider.complete_json(
                system=SYSTEM_PROMPT, prompt=build_prompt(ctx, feedback), schema=schema
            )
            outcome.attempts += 1
            outcome.input_tokens += response.input_tokens
            outcome.output_tokens += response.output_tokens
            outcome.latency_ms += response.latency_ms
            outcome.model = response.model
            report = validate_output(
                response.text,
                message=ctx.message,
                rules=ctx.rules,
                thread_issue_type=ctx.issue_type,
            )
            if best is None or len(report.accepted) >= len(best.accepted):
                best = report
            if report.ok:
                break
            feedback = report.feedback()
        assert best is not None
        outcome.issue_type = best.issue_type
        outcome.fields = best.accepted
        outcome.rejected = best.rejected
        outcome.errors = best.errors
        return outcome


# ----- Heuristic extractor ---------------------------------------------------

_I = re.IGNORECASE
_END = r"[^.;!?\n]"


def _patterns(*sources: str) -> list[re.Pattern[str]]:
    return [re.compile(s, _I) for s in sources]


_ENV = _patterns(
    r"\b(?:in|on)\s+(?:the\s+)?(prod(?:uction)?|prd|staging|stg|uat|qa|dev(?:elopment)?|local)\b",
    r"\b(prod(?:uction)?|staging|stg|uat|qa|dev)\s+(?:env(?:ironment)?|server|cluster)\b",
    r"\b(production|prod|staging|uat)\b",
)
_CLAUSE = r"[^,.;!?\n]"
_SINCE = _patterns(
    rf"\b(since\s+{_CLAUSE}{{2,40}})",
    rf"\b(started\s+(?:at\s+|around\s+)?{_CLAUSE}{{2,40}})",
    r"\b((?:\d+|an?|a few|few)\s+(?:minutes?|mins?|hours?|hrs?|days?)\s+ago)\b",
    r"\b(this\s+(?:morning|afternoon|evening)|yesterday|last\s+night)\b",
)
_SERVICE = _patterns(
    r"\b([a-z0-9]+(?:[-_][a-z0-9]+)*[-_](?:api|service|svc|app|web|worker|gateway|db))\b",
    r"\b((?:payments?|checkout|login|sign[- ]?up|auth(?:entication)?|search|billing|cart|"
    r"orders?|notifications?|invoices?|dashboard|profile|onboarding)"
    r"(?:\s+(?:service|api|page|flow|system))?)\b(?!\s+team)",
)
_IMPACT = _patterns(
    rf"((?:all|most|some|many|several|every|no|\d+%?\s*of)\s+(?:the\s+|our\s+)?"
    rf"(?:users?|customers?|merchants?|clients?|people){_END}*)",
    rf"((?:users?|customers?|people|merchants?)\s+(?:can(?:no|')t|cannot|are unable to|"
    rf"aren't able to|are getting|get|see)\s+{_END}+)",
    rf"((?:all|most|some|many|every|no)\s+(?:[\w-]+\s+){{0,2}}(?:fail(?:s|ing)?|are failing|"
    rf"time\s+out|timing\s+out|are broken|errors?|erroring){_END}*)",
)
_OWNER = _patterns(
    r"(?:assign(?:ed)?\s+(?:it\s+|this\s+)?to|owner\s+is|owned\s+by)\s+@?([A-Za-z][\w.-]*(?:\s+team)?)",
    r"\b([A-Za-z]+\s+team)\b",
    r"@([A-Za-z][\w.-]+)",
)
_ERROR = _patterns(
    r"[\"“]([^\"”]{4,120})[\"”]",
    rf"\b(?:error|exception)\s*[:=-]\s*({_END}+)",
    r"\b([45]\d\d\s+(?:errors?|status|responses?))\b",
)
_STEPS = _patterns(
    r"(?:steps?(?:\s+to\s+reproduce)?|to\s+reproduce|repro)\s*[:,-]\s*([^\n]+)",
    rf"\b(when\s+(?:i|you|we|users?|they)\s+{_END}{{8,}})",
)
_EXPECTED = _patterns(
    rf"\bexpected(?:\s+(?:result|behaviou?r))?\s*(?:is|was|:|to)?\s*({_END}+)",
    rf"\bshould\s+({_END}+)",
)
_ACTUAL = _patterns(
    rf"\bactual(?:ly)?(?:\s+(?:result|behaviou?r))?\s*(?:is|was|:)\s*({_END}+)",
    rf"\b(?:instead,?|but\s+it)\s+({_END}+)",
)
_FREQUENCY = _patterns(
    r"\b(always|every\s+time|sometimes|intermittent(?:ly)?|occasionally|randomly)\b"
)
_PROBLEM = _patterns(
    r"(?:problem\s+is|the\s+issue\s+is|currently|right\s+now|today)\s*[:,]?\s*([^.!?\n]{10,})",
)
_WHO = _patterns(
    r"\b(?:for|helps?|benefits?)\s+((?:our\s+|the\s+|all\s+)?[\w-]+\s+"
    r"(?:users?|customers?|teams?|admins?|managers?|merchants?))",
)
_OUTCOME = _patterns(
    r"(?:so\s+that|so\s+they\s+can|in\s+order\s+to|would\s+like\s+to|wants?\s+to|"
    r"could\s+we|can\s+we)\s+([^.!?\n]{6,})",
)

_FEATURE_WORDS = re.compile(
    r"\b(feature|would be (?:nice|great|helpful)|could we|can we add|it'?d be|wish|"
    r"add (?:a|an|support)|request(?:ing)? (?:a|an))\b",
    _I,
)
_INCIDENT_WORDS = re.compile(
    r"\b(down|outage|failing|fails|is broken|not working|incident|5\d\d)\b", _I
)
_BUG_WORDS = re.compile(r"\b(bug|steps|reproduce|expected|instead|crash(?:es)?|error)\b", _I)

_FIELD_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    "environment": _ENV,
    "since_when": _SINCE,
    "service": _SERVICE,
    "service_or_feature": _SERVICE,
    "user_impact": _IMPACT,
    "owner": _OWNER,
    "error_message": _ERROR,
    "steps_to_reproduce": _STEPS,
    "expected": _EXPECTED,
    "actual": _ACTUAL,
    "frequency": _FREQUENCY,
    "problem_statement": _PROBLEM,
    "who_it_helps": _WHO,
    "desired_outcome": _OUTCOME,
}


def classify(message: str) -> IssueType | None:
    if _FEATURE_WORDS.search(message):
        return IssueType.FEATURE_REQUEST
    if _INCIDENT_WORDS.search(message):
        return IssueType.PRODUCTION_INCIDENT
    if _BUG_WORDS.search(message):
        return IssueType.BUG_REPORT
    return None


class HeuristicExtractor:
    """Deterministic regex baseline. No network, no cost; also the offline fallback."""

    name = "heuristic"

    def extract(self, ctx: ExtractionContext) -> ExtractionOutcome:
        started = time.perf_counter()
        guessed = classify(ctx.message)
        effective = ctx.issue_type or guessed
        wanted = allowed_fields(ctx.rules, effective)
        fields = []
        for name in wanted:
            for pattern in _FIELD_PATTERNS.get(name, []):
                match = pattern.search(ctx.message)
                if match:
                    value = match.group(1).strip(" .,;:-")
                    if value:
                        fields.append({"name": name, "value": value, "evidence": match.group(0)})
                    break
        payload = {"issue_type": guessed.value if guessed else UNKNOWN_TYPE, "fields": fields}
        report = validate_output(
            payload, message=ctx.message, rules=ctx.rules, thread_issue_type=ctx.issue_type
        )
        return ExtractionOutcome(
            extractor=self.name,
            issue_type=report.issue_type,
            fields=report.accepted,
            rejected=report.rejected,
            errors=report.errors,
            latency_ms=(time.perf_counter() - started) * 1000,
            model="heuristic",
        )


class FallbackExtractor:
    """Use the primary extractor; on provider failure, degrade to the fallback."""

    def __init__(self, primary: Extractor, fallback: Extractor) -> None:
        self.primary = primary
        self.fallback = fallback
        self.name = primary.name

    def extract(self, ctx: ExtractionContext) -> ExtractionOutcome:
        try:
            return self.primary.extract(ctx)
        except ProviderError as exc:
            outcome = self.fallback.extract(ctx)
            outcome.fallback_reason = str(exc)
            return outcome
