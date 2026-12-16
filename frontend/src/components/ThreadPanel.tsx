import { api, humanize, type ThreadDetail } from "../api";
import { useApp } from "../context";
import { ConflictsSection } from "./ConflictsSection";
import { DraftCard } from "./DraftCard";
import { FactsSection } from "./FactsSection";
import { PeopleSection } from "./PeopleSection";
import { ReadinessSection } from "./ReadinessSection";
import { StatusBadge } from "./StatusBadge";

function nextActionHint(d: ThreadDetail, nameOf: (id: string | null) => string): string {
  const a = d.next_action;
  const fields = a.fields.map(humanize).join(", ");
  switch (a.kind) {
    case "ask_clarification":
      return `The bot will ask for: ${fields}.`;
    case "wait_for_answer":
      return `Waiting for an answer about ${fields || "the open questions"} (round ${d.clarification_rounds} of ${d.max_clarification_rounds}).`;
    case "enter_needs_info":
      return "Clarification limit reached; the thread moves to needs info.";
    case "wait_for_info":
      return `Needs info: ${fields || "required fields"} still missing. Late answers are welcome, or an authority can draft anyway.`;
    case "resolve_conflicts":
      return `Conflicting values on ${fields}. The reporter, assignee or an admin must pick one${
        a.notify.length ? ` (${a.notify.map(nameOf).join(", ")})` : ""
      }.`;
    case "request_confirmation":
      return `Waiting for ${nameOf(d.reporter_id)} to confirm the summary.`;
    case "draft_ticket":
      return "Ready: the bot will draft a ticket.";
    case "await_approval":
      return `Draft waiting for approval by ${nameOf(d.reporter_id)} or an admin.`;
    case "publish":
      return "Approved: publishing to Jira.";
    case "none":
      if (d.status === "duplicate")
        return `Duplicate of ${d.canonical_thread_id ?? "another thread"}. Follow the canonical thread; no new ticket is created.`;
      return d.status === "published" ? "Published. Nothing left to do." : "Nothing to do right now.";
  }
}

export function ThreadPanel({ detail }: { detail: ThreadDetail | null }) {
  const { nameOf, act, openThread } = useApp();
  if (!detail) {
    return (
      <aside className="panel panel-empty">
        <p className="muted">Select a thread to see readiness, facts, conflicts and the draft ticket.</p>
      </aside>
    );
  }
  const p = detail.permissions;
  const openConflicts = detail.conflicts.filter((c) => c.status === "open");
  const youAre = [p.is_reporter && "reporter", p.is_assignee && "assignee", p.is_admin && "admin"].filter(Boolean);

  return (
    <aside className="panel">
      <section className="card">
        <div className="card-head">
          <h3>Status</h3>
          <StatusBadge status={detail.status} />
        </div>
        <p className="next-action">{nextActionHint(detail, nameOf)}</p>
        <p className="muted small">
          Clarification round {detail.clarification_rounds} of {detail.max_clarification_rounds}
          {youAre.length > 0 ? ` · You are ${youAre.join(", ")}` : " · You are a bystander here"}
        </p>
        {detail.canonical_thread_id && (
          <p className="small">
            Duplicate of{" "}
            <button className="link" onClick={() => openThread(detail.canonical_thread_id!)}>
              {detail.canonical_thread_id}
            </button>
          </p>
        )}
      </section>

      {openConflicts.length > 0 && <ConflictsSection detail={detail} />}

      {p.can_resolve && detail.status === "needs_info" && (
        <section className="card">
          <h3>Actions</h3>
          <p className="muted small">
            Clarification stopped after {detail.max_clarification_rounds} rounds. Reopen to ask again (resets the round
            counter), or draft a ticket flagged incomplete.
          </p>
          <div className="row-actions">
            <button className="btn" onClick={() => act(() => api.reopen(detail.id))}>
              Reopen clarification
            </button>
            <button className="btn btn-warn" onClick={() => act(() => api.draftAnyway(detail.id))}>
              Draft anyway
            </button>
          </div>
        </section>
      )}

      {detail.drafts
        .filter((d) => d.status !== "rejected")
        .reverse()
        .map((d) => (
          <DraftCard key={d.id} draft={d} detail={detail} />
        ))}

      <ReadinessSection readiness={detail.readiness} />
      <FactsSection detail={detail} />
      {openConflicts.length === 0 && detail.conflicts.length > 0 && <ConflictsSection detail={detail} />}
      <PeopleSection detail={detail} />
      {detail.drafts
        .filter((d) => d.status === "rejected")
        .reverse()
        .map((d) => (
          <DraftCard key={d.id} draft={d} detail={detail} />
        ))}
    </aside>
  );
}
