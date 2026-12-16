// Typed client for the Human API backend. Shapes mirror backend/src/human_api/services/serialize.py.

export const API_URL: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

const TOKEN_KEY = "human_api_token";
const USER_KEY = "human_api_user";

// ----- types ------------------------------------------------------------------

export type Role = "member" | "admin";
export type IssueType = "production_incident" | "bug_report" | "feature_request";
export const ISSUE_TYPES: IssueType[] = ["production_incident", "bug_report", "feature_request"];

export type ThreadStatus =
  | "clarifying"
  | "awaiting_confirmation"
  | "needs_info"
  | "ready"
  | "drafted"
  | "approved"
  | "published"
  | "duplicate"
  | "resolved";

export type ActionKind =
  | "ask_clarification"
  | "wait_for_answer"
  | "enter_needs_info"
  | "wait_for_info"
  | "resolve_conflicts"
  | "request_confirmation"
  | "draft_ticket"
  | "await_approval"
  | "publish"
  | "none";

export interface User {
  id: string;
  name: string;
  email: string;
  role: Role;
}

export interface FieldVersion {
  version: number;
  value: string;
  normalized: string;
  status: "proposed" | "agreed";
  reason: "proposed" | "edited" | "corroborated" | "confirmed" | "resolved";
  set_by: string;
  source_message_id: string | null;
  supporters: string[];
  created_at: string;
}

export interface Fact extends FieldVersion {
  field: string;
  history: FieldVersion[];
}

export interface Conflict {
  id: string;
  field: string;
  existing_value: string;
  existing_source: string | null;
  proposed_value: string;
  proposed_by: string;
  proposed_source: string | null;
  status: "open" | "resolved";
  resolved_by: string | null;
  resolution: string | null;
}

export interface Draft {
  id: string;
  summary: string;
  description: string;
  reporter_id: string;
  assignee_id: string | null;
  priority: string;
  priority_reason: string;
  labels: string[];
  citations: Record<string, string | null>;
  incomplete: boolean;
  missing_fields: string[];
  status: "draft" | "approved" | "published" | "rejected";
  jira_key: string | null;
  rejection_reason: string | null;
}

export interface ReadinessField {
  name: string;
  weight: number;
  earned: number;
  required: boolean;
  state: "present" | "missing" | "invalid";
  agreed: boolean;
  reason: string;
}

export interface Readiness {
  issue_type: IssueType;
  score: number;
  threshold: number;
  complete: boolean;
  ready_to_draft: boolean;
  missing_required: string[];
  unconfirmed_required: string[];
  invalid: Record<string, string>;
  fields: ReadinessField[];
  explain: string[];
}

export interface NextAction {
  kind: ActionKind;
  fields: string[];
  conflict_ids: string[];
  notify: string[];
  draft_id: string | null;
}

export interface Permissions {
  is_reporter: boolean;
  is_assignee: boolean;
  is_admin: boolean;
  can_resolve: boolean;
  can_confirm_field: boolean;
  can_approve: boolean;
}

export interface DuplicateCandidate {
  thread_id: string;
  title: string;
  status: ThreadStatus;
  score: number;
  strength: "strong" | "possible";
}

export interface Citation {
  message_id: string;
  text: string;
}

export type MessageKind =
  | "user"
  | "clarification"
  | "confirmation_request"
  | "conflict"
  | "needs_info"
  | "draft"
  | "info"
  | "duplicate_suggestion"
  | "duplicate_summary";

export interface Message {
  id: string;
  author_id: string | null;
  kind: MessageKind | string;
  body: string;
  // Data depends on kind; read it through the helpers below.
  data: Record<string, unknown>;
  created_at: string | null;
}

export interface ThreadSummary {
  id: string;
  title: string;
  issue_type: IssueType;
  status: ThreadStatus;
  reporter_id: string;
  assignee_id: string | null;
  canonical_thread_id: string | null;
  has_open_conflicts: boolean;
  score: number;
}

export interface AuditEntry {
  at: string;
  actor: string;
  action: string;
  target?: string;
  details: Record<string, unknown>;
}

export interface ThreadDetail extends ThreadSummary {
  clarification_rounds: number;
  max_clarification_rounds: number;
  awaiting_answer: boolean;
  pending_summary: Record<string, number> | null;
  participants: User[];
  messages: Message[];
  facts: Fact[];
  readiness: Readiness;
  conflicts: Conflict[];
  drafts: Draft[];
  next_action: NextAction;
  permissions: Permissions;
  audit: AuditEntry[];
}

export interface JiraIssue {
  key: string;
  summary: string;
  priority: string;
  labels: string[];
  assignee_id: string | null;
  reporter_id: string;
  thread_id: string;
  incomplete: boolean;
}

export interface EvalRun {
  id: string;
  created_at: string;
  dataset_version: string;
  extractor: string;
  git_commit: string | null;
  passed: boolean;
  metrics: Record<string, number>;
  floors: Record<string, number>;
}

export interface DraftChanges {
  summary?: string;
  description?: string;
  priority?: string;
  labels?: string[];
}

// ----- message data helpers -------------------------------------------------------

export function dataString(m: Message, key: string): string | null {
  const v = m.data[key];
  return typeof v === "string" ? v : null;
}

export function dataStrings(m: Message, key: string): string[] {
  const v = m.data[key];
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

export function duplicateCandidates(m: Message): DuplicateCandidate[] {
  const v = m.data["candidates"];
  return Array.isArray(v) ? (v as DuplicateCandidate[]) : [];
}

export function duplicateCitations(m: Message): Citation[] {
  const v = m.data["citations"];
  return Array.isArray(v) ? (v as Citation[]) : [];
}

// ----- session ------------------------------------------------------------------

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): User | null {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

function storeSession(token: string, user: User): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

// ----- transport ----------------------------------------------------------------

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(detail);
  }
}

function detailText(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    // FastAPI validation errors: [{loc, msg, type}]
    if (Array.isArray(d)) {
      return d
        .map((e) => (e && typeof e === "object" && "msg" in e ? String((e as { msg: unknown }).msg) : String(e)))
        .join("; ");
    }
  }
  return `request failed (${status})`;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Is the backend running?");
  }
  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!res.ok) throw new ApiError(res.status, detailText(parsed, res.status));
  return parsed as T;
}

const enc = encodeURIComponent;
const t = (id: string) => `/threads/${enc(id)}`;

/** A write an MCP agent asked for; it runs only after a human approves it. */
export interface ToolRequest {
  id: string;
  tool: "add_thread_comment" | "create_jira_draft" | "publish_jira_ticket";
  thread_id: string;
  arguments: Record<string, string>;
  requested_by: string;
  status: "pending" | "executed" | "rejected";
  decided_by: string | null;
  result: Record<string, string>;
  created_at: string | null;
  decided_at: string | null;
}

export const api = {
  users: () => request<User[]>("GET", "/users"),
  async login(userId: string): Promise<User> {
    const r = await request<{ token: string; user: User }>("POST", "/auth/login", { user_id: userId });
    storeSession(r.token, r.user);
    return r.user;
  },
  threads: () => request<ThreadSummary[]>("GET", "/threads"),
  createThread: (text: string) => request<ThreadDetail>("POST", "/threads", { text }),
  thread: (id: string) => request<ThreadDetail>("GET", t(id)),
  postMessage: (id: string, text: string) => request<ThreadDetail>("POST", `${t(id)}/messages`, { text }),
  assign: (id: string, assigneeId: string) =>
    request<ThreadDetail>("POST", `${t(id)}/assign`, { assignee_id: assigneeId }),
  setIssueType: (id: string, issueType: IssueType) =>
    request<ThreadDetail>("POST", `${t(id)}/issue-type`, { issue_type: issueType }),
  confirmSummary: (id: string) => request<ThreadDetail>("POST", `${t(id)}/confirm-summary`),
  confirmField: (id: string, field: string) => request<ThreadDetail>("POST", `${t(id)}/facts/${enc(field)}/confirm`),
  resolveConflict: (id: string, conflictId: string, value: string) =>
    request<ThreadDetail>("POST", `${t(id)}/conflicts/${enc(conflictId)}/resolve`, { value }),
  reopen: (id: string) => request<ThreadDetail>("POST", `${t(id)}/reopen`),
  draftAnyway: (id: string) => request<ThreadDetail>("POST", `${t(id)}/draft-anyway`),
  editDraft: (id: string, draftId: string, changes: DraftChanges) =>
    request<ThreadDetail>("PATCH", `${t(id)}/drafts/${enc(draftId)}`, changes),
  approveDraft: (id: string, draftId: string) =>
    request<ThreadDetail>("POST", `${t(id)}/drafts/${enc(draftId)}/approve`),
  rejectDraft: (id: string, draftId: string, reason: string) =>
    request<ThreadDetail>("POST", `${t(id)}/drafts/${enc(draftId)}/reject`, { reason }),
  confirmDuplicate: (id: string, canonicalThreadId: string) =>
    request<ThreadDetail>("POST", `${t(id)}/duplicate/confirm`, { canonical_thread_id: canonicalThreadId }),
  dismissDuplicate: (id: string) => request<ThreadDetail>("POST", `${t(id)}/duplicate/dismiss`),
  audit: () => request<AuditEntry[]>("GET", "/audit"),
  jiraIssues: () => request<JiraIssue[]>("GET", "/jira/issues"),
  evalRuns: () => request<EvalRun[]>("GET", "/evals/runs"),
  toolRequests: (status = "") => request<ToolRequest[]>("GET", `/tool-requests?status=${enc(status)}`),
  approveToolRequest: (id: string) => request<ToolRequest>("POST", `/tool-requests/${enc(id)}/approve`),
  rejectToolRequest: (id: string, reason: string) =>
    request<ToolRequest>("POST", `/tool-requests/${enc(id)}/reject`, { reason }),
};

export function wsUrl(token: string): string {
  const base = API_URL.replace(/^http/, "ws").replace(/\/$/, "");
  return `${base}/ws?token=${enc(token)}`;
}

// ----- formatting ----------------------------------------------------------------

export function humanize(name: string): string {
  const s = name.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Backend timestamps are UTC; some lack an offset. */
export function parseTime(iso: string | null): Date | null {
  if (!iso) return null;
  const hasZone = /([zZ]|[+-]\d\d:?\d\d)$/.test(iso);
  const d = new Date(hasZone ? iso : `${iso}Z`);
  return isNaN(d.getTime()) ? null : d;
}

export function formatTime(iso: string | null): string {
  const d = parseTime(iso);
  return d ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
}

export function formatDateTime(iso: string | null): string {
  const d = parseTime(iso);
  return d ? d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
}
