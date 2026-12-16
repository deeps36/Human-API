r"""LangGraph orchestration.

Intake graph (one run per message, no LLM-chosen edges):

    START -> confirm_check --(confirmed)--> score_readiness
                           \--(message)--> extract -> conflict_check -> score_readiness
    score_readiness --(next_action)--> clarify | needs_info | request_confirmation
                                       | draft_ticket | END
    each action node -> score_readiness   (loop until the thread waits on a human)

Approval graph (one run per draft, checkpointed, survives restarts):

    START -> await_approval (interrupt) -> approve_and_publish | reject -> END
    a refused decision (wrong person, open conflict) returns to await_approval.

Every edge is a deterministic function of state. Nodes reuse the core and IntakeService
steps, so the graph and the plain loop behave identically (tested).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from human_api.core.errors import DomainError, InvalidTransition, PermissionDenied
from human_api.core.facts import ProposalOutcome
from human_api.core.thread import Thread
from human_api.core.types import User
from human_api.core.workflow import ActionKind, next_action
from human_api.extraction.extractor import ExtractionOutcome
from human_api.services.intake import (
    DEFAULT_ISSUE_TYPE,
    BotMessage,
    IntakeResult,
    IntakeService,
    is_confirmation,
)

MAX_SYSTEM_STEPS = 4
_ROUTES = {
    ActionKind.ASK_CLARIFICATION: "clarify",
    ActionKind.ENTER_NEEDS_INFO: "needs_info",
    ActionKind.REQUEST_CONFIRMATION: "request_confirmation",
    ActionKind.DRAFT_TICKET: "draft_ticket",
}


# ----- intake graph -------------------------------------------------------------


class TurnState(TypedDict, total=False):
    author_id: str
    message_id: str
    text: str
    confirmed: bool
    route: str
    steps: int
    trace: list[str]


@dataclass
class TurnContext:
    """Live objects for one run. Passed through config, never checkpointed."""

    thread: Thread
    outcome: ExtractionOutcome | None = None
    proposals: list[ProposalOutcome] = field(default_factory=list)
    bot: list[BotMessage] = field(default_factory=list)


def _ctx(config: RunnableConfig) -> TurnContext:
    return config["configurable"]["turn"]


class GraphIntake:
    """Drop-in replacement for IntakeService that runs each turn as a LangGraph graph."""

    def __init__(self, intake: IntakeService) -> None:
        self.intake = intake
        self.rules = intake.rules
        self.extractor = intake.extractor
        self.graph = self._build()
        self.last_trace: list[str] = []

    # nodes ---------------------------------------------------------------------

    def _confirm_check(self, state: TurnState, config: RunnableConfig) -> TurnState:
        ctx = _ctx(config)
        thread, author = ctx.thread, state.get("author_id", "")
        text = state.get("text", "")
        if (
            text
            and thread.pending_summary
            and is_confirmation(text)
            and thread.actor(author).is_authority
        ):
            outcome = thread.confirm_summary(author, thread.pending_summary)
            if outcome.skipped:
                skipped = ", ".join(f"{k} ({v})" for k, v in outcome.skipped.items())
                ctx.bot.append(
                    BotMessage("info", f"Not confirmed: {skipped}.", {"skipped": skipped})
                )
            return {"confirmed": True, "trace": [*state.get("trace", []), "confirm_check"]}
        return {"confirmed": False, "trace": [*state.get("trace", []), "confirm_check"]}

    def _extract(self, state: TurnState, config: RunnableConfig) -> TurnState:
        ctx = _ctx(config)
        if ctx.outcome is None:  # start_thread has already extracted
            ctx.outcome = self.extractor.extract(
                self.intake._context(ctx.thread, state["author_id"], state["text"])
            )
        return {"trace": [*state.get("trace", []), "extract"]}

    def _conflict_check(self, state: TurnState, config: RunnableConfig) -> TurnState:
        ctx = _ctx(config)
        thread, author = ctx.thread, state["author_id"]
        assert ctx.outcome is not None
        ctx.proposals = [
            thread.propose_fact(f.name, f.value, by=author, source_message_id=state["message_id"])
            for f in ctx.outcome.fields
        ]
        if not ctx.proposals:
            thread.note_reply(author, state["message_id"])
        for p in ctx.proposals:
            if p.conflict is not None:
                ctx.bot.append(self.intake._conflict_message(p.conflict))
        return {"trace": [*state.get("trace", []), "conflict_check"]}

    def _score_readiness(self, state: TurnState, config: RunnableConfig) -> TurnState:
        action = next_action(_ctx(config).thread)
        route = _ROUTES.get(action.kind, END)
        if state.get("steps", 0) >= MAX_SYSTEM_STEPS:
            route = END
        return {"route": route, "trace": [*state.get("trace", []), "score_readiness"]}

    def _action_node(self, name: str) -> Callable[[TurnState, RunnableConfig], TurnState]:
        def node(state: TurnState, config: RunnableConfig) -> TurnState:
            ctx = _ctx(config)
            message = self.intake._perform(ctx.thread, next_action(ctx.thread))
            steps = state.get("steps", 0) + 1
            if message is None:
                steps = MAX_SYSTEM_STEPS  # nothing to do: stop after re-scoring
            else:
                ctx.bot.append(message)
            return {"steps": steps, "trace": [*state.get("trace", []), name]}

        return node

    def _build(self):  # noqa: ANN202 - compiled graph type is internal to langgraph
        g = StateGraph(TurnState)
        g.add_node("confirm_check", self._confirm_check)
        g.add_node("extract", self._extract)
        g.add_node("conflict_check", self._conflict_check)
        g.add_node("score_readiness", self._score_readiness)
        for name in _ROUTES.values():
            g.add_node(name, self._action_node(name))
            g.add_edge(name, "score_readiness")
        g.add_edge(START, "confirm_check")
        g.add_conditional_edges(
            "confirm_check",
            lambda s: "score_readiness" if s.get("confirmed") else "extract",
            ["score_readiness", "extract"],
        )
        g.add_edge("extract", "conflict_check")
        g.add_edge("conflict_check", "score_readiness")
        g.add_conditional_edges("score_readiness", lambda s: s["route"], [*_ROUTES.values(), END])
        return g.compile()

    def _run(self, ctx: TurnContext, state: TurnState) -> IntakeResult:
        final = self.graph.invoke(state, {"configurable": {"turn": ctx}})
        self.last_trace = final.get("trace", [])
        return IntakeResult(ctx.outcome, ctx.proposals, ctx.bot, next_action(ctx.thread))

    # IntakeService interface ------------------------------------------------------

    def start_thread(
        self,
        thread_id: str,
        reporter: User,
        text: str,
        message_id: str,
        participants: Iterable[User] = (),
    ) -> tuple[Thread, IntakeResult]:
        from human_api.extraction.extractor import ExtractionContext

        outcome = self.extractor.extract(
            ExtractionContext(message=text, rules=self.rules, author=reporter.name)
        )
        issue_type = outcome.issue_type or DEFAULT_ISSUE_TYPE
        thread = Thread(thread_id, issue_type, reporter, self.rules, participants=participants)
        if outcome.issue_type is None:
            outcome = self.extractor.extract(self.intake._context(thread, reporter.id, text))
        ctx = TurnContext(thread, outcome=outcome)
        state: TurnState = {"author_id": reporter.id, "message_id": message_id, "text": ""}
        # An empty text skips the confirmation check; extraction is already done.
        return thread, self._run(ctx, state)

    def handle_message(
        self, thread: Thread, author_id: str, message_id: str, text: str
    ) -> IntakeResult:
        thread.actor(author_id)
        state: TurnState = {"author_id": author_id, "message_id": message_id, "text": text}
        return self._run(TurnContext(thread), state)

    def advance(self, thread: Thread, new_conflicts: Iterable[Any] = ()) -> list[BotMessage]:
        return self.intake.advance(thread, new_conflicts)

    def _context(self, thread: Thread, author_id: str, text: str):  # noqa: ANN202
        return self.intake._context(thread, author_id, text)


# ----- approval graph -------------------------------------------------------------


class ApprovalState(TypedDict, total=False):
    thread_id: str
    draft_id: str
    decision: dict[str, str]
    error: dict[str, str]
    outcome: str


ApplyFn = Callable[[str, str, dict[str, str]], None]
_ERRORS: dict[str, type[DomainError]] = {
    "PermissionDenied": PermissionDenied,
    "InvalidTransition": InvalidTransition,
}


class ApprovalWorkflow:
    """Human-in-the-loop approval as a durable, resumable graph run per draft."""

    def __init__(self, checkpoint_path: str, apply: ApplyFn) -> None:
        self._conn = sqlite3.connect(checkpoint_path, check_same_thread=False)
        self._apply = apply
        self.graph = self._build(SqliteSaver(self._conn))

    def close(self) -> None:
        self._conn.close()

    @staticmethod
    def _config(thread_id: str, draft_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": f"approval:{thread_id}:{draft_id}"}}

    def _await(self, state: ApprovalState) -> ApprovalState:
        decision = interrupt({"thread_id": state["thread_id"], "draft_id": state["draft_id"]})
        return {"decision": decision, "error": {}}

    def _decide(self, state: ApprovalState) -> str:
        return "approve_and_publish" if state["decision"]["action"] == "approve" else "reject"

    def _apply_node(self, state: ApprovalState) -> ApprovalState:
        try:
            self._apply(state["thread_id"], state["draft_id"], state["decision"])
        except DomainError as exc:
            return {"error": {"type": type(exc).__name__, "message": str(exc)}}
        except KeyError as exc:
            return {"error": {"type": "InvalidTransition", "message": f"unknown draft: {exc}"}}
        return {"outcome": state["decision"]["action"], "error": {}}

    def _build(self, saver: SqliteSaver):  # noqa: ANN202
        g = StateGraph(ApprovalState)
        g.add_node("await_approval", self._await)
        g.add_node("approve_and_publish", self._apply_node)
        g.add_node("reject", self._apply_node)
        g.add_edge(START, "await_approval")
        g.add_conditional_edges("await_approval", self._decide, ["approve_and_publish", "reject"])
        for node in ("approve_and_publish", "reject"):
            g.add_conditional_edges(
                node,
                lambda s: "await_approval" if s.get("error") else END,
                ["await_approval", END],
            )
        return g.compile(checkpointer=saver)

    def waiting(self, thread_id: str, draft_id: str) -> bool:
        snapshot = self.graph.get_state(self._config(thread_id, draft_id))
        return snapshot.next == ("await_approval",)

    def start(self, thread_id: str, draft_id: str) -> None:
        config = self._config(thread_id, draft_id)
        if self.graph.get_state(config).values:
            return  # already started (possibly before a restart)
        self.graph.invoke({"thread_id": thread_id, "draft_id": draft_id}, config)

    def decide(self, thread_id: str, draft_id: str, decision: dict[str, str]) -> str:
        self.start(thread_id, draft_id)
        if not self.waiting(thread_id, draft_id):
            raise InvalidTransition(f"draft {draft_id} is not waiting for approval")
        final = self.graph.invoke(Command(resume=decision), self._config(thread_id, draft_id))
        error = final.get("error") or {}
        if error:
            raise _ERRORS.get(error["type"], InvalidTransition)(error["message"])
        return final["outcome"]
