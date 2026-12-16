import { humanize, type ThreadSummary } from "../api";
import { StatusBadge } from "./StatusBadge";

export type View = "channel" | "requests" | "audit" | "jira" | "evals";

interface Props {
  threads: ThreadSummary[];
  selectedId: string | null;
  view: View;
  onSelect: (id: string) => void;
  onNewReport: () => void;
  onView: (view: View) => void;
}

export function ThreadList({ threads, selectedId, view, onSelect, onNewReport, onView }: Props) {
  return (
    <aside className="sidebar">
      <button className="btn btn-primary btn-block" onClick={onNewReport}>
        New report
      </button>
      <div className="sidebar-label">Threads</div>
      <ul className="thread-list">
        {threads.length === 0 && <li className="muted small empty">No reports yet.</li>}
        {threads.map((t) => (
          <li key={t.id}>
            <button
              className={`thread-item${t.id === selectedId ? " selected" : ""}`}
              onClick={() => onSelect(t.id)}
            >
              <span className="thread-title">{t.title}</span>
              <span className="thread-meta">
                <StatusBadge status={t.status} />
                {t.has_open_conflicts && <span className="badge badge-conflict">Conflict</span>}
              </span>
              <span className="thread-meta muted small">
                <span>{humanize(t.issue_type)}</span>
                <span className="mini-score" title="Readiness score">
                  <span className="mini-bar">
                    <span style={{ width: `${Math.round(t.score * 100)}%` }} />
                  </span>
                  {Math.round(t.score * 100)}%
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      <nav className="sidebar-nav">
        <div className="sidebar-label">Views</div>
        {(
          [
            ["channel", "Channel"],
            ["audit", "Audit log"],
            ["requests", "Agent requests"],
            ["jira", "Jira"],
            ["evals", "Evaluations"],
          ] as [View, string][]
        ).map(([v, label]) => (
          <button key={v} className={`nav-link${view === v ? " active" : ""}`} onClick={() => onView(v)}>
            {label}
          </button>
        ))}
      </nav>
    </aside>
  );
}
