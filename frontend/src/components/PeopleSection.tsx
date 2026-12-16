import { api, humanize, ISSUE_TYPES, type IssueType, type ThreadDetail } from "../api";
import { useApp } from "../context";

const PRE_DRAFT = ["clarifying", "awaiting_confirmation", "needs_info", "ready"];

export function PeopleSection({ detail }: { detail: ThreadDetail }) {
  const { users, act } = useApp();
  const canEdit = detail.permissions.can_resolve;
  return (
    <section className="card">
      <h3>People</h3>
      <ul className="people">
        {detail.participants.map((u) => (
          <li key={u.id}>
            <span className="avatar avatar-small">{u.name.charAt(0)}</span>
            <span>{u.name}</span>
            {u.id === detail.reporter_id && <span className="role-tag">reporter</span>}
            {u.id === detail.assignee_id && <span className="role-tag">assignee</span>}
            {u.role === "admin" && <span className="role-tag">admin</span>}
          </li>
        ))}
      </ul>
      <label className="form-row">
        <span className="muted small">Assignee</span>
        <select
          value={detail.assignee_id ?? ""}
          disabled={!canEdit}
          onChange={(e) => e.target.value && act(() => api.assign(detail.id, e.target.value))}
        >
          <option value="">Unassigned</option>
          {users.map((u) => (
            <option key={u.id} value={u.id}>
              {u.name}
            </option>
          ))}
        </select>
      </label>
      <label className="form-row">
        <span className="muted small">Issue type</span>
        <select
          value={detail.issue_type}
          disabled={!canEdit || !PRE_DRAFT.includes(detail.status)}
          onChange={(e) => act(() => api.setIssueType(detail.id, e.target.value as IssueType))}
        >
          {ISSUE_TYPES.map((t) => (
            <option key={t} value={t}>
              {humanize(t)}
            </option>
          ))}
        </select>
      </label>
      {!canEdit && <p className="muted small">Only the reporter, assignee or an admin can change these.</p>}
    </section>
  );
}
