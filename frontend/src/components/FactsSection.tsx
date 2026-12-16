import { api, formatTime, humanize, type ThreadDetail } from "../api";
import { useApp } from "../context";
import { SourceLink } from "./SourceLink";

export function FactsSection({ detail }: { detail: ThreadDetail }) {
  const { nameOf, act } = useApp();
  const canConfirm = detail.permissions.can_confirm_field;
  return (
    <section className="card">
      <h3>Facts</h3>
      {detail.facts.length === 0 && <p className="muted small">Nothing extracted yet.</p>}
      <ul className="facts">
        {detail.facts.map((f) => (
          <li key={f.field} className="fact">
            <div className="fact-head">
              <span className="field-name">{humanize(f.field)}</span>
              <span className={f.status === "agreed" ? "badge badge-ok" : "badge badge-proposed"}>
                {f.status === "agreed" ? "Agreed" : "Proposed"}
              </span>
            </div>
            <div className="fact-value">{f.value}</div>
            <div className="muted small fact-meta">
              {humanize(f.reason)} by {nameOf(f.set_by)}
              {f.supporters.length > 1 && ` · supported by ${f.supporters.map(nameOf).join(", ")}`} ·{" "}
              <SourceLink messageId={f.source_message_id} /> · v{f.version}
            </div>
            {canConfirm && f.status !== "agreed" && (
              <button
                className="btn btn-small"
                onClick={() => act(() => api.confirmField(detail.id, f.field))}
              >
                Confirm
              </button>
            )}
            {f.history.length > 1 && (
              <details className="collapsible">
                <summary>History ({f.history.length} versions)</summary>
                <ol className="history">
                  {f.history.map((v) => (
                    <li key={v.version}>
                      <strong>v{v.version}</strong> "{v.value}" · {v.status} · {humanize(v.reason)} by{" "}
                      {nameOf(v.set_by)} at {formatTime(v.created_at)} · <SourceLink messageId={v.source_message_id} />
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
