import { useState } from "react";
import { api, formatDateTime, humanize, type ToolRequest } from "../api";
import { useApp } from "../context";
import { usePageData } from "./usePageData";

interface Props {
  onOpenThread: (id: string) => void;
  onError: (e: unknown) => void;
}

function describe(r: ToolRequest): string {
  if (r.tool === "add_thread_comment") return `Post: "${r.arguments.text}"`;
  if (r.tool === "publish_jira_ticket") return `Publish draft ${r.arguments.draft_id} to Jira`;
  return "Create an incomplete draft";
}

function outcome(r: ToolRequest): string {
  if (r.status === "rejected") return r.result.reason ? `Rejected: ${r.result.reason}` : "Rejected";
  if (r.result.jira_key) return `Published ${r.result.jira_key}`;
  if (r.result.draft_id) return `Draft ${r.result.draft_id}`;
  return r.status === "executed" ? "Done" : "";
}

export function RequestsPage({ onOpenThread, onError }: Props) {
  const { nameOf } = useApp();
  const { data, loading, reload } = usePageData(() => api.toolRequests(), onError);
  const [busy, setBusy] = useState<string | null>(null);

  async function decide(r: ToolRequest, approve: boolean) {
    let reason = "";
    if (!approve) {
      const input = window.prompt("Reason for rejecting (optional)");
      if (input === null) return;
      reason = input;
    }
    setBusy(r.id);
    try {
      await (approve ? api.approveToolRequest(r.id) : api.rejectToolRequest(r.id, reason));
      reload();
    } catch (e) {
      onError(e);
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h2>Agent requests</h2>
          <p className="muted small">
            Writes asked for by MCP clients. Nothing runs until a person approves it, with that
            person's permissions: only the reporter or an admin can approve publishing.
          </p>
        </div>
        <button className="btn" onClick={reload} disabled={loading}>
          Refresh
        </button>
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Request</th>
              <th>Action</th>
              <th>Requested by</th>
              <th>Thread</th>
              <th>When</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {data?.length === 0 && (
              <tr>
                <td colSpan={6} className="muted">
                  No agent requests yet. Run backend/examples/mcp_demo.py to make one.
                </td>
              </tr>
            )}
            {data?.map((r) => (
              <tr key={r.id}>
                <td className="nowrap">
                  <strong>{r.id}</strong>
                  <div className="muted small">{humanize(r.tool)}</div>
                </td>
                <td>{describe(r)}</td>
                <td className="nowrap">{nameOf(r.requested_by)}</td>
                <td className="nowrap">
                  <button className="link" onClick={() => onOpenThread(r.thread_id)}>
                    {r.thread_id}
                  </button>
                </td>
                <td className="nowrap">{formatDateTime(r.created_at)}</td>
                <td className="nowrap">
                  {r.status === "pending" ? (
                    <span className="chips">
                      <button className="btn btn-primary" disabled={busy === r.id} onClick={() => decide(r, true)}>
                        Approve
                      </button>
                      <button className="btn" disabled={busy === r.id} onClick={() => decide(r, false)}>
                        Reject
                      </button>
                    </span>
                  ) : (
                    <span>
                      {outcome(r)}
                      {r.decided_by && <div className="muted small">by {nameOf(r.decided_by)}</div>}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </main>
  );
}
