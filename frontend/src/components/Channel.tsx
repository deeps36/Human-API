import { useEffect, useRef } from "react";
import { api, humanize, type ThreadDetail } from "../api";
import { useApp } from "../context";
import { Composer } from "./Composer";
import { MessageItem } from "./MessageItem";
import { StatusBadge } from "./StatusBadge";

interface Props {
  detail: ThreadDetail | null;
  loading: boolean;
  highlightId: string | null;
  focusComposer: number;
}

export function Channel({ detail, loading, highlightId, focusComposer }: Props) {
  const { act, me } = useApp();
  const bottom = useRef<HTMLDivElement>(null);
  const count = detail?.messages.length ?? 0;

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [count, detail?.id]);

  const submit = (text: string) =>
    detail ? act(() => api.postMessage(detail.id, text)) : act(() => api.createThread(text));

  return (
    <section className="channel">
      <div className="channel-head">
        {detail ? (
          <>
            <div>
              <h2>{detail.title}</h2>
              <span className="muted small">
                {detail.id} · {humanize(detail.issue_type)}
              </span>
            </div>
            <StatusBadge status={detail.status} />
          </>
        ) : (
          <div>
            <h2>{loading ? "Loading thread" : "New report"}</h2>
            <span className="muted small">
              {loading ? "" : "Describe what is wrong. Vague is fine: the bot will ask for what is missing."}
            </span>
          </div>
        )}
      </div>

      <div className="messages">
        {!detail && !loading && (
          <div className="empty-channel">
            <p>Posting as {me.name}.</p>
            <p className="muted small">Example: "payments-api is failing"</p>
          </div>
        )}
        {detail?.messages.map((m) => (
          <MessageItem key={m.id} message={m} detail={detail} highlighted={m.id === highlightId} />
        ))}
        <div ref={bottom} />
      </div>

      <Composer
        placeholder={detail ? `Message as ${me.name}` : `Report an issue as ${me.name}`}
        submitLabel={detail ? "Send" : "Report"}
        onSubmit={submit}
        focusSignal={focusComposer}
      />
    </section>
  );
}
