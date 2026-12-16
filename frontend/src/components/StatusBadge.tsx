import { humanize, type ThreadStatus } from "../api";

export function StatusBadge({ status }: { status: ThreadStatus | string }) {
  return <span className={`badge status-${status}`}>{humanize(status)}</span>;
}
