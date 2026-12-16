import { createContext, useContext } from "react";
import type { ThreadDetail, User } from "./api";

export interface ActOptions {
  /** Message shown instead of the server's detail when the endpoint does not exist yet. */
  on404?: string;
}

export interface AppContextValue {
  me: User;
  users: User[];
  nameOf: (userId: string | null | undefined) => string;
  /** Run a mutating call that returns the updated thread; errors become toasts. Resolves true on success. */
  act: (call: () => Promise<ThreadDetail>, options?: ActOptions) => Promise<boolean>;
  /** Scroll to and highlight a message in the channel, opening its thread first if needed. */
  focusMessage: (messageId: string, threadId?: string) => void;
  /** Scroll to an element in the thread panel by DOM id. */
  focusPanel: (elementId: string) => void;
  openThread: (threadId: string) => void;
  notify: (text: string) => void;
}

export const AppContext = createContext<AppContextValue | null>(null);

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("AppContext missing");
  return ctx;
}
