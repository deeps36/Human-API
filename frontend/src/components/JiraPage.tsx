import { api } from "../api";
import { useApp } from "../context";
import { usePageData } from "./usePageData";

interface Props {
  onOpenThread: (id: string) => void;
  onError: (e: unknown) => void;
}

export function JiraPage({ onOpenThread, onError }: Props) {
  const { nameOf } = useApp();
  const { data, loading, reload } = usePageData(api.jiraIssues, onError);
  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h2>Jira</h2>
          <p className="muted small">Tickets published through the Jira adapter (in-memory for the demo).</p>
        </div>
        <button className="btn" onClick={reload} disabled={loading}>
          Refresh
        </button>
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Key</th>
              <th>Summary</th>
              <th>Priority</th>
              <th>Labels</th>
              <th>Reporter</th>
              <th>Assignee</th>
              <th>Thread</th>
            </tr>
          </thead>
          <tbody>
            {data?.length === 0 && (
              <tr>
                <td colSpan={7} className="muted">
                  Nothing published yet. Approve a draft to publish it.
                </td>
              </tr>
            )}
            {data?.map((i) => (
              <tr key={i.key}>
                <td className="nowrap">
                  <strong>{i.key}</strong>
                </td>
                <td>
                  {i.summary} {i.incomplete && <span className="badge badge-warn">Incomplete</span>}
                </td>
                <td>
                  <span className={`badge priority-${i.priority}`}>{i.priority}</span>
                </td>
                <td>
                  <span className="chips">
                    {i.labels.map((l) => (
                      <span key={l} className="chip">
                        {l}
                      </span>
                    ))}
                  </span>
                </td>
                <td className="nowrap">{nameOf(i.reporter_id)}</td>
                <td className="nowrap">{nameOf(i.assignee_id)}</td>
                <td className="nowrap">
                  <button className="link" onClick={() => onOpenThread(i.thread_id)}>
                    {i.thread_id}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </main>
  );
}
