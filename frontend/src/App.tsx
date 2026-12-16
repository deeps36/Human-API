import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  api,
  clearSession,
  getStoredUser,
  getToken,
  type ThreadDetail,
  type ThreadSummary,
  type User,
} from "./api";
import { AppContext, type ActOptions, type AppContextValue } from "./context";
import { useLiveUpdates } from "./useLiveUpdates";
import { SignIn } from "./components/SignIn";
import { Header } from "./components/Header";
import { ThreadList, type View } from "./components/ThreadList";
import { Channel } from "./components/Channel";
import { ThreadPanel } from "./components/ThreadPanel";
import { AuditPage } from "./components/AuditPage";
import { JiraPage } from "./components/JiraPage";
import { RequestsPage } from "./components/RequestsPage";
import { EvalsPage } from "./components/EvalsPage";
import { Toasts, type Toast } from "./components/Toasts";

export default function App() {
  const [users, setUsers] = useState<User[]>([]);
  const [usersError, setUsersError] = useState<string | null>(null);
  const [me, setMe] = useState<User | null>(() => (getToken() ? getStoredUser() : null));
  const [token, setToken] = useState<string | null>(() => getToken());
  const [view, setView] = useState<View>("channel");
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(() => sessionStorage.getItem("human_api_thread"));
  const [detail, setDetail] = useState<ThreadDetail | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [composerFocus, setComposerFocus] = useState(0);

  const selectedRef = useRef<string | null>(null);
  selectedRef.current = selectedId;
  const pendingFocus = useRef<string | null>(null);
  const toastSeq = useRef(0);

  // ----- helpers ------------------------------------------------------------------

  const notify = useCallback((text: string) => {
    const id = ++toastSeq.current;
    setToasts((ts) => [...ts, { id, text }]);
    window.setTimeout(() => setToasts((ts) => ts.filter((x) => x.id !== id)), 8000);
  }, []);

  const signOut = useCallback(() => {
    clearSession();
    setToken(null);
    setMe(null);
    setDetail(null);
    setSelectedId(null);
    setThreads([]);
  }, []);

  const handleError = useCallback(
    (err: unknown, options?: ActOptions) => {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          notify(`Session expired: ${err.detail}. Please sign in again.`);
          signOut();
          return;
        }
        if (err.status === 404 && options?.on404) {
          notify(options.on404);
          return;
        }
        notify(err.detail);
        return;
      }
      notify(err instanceof Error ? err.message : String(err));
    },
    [notify, signOut],
  );

  const loadUsers = useCallback(() => {
    api
      .users()
      .then((u) => {
        setUsers(u);
        setUsersError(null);
      })
      .catch((e: unknown) => setUsersError(e instanceof ApiError ? e.detail : String(e)));
  }, []);

  useEffect(loadUsers, [loadUsers]);

  const refreshThreads = useCallback(() => {
    if (!getToken()) return;
    api
      .threads()
      .then(setThreads)
      .catch((e: unknown) => handleError(e));
  }, [handleError]);

  const loadDetail = useCallback(
    (id: string) => {
      api
        .thread(id)
        .then((d) => {
          if (selectedRef.current === id) setDetail(d);
        })
        .catch((e: unknown) => {
          if (e instanceof ApiError && e.status === 404 && selectedRef.current === id) setSelectedId(null);
          handleError(e);
        });
    },
    [handleError],
  );

  // Load data whenever the signed-in user changes (permissions depend on the viewer).
  useEffect(() => {
    if (!token) return;
    refreshThreads();
    if (selectedRef.current) loadDetail(selectedRef.current);
  }, [token, refreshThreads, loadDetail]);

  useEffect(() => {
    if (selectedId) sessionStorage.setItem("human_api_thread", selectedId);
    else sessionStorage.removeItem("human_api_thread");
    if (!selectedId) {
      setDetail(null);
      return;
    }
    setDetail((d) => (d && d.id === selectedId ? d : null));
    loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const live = useLiveUpdates(token, (event) => {
    refreshThreads();
    if (event.thread_id === selectedRef.current) loadDetail(event.thread_id);
  });

  // ----- focus and highlight ------------------------------------------------------------

  const highlight = useCallback((messageId: string) => {
    const el = document.getElementById(`msg-${messageId}`);
    if (!el) return false;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    setHighlightId(messageId);
    window.setTimeout(() => setHighlightId((h) => (h === messageId ? null : h)), 2400);
    return true;
  }, []);

  // A citation in another thread: open it, then highlight once the messages are rendered.
  useEffect(() => {
    if (!detail || !pendingFocus.current) return;
    const target = pendingFocus.current;
    if (detail.messages.some((m) => m.id === target)) {
      pendingFocus.current = null;
      window.setTimeout(() => highlight(target), 50);
    }
  }, [detail, highlight]);

  const focusMessage = useCallback(
    (messageId: string, threadId?: string) => {
      setView("channel");
      if (threadId && threadId !== selectedRef.current) {
        pendingFocus.current = messageId;
        setSelectedId(threadId);
        return;
      }
      if (!highlight(messageId)) notify("That message is not in this thread.");
    },
    [highlight, notify],
  );

  const focusPanel = useCallback((elementId: string) => {
    const el = document.getElementById(elementId);
    if (!el) return;
    if (el instanceof HTMLDetailsElement) el.open = true;
    el.scrollIntoView({ behavior: "smooth", block: "start" });
    el.classList.remove("flash");
    void el.offsetWidth;
    el.classList.add("flash");
  }, []);

  const act = useCallback(
    async (call: () => Promise<ThreadDetail>, options?: ActOptions) => {
      try {
        const d = await call();
        if (d.id !== selectedRef.current) setSelectedId(d.id);
        setDetail(d);
        refreshThreads();
        return true;
      } catch (e) {
        handleError(e, options);
        return false;
      }
    },
    [handleError, refreshThreads],
  );

  const userMap = useMemo(() => new Map(users.map((u) => [u.id, u])), [users]);
  const nameOf = useCallback(
    (id: string | null | undefined) => {
      if (!id) return "Unassigned";
      if (id === "system") return "System";
      return userMap.get(id)?.name ?? detail?.participants.find((p) => p.id === id)?.name ?? id;
    },
    [userMap, detail],
  );

  // ----- session ------------------------------------------------------------------------

  const signIn = useCallback(
    async (userId: string) => {
      try {
        const user = await api.login(userId);
        setMe(user);
        setToken(getToken());
      } catch (e) {
        handleError(e);
      }
    },
    [handleError],
  );

  if (!me || !token) {
    return (
      <>
        <SignIn users={users} error={usersError} onRetry={loadUsers} onSignIn={signIn} />
        <Toasts toasts={toasts} onDismiss={(id) => setToasts((ts) => ts.filter((x) => x.id !== id))} />
      </>
    );
  }

  const selectThread = (id: string) => {
    setView("channel");
    setSelectedId(id);
  };

  const ctx: AppContextValue = { me, users, nameOf, act, focusMessage, focusPanel, openThread: selectThread, notify };

  const newReport = () => {
    setView("channel");
    setSelectedId(null);
    setComposerFocus((n) => n + 1);
  };

  return (
    <AppContext.Provider value={ctx}>
      <div className="app">
        <Header me={me} users={users} live={live} onSwitch={signIn} onSignOut={signOut} />
        <div className={view === "channel" ? "layout layout-channel" : "layout layout-page"}>
          <ThreadList
            threads={threads}
            selectedId={view === "channel" ? selectedId : null}
            view={view}
            onSelect={selectThread}
            onNewReport={newReport}
            onView={setView}
          />
          {view === "channel" && (
            <>
              <Channel
                detail={selectedId ? detail : null}
                loading={selectedId !== null && detail === null}
                highlightId={highlightId}
                focusComposer={composerFocus}
              />
              <ThreadPanel detail={selectedId ? detail : null} />
            </>
          )}
          {view === "audit" && <AuditPage onOpenThread={selectThread} onError={handleError} />}
          {view === "requests" && <RequestsPage onOpenThread={selectThread} onError={handleError} />}
          {view === "jira" && <JiraPage onOpenThread={selectThread} onError={handleError} />}
          {view === "evals" && <EvalsPage onError={handleError} />}
        </div>
      </div>
      <Toasts toasts={toasts} onDismiss={(id) => setToasts((ts) => ts.filter((x) => x.id !== id))} />
    </AppContext.Provider>
  );
}
