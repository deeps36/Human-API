import { useState } from "react";
import { api, humanize, type Conflict, type ThreadDetail } from "../api";
import { useApp } from "../context";
import { SourceLink } from "./SourceLink";

export function ConflictsSection({ detail }: { detail: ThreadDetail }) {
  const open = detail.conflicts.filter((c) => c.status === "open");
  const resolved = detail.conflicts.filter((c) => c.status === "resolved");
  return (
    <section className={open.length ? "card card-conflict" : "card"}>
      <h3>Conflicts</h3>
      {open.length > 0 && (
        <p className="small conflict-lead">
          Drafting is blocked until a human picks a value. Agreed facts are never overwritten silently.
        </p>
      )}
      {open.map((c) => (
        <OpenConflict key={c.id} conflict={c} detail={detail} />
      ))}
      {resolved.length > 0 && (
        <details className="collapsible" open={open.length === 0}>
          <summary>Resolved ({resolved.length})</summary>
          <ul className="history">
            {resolved.map((c) => (
              <ResolvedConflict key={c.id} conflict={c} />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function ResolvedConflict({ conflict: c }: { conflict: Conflict }) {
  const { nameOf } = useApp();
  return (
    <li id={`conflict-${c.id}`}>
      {humanize(c.field)}: "{c.existing_value}" vs "{c.proposed_value}" resolved as <strong>"{c.resolution}"</strong>{" "}
      by {nameOf(c.resolved_by)}
    </li>
  );
}

function OpenConflict({ conflict: c, detail }: { conflict: Conflict; detail: ThreadDetail }) {
  const { nameOf, act } = useApp();
  const [custom, setCustom] = useState("");
  const authorOf = (messageId: string | null) => detail.messages.find((m) => m.id === messageId)?.author_id ?? null;
  const existingBy = authorOf(c.existing_source);
  const resolve = (value: string) => act(() => api.resolveConflict(detail.id, c.id, value));

  return (
    <div id={`conflict-${c.id}`} className="conflict">
      <div className="conflict-field">{humanize(c.field)}</div>
      <div className="conflict-sides">
        <div className="conflict-side">
          <span className="muted small">Existing</span>
          <strong>"{c.existing_value}"</strong>
          <span className="muted small">
            {existingBy ? nameOf(existingBy) : "unknown"} · <SourceLink messageId={c.existing_source} />
          </span>
          {detail.permissions.can_resolve && (
            <button className="btn btn-small" onClick={() => resolve(c.existing_value)}>
              Keep this
            </button>
          )}
        </div>
        <div className="conflict-vs">vs</div>
        <div className="conflict-side">
          <span className="muted small">Proposed</span>
          <strong>"{c.proposed_value}"</strong>
          <span className="muted small">
            {nameOf(c.proposed_by)} · <SourceLink messageId={c.proposed_source} />
          </span>
          {detail.permissions.can_resolve && (
            <button className="btn btn-small" onClick={() => resolve(c.proposed_value)}>
              Use this
            </button>
          )}
        </div>
      </div>
      {detail.permissions.can_resolve ? (
        <form
          className="inline-form"
          onSubmit={async (e) => {
            e.preventDefault();
            if (custom.trim() && (await resolve(custom.trim()))) setCustom("");
          }}
        >
          <input
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
            placeholder="Or type the correct value"
            aria-label={`Correct value for ${c.field}`}
          />
          <button className="btn btn-small" type="submit" disabled={!custom.trim()}>
            Use corrected value
          </button>
        </form>
      ) : (
        <p className="muted small">Only the reporter, assignee or an admin can resolve this.</p>
      )}
    </div>
  );
}
