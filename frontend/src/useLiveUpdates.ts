import { useEffect, useRef, useState } from "react";
import { wsUrl } from "./api";

export interface ThreadEvent {
  type: "thread.created" | "thread.updated" | string;
  thread_id: string;
}

export type LiveState = "connecting" | "live" | "offline";

/** Subscribes to server push events, reconnecting with exponential backoff. */
export function useLiveUpdates(token: string | null, onEvent: (e: ThreadEvent) => void): LiveState {
  const [state, setState] = useState<LiveState>("connecting");
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    if (!token) return;
    let socket: WebSocket | null = null;
    let timer: number | undefined;
    let delay = 1000;
    let stopped = false;

    const connect = () => {
      setState("connecting");
      socket = new WebSocket(wsUrl(token));
      socket.onopen = () => {
        delay = 1000;
        setState("live");
      };
      socket.onmessage = (msg) => {
        try {
          const event = JSON.parse(String(msg.data)) as ThreadEvent;
          if (event && typeof event.thread_id === "string") handler.current(event);
        } catch {
          // Ignore frames that are not JSON events.
        }
      };
      socket.onclose = () => {
        if (stopped) return;
        setState("offline");
        timer = window.setTimeout(connect, delay);
        delay = Math.min(delay * 2, 15000);
      };
      socket.onerror = () => socket?.close();
    };

    connect();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      socket?.close();
    };
  }, [token]);

  return state;
}
