import { useState } from "react";
import { api, humanize, type Draft, type ThreadDetail } from "../api";
import { useApp } from "../context";
import { SourceLink } from "./SourceLink";

const PRIORITIES = ["P1", "P2", "P3", "P4"];

/** Description lines carry "[source: m-...]" markers; render them as links to the message. */
function Description({ text }: { text: string }) {
  return (
    <div className="draft-description">
      {text.split("\n").map((line, i) => {
        const parts = line.split(/\[source: ([^\]]+)\]/);
        return (
          <div key={i} className={line.trim() ? "" : "spacer"}>
            {parts.map((part, j) => (j % 2 === 1 ? <SourceLink key={j} messageId={part} label="[source]" /> : part))}
          </div>
        );
      })}
    </div>
  );
}

export function DraftCard({ draft: d, detail }: { draft: Draft; detail: ThreadDetail }) {
  const { act, nameOf } = useApp();
  const [mode, setMode] = useState<"view" | "edit" | "reject">("view");
  const [summary, setSummary] = useState(d.summary);
  const [description, setDescription] = useState(d.description);
  const [priority, setPriority] = useState(d.priority);
  const [labels, setLabels] = useState(d.labels.join(", "));
  const [reason, setReason] = useState("");
  const actionable = d.status === "draft" && detail.permissions.can_approve;
  const hasConflicts = detail.conflicts.some((c) => c.status === "open");

  const startEdit = () => {
    setSummary(d.summary);
    setDescription(d.description);
    setPriority(d.priority);
    setLabels(d.labels.join(", "));
    setMode("edit");
  };

  const save = async () => {
    const ok = await act(() =>
      api.editDraft(detail.id, d.id, {
        summary,
        description,
        priority,
        labels: labels
          .split(",")
          .map((l) => l.trim())
          .filter(Boolean),
      }),
    );
    if (ok) setMode("view");
  };

  const reject = async () => {
    if (await act(() => api.rejectDraft(detail.id, d.id, reason.trim()))) {
      setReason("");
      setMode("view");
    }
  };

  return (
    <section id={`draft-${d.id}`} className={`card draft draft-${d.status}`}>
      <div className="card-head">
        <h3>Draft ticket</h3>
        <span className={`badge draft-status-${d.status}`}>{humanize(d.status)}</span>
      </div>
      {d.jira_key && (
        <p className="jira-key">
          Published as <strong>{d.jira_key}</strong>
        </p>
      )}
      {d.incomplete && (
        <div className="banner banner-warn">
          <strong>Incomplete draft.</strong> Missing: {d.missing_fields.map(humanize).join(", ") || "unknown"}
        </div>
      )}
      {d.status === "rejected" && d.rejection_reason && (
        <p className="muted small">Rejected: {d.rejection_reason}</p>
      )}

      {mode === "edit" ? (
        <div className="draft-edit">
          <label className="form-row">
            <span className="muted small">Summary</span>
            <input value={summary} onChange={(e) => setSummary(e.target.value)} />
          </label>
          <label className="form-row">
            <span className="muted small">Priority</span>
            <select value={priority} onChange={(e) => setPriority(e.target.value)}>
              {(PRIORITIES.includes(priority) ? PRIORITIES : [priority, ...PRIORITIES]).map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="form-row">
            <span className="muted small">Labels (comma separated)</span>
            <input value={labels} onChange={(e) => setLabels(e.target.value)} />
          </label>
          <label className="form-row">
            <span className="muted small">Description</span>
            <textarea rows={8} value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          <div className="row-actions">
            <button className="btn btn-primary" onClick={save}>
              Save
            </button>
            <button className="btn btn-ghost" onClick={() => setMode("view")}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="draft-summary">{d.summary}</div>
          <dl className="draft-meta">
            <dt>Priority</dt>
            <dd>
              <span className={`badge priority-${d.priority}`}>{d.priority}</span>{" "}
              <span className="muted small">{d.priority_reason}</span>
            </dd>
            <dt>Reporter</dt>
            <dd>{nameOf(d.reporter_id)}</dd>
            <dt>Assignee</dt>
            <dd>{nameOf(d.assignee_id)}</dd>
            <dt>Labels</dt>
            <dd className="chips">
              {d.labels.length === 0 && <span className="muted small">none</span>}
              {d.labels.map((l) => (
                <span key={l} className="chip">
                  {l}
                </span>
              ))}
            </dd>
          </dl>
          <Description text={d.description} />
          {Object.keys(d.citations).length > 0 && (
            <details className="collapsible">
              <summary>Citations</summary>
              <ul className="history">
                {Object.entries(d.citations).map(([field, msg]) => (
                  <li key={field}>
                    {humanize(field)}:{" "}
                    {msg ? <SourceLink messageId={msg} label="view message" /> : <span className="muted">resolved by a human, no message</span>}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}

      {actionable && mode === "view" && (
        <div className="row-actions">
          <button
            className="btn btn-primary"
            disabled={hasConflicts}
            title={hasConflicts ? "Resolve open conflicts first" : "Approve and publish to Jira"}
            onClick={() => act(() => api.approveDraft(detail.id, d.id))}
          >
            Approve and publish
          </button>
          <button className="btn" onClick={startEdit}>
            Edit
          </button>
          <button className="btn btn-ghost" onClick={() => setMode("reject")}>
            Reject
          </button>
        </div>
      )}
      {actionable && mode === "reject" && (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            void reject();
          }}
        >
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for rejecting" autoFocus />
          <button className="btn btn-danger btn-small" type="submit">
            Reject
          </button>
          <button className="btn btn-ghost btn-small" type="button" onClick={() => setMode("view")}>
            Cancel
          </button>
        </form>
      )}
      {d.status === "draft" && !detail.permissions.can_approve && (
        <p className="muted small">Only the reporter or an admin can approve, edit or reject.</p>
      )}
    </section>
  );
}
