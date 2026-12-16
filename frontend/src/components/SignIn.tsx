import type { User } from "../api";

interface Props {
  users: User[];
  error: string | null;
  onRetry: () => void;
  onSignIn: (userId: string) => void;
}

export function SignIn({ users, error, onRetry, onSignIn }: Props) {
  return (
    <main className="signin">
      <div className="signin-head">
        <h1>Human API</h1>
        <p className="muted">
          Turns vague issue reports into complete, agreed and approved tickets. Pick a demo user to join the channel.
        </p>
      </div>
      {error && (
        <div className="banner banner-error">
          Could not load users: {error}{" "}
          <button className="btn btn-small" onClick={onRetry}>
            Retry
          </button>
        </div>
      )}
      <div className="user-cards">
        {users.map((u) => (
          <button key={u.id} className="user-card" onClick={() => onSignIn(u.id)}>
            <span className="avatar">{u.name.charAt(0)}</span>
            <span className="user-card-text">
              <strong>{u.name}</strong>
              <span className="muted small">{u.email}</span>
            </span>
            {u.role === "admin" && <span className="badge badge-admin">Admin</span>}
          </button>
        ))}
      </div>
      <p className="muted small">Demo sign-in, no password. Use "Switch user" in the header to act as someone else.</p>
    </main>
  );
}
