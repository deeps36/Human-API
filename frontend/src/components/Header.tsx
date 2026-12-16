import type { User } from "../api";
import type { LiveState } from "../useLiveUpdates";

interface Props {
  me: User;
  users: User[];
  live: LiveState;
  onSwitch: (userId: string) => void;
  onSignOut: () => void;
}

export function Header({ me, users, live, onSwitch, onSignOut }: Props) {
  return (
    <header className="header">
      <div className="brand">
        Human API <span className="muted">#incidents</span>
      </div>
      <div className="header-right">
        <span className={`live live-${live}`} title="Live updates">
          {live === "live" ? "Live" : live === "connecting" ? "Connecting" : "Offline, retrying"}
        </span>
        <span className="avatar avatar-small">{me.name.charAt(0)}</span>
        <span className="header-user">
          {me.name}
          {me.role === "admin" && <span className="badge badge-admin">Admin</span>}
        </span>
        <label className="switch-user">
          <span className="muted small">Switch user</span>
          <select value={me.id} onChange={(e) => onSwitch(e.target.value)} aria-label="Switch user">
            {users.map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
          </select>
        </label>
        <button className="btn btn-ghost btn-small" onClick={onSignOut}>
          Sign out
        </button>
      </div>
    </header>
  );
}
