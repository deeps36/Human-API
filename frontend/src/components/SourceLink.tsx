import { useApp } from "../context";

export function SourceLink({ messageId, label }: { messageId: string | null; label?: string }) {
  const { focusMessage } = useApp();
  if (!messageId) return <span className="muted small">no source message</span>;
  return (
    <button className="link small" onClick={() => focusMessage(messageId)}>
      {label ?? "source"}
    </button>
  );
}
