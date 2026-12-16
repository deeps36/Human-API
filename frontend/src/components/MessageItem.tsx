import {
  api,
  dataString,
  dataStrings,
  duplicateCandidates,
  duplicateCitations,
  formatTime,
  humanize,
  parseTime,
  type Message,
  type ThreadDetail,
} from "../api";
import { useApp } from "../context";
import { FormattedText } from "./FormattedText";
import { StatusBadge } from "./StatusBadge";

interface Props {
  message: Message;
  detail: ThreadDetail;
  highlighted: boolean;
}

const BOT_LABEL: Record<string, string> = {
  clarification: "Clarification",
  confirmation_request: "Please confirm",
  conflict: "Conflict",
  needs_info: "Needs info",
  draft: "Draft ready",
  info: "Note",
  duplicate_suggestion: "Possible duplicate",
  duplicate_summary: "Summary from canonical thread",
};

const PRE_DRAFT = ["clarifying", "awaiting_confirmation", "needs_info", "ready"];

/**
 * The detail view has no explicit "dismissed" flag, so derive it: only the latest suggestion is live,
 * only before drafting, and not once a duplicate.dismissed audit entry follows it.
 */
function suggestionState(m: Message, detail: ThreadDetail): "open" | "dismissed" | "superseded" | "closed" {
  if (!PRE_DRAFT.includes(detail.status) || detail.canonical_thread_id) return "closed";
  const latest = [...detail.messages].reverse().find((x) => x.kind === "duplicate_suggestion");
  if (latest && latest.id !== m.id) return "superseded";
  const posted = parseTime(m.created_at)?.getTime() ?? 0;
  const dismissed = detail.audit.some(
    (e) => e.action === "duplicate.dismissed" && (parseTime(e.at)?.getTime() ?? 0) >= posted,
  );
  return dismissed ? "dismissed" : "open";
}

const DUPLICATE_404 = "Duplicate handling is not available on this server yet.";

export function MessageItem({ message: m, detail, highlighted }: Props) {
  const { nameOf, me } = useApp();
  const isUser = m.kind === "user" || m.author_id !== null;
  const cls = `message ${isUser ? "message-user" : `message-bot bot-${m.kind}`}${
    m.author_id === me.id ? " mine" : ""
  }${highlighted ? " highlight" : ""}`;

  return (
    <article id={`msg-${m.id}`} className={cls}>
      <div className="message-head">
        {isUser ? (
          <>
            <span className="avatar avatar-small">{nameOf(m.author_id).charAt(0)}</span>
            <strong>{nameOf(m.author_id)}</strong>
            {m.author_id === detail.reporter_id && <span className="role-tag">reporter</span>}
            {m.author_id === detail.assignee_id && <span className="role-tag">assignee</span>}
          </>
        ) : (
          <>
            <span className="avatar avatar-small avatar-bot">H</span>
            <strong>Human API</strong>
            <span className={`kind-tag kind-${m.kind}`}>{BOT_LABEL[m.kind] ?? humanize(m.kind)}</span>
          </>
        )}
        <span className="muted small message-time">{formatTime(m.created_at)}</span>
      </div>
      <div className="message-body">{isUser ? <p className="user-text">{m.body}</p> : <BotBody m={m} detail={detail} />}</div>
    </article>
  );
}

function BotBody({ m, detail }: { m: Message; detail: ThreadDetail }) {
  const { act, focusPanel, focusMessage, openThread, nameOf } = useApp();
  const perms = detail.permissions;

  switch (m.kind) {
    case "confirmation_request": {
      const last = [...detail.messages].reverse().find((x) => x.kind === "confirmation_request");
      const open = last?.id === m.id && detail.pending_summary !== null && detail.status === "awaiting_confirmation";
      return (
        <>
          <FormattedText text={m.body} />
          {open &&
            (perms.can_resolve ? (
              <div className="message-actions">
                <button className="btn btn-primary btn-small" onClick={() => act(() => api.confirmSummary(detail.id))}>
                  Confirm all
                </button>
                <span className="muted small">or reply with a correction</span>
              </div>
            ) : (
              <p className="muted small">Waiting for the reporter to confirm.</p>
            ))}
        </>
      );
    }
    case "conflict": {
      const id = dataString(m, "conflict_id");
      const conflict = detail.conflicts.find((c) => c.id === id);
      return (
        <>
          <FormattedText text={m.body} />
          <div className="message-actions">
            {conflict?.status === "resolved" ? (
              <span className="muted small">
                Resolved as "{conflict.resolution}" by {nameOf(conflict.resolved_by)}
              </span>
            ) : (
              id && (
                <button className="link" onClick={() => focusPanel(`conflict-${id}`)}>
                  Open conflict panel
                </button>
              )
            )}
          </div>
        </>
      );
    }
    case "needs_info": {
      const missing = dataStrings(m, "missing");
      return (
        <>
          <FormattedText text={m.body} />
          {missing.length > 0 && (
            <div className="chips">
              {missing.map((f) => (
                <span key={f} className="chip chip-missing">
                  {humanize(f)}
                </span>
              ))}
            </div>
          )}
        </>
      );
    }
    case "draft": {
      const draftId = dataString(m, "draft_id");
      return (
        <>
          <FormattedText text={m.body} />
          {draftId && (
            <div className="message-actions">
              <button className="link" onClick={() => focusPanel(`draft-${draftId}`)}>
                View draft card
              </button>
            </div>
          )}
        </>
      );
    }
    case "duplicate_suggestion": {
      const candidates = duplicateCandidates(m);
      const state = suggestionState(m, detail);
      const active = state === "open" && (perms.is_reporter || perms.is_admin);
      return (
        <>
          <FormattedText text={m.body} />
          <ul className="candidates">
            {candidates.map((c) => (
              <li key={c.thread_id} className="candidate">
                <div>
                  <button className="link" onClick={() => openThread(c.thread_id)}>
                    {c.title}
                  </button>{" "}
                  <span className="muted small">{c.thread_id}</span>
                  <div className="thread-meta">
                    <StatusBadge status={c.status} />
                    <span className={`badge strength-${c.strength}`}>
                      {c.strength === "strong" ? "Strong match" : "Possible match"}
                    </span>
                    <span className="muted small">score {c.score.toFixed(2)}</span>
                  </div>
                </div>
                {active && (
                  <button
                    className="btn btn-small"
                    onClick={() => act(() => api.confirmDuplicate(detail.id, c.thread_id), { on404: DUPLICATE_404 })}
                  >
                    Yes, same issue
                  </button>
                )}
              </li>
            ))}
          </ul>
          {active && (
            <div className="message-actions">
              <button
                className="btn btn-ghost btn-small"
                onClick={() => act(() => api.dismissDuplicate(detail.id), { on404: DUPLICATE_404 })}
              >
                Not a duplicate
              </button>
            </div>
          )}
          {state === "open" && !active && (
            <p className="muted small">The reporter decides whether this is a duplicate.</p>
          )}
          {state === "dismissed" && <p className="muted small">Dismissed: not a duplicate.</p>}
          {state === "superseded" && <p className="muted small">Superseded by a later suggestion.</p>}
          {state === "closed" && detail.canonical_thread_id && (
            <p className="muted small">Marked as a duplicate of {detail.canonical_thread_id}.</p>
          )}
        </>
      );
    }
    case "duplicate_summary": {
      const canonical = dataString(m, "canonical_thread_id");
      const citations = duplicateCitations(m);
      return (
        <>
          <FormattedText text={m.body} />
          {citations.length > 0 && <div className="muted small citations-label">Sources</div>}
          {citations.length > 0 && (
            <ol className="citations">
              {citations.map((c) => (
                <li key={c.message_id}>
                  <button className="link" onClick={() => focusMessage(c.message_id, canonical ?? undefined)}>
                    {c.text}
                  </button>
                </li>
              ))}
            </ol>
          )}
          {canonical && (
            <div className="message-actions">
              <button className="link" onClick={() => openThread(canonical)}>
                Open canonical thread {canonical}
              </button>
            </div>
          )}
        </>
      );
    }
    default:
      return <FormattedText text={m.body} />;
  }
}
