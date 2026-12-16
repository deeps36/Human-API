import { api, formatDateTime } from "../api";
import { useApp } from "../context";
import { usePageData } from "./usePageData";

interface Props {
  onOpenThread: (id: string) => void;
  onError: (e: unknown) => void;
}

function detailsText(details: Record<string, unknown>): string {
  return Object.entries(details)
    .map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`)
    .join(" · ");
}

export function AuditPage({ onOpenThread, onError }: Props) {
  const { nameOf } = useApp();
  const { data, loading, reload } = usePageData(api.audit, onError);
  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h2>Audit log</h2>
          <p className="muted small">Every state change, newest first. Who did what, to which thread, and why.</p>
        </div>
        <button className="btn" onClick={reload} disabled={loading}>
          Refresh
        </button>
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>When</th>
              <th>Actor</th>
              <th>Action</th>
              <th>Thread</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {data?.length === 0 && (
              <tr>
                <td colSpan={5} className="muted">
                  No entries yet.
                </td>
              </tr>
            )}
            {data?.map((e, i) => (
              <tr key={i}>
                <td className="nowrap">{formatDateTime(e.at)}</td>
                <td className="nowrap">{nameOf(e.actor)}</td>
                <td>
                  <code>{e.action}</code>
                </td>
                <td className="nowrap">
                  {e.target ? (
                    <button className="link" onClick={() => onOpenThread(e.target!)}>
                      {e.target}
                    </button>
                  ) : (
                    ""
                  )}
                </td>
                <td className="small">{detailsText(e.details)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </main>
  );
}
