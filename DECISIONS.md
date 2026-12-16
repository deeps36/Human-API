# Decisions

Every design choice and its reason. Rewrite any entry you could not defend in an interview in your own words.

## Phase 0 and 1

### D1. Monorepo: `backend/` and `frontend/`
One repo, one CI workflow, one `docker compose up`. The backend is a Python package (`human_api`) under `backend/src`, so tests import the installed package rather than relative paths.

### D2. The deterministic core has no I/O
`human_api.core` imports no database, web or LLM code. Everything is plain Python objects and pure functions, so every rule is unit tested in milliseconds without Postgres. The SQLAlchemy schema exists (`human_api.db.models`) but mapping between the core and the database arrives in Phase 3, when the API needs it.

### D3. "The model proposes, code disposes"
In Phase 2 the LLM will only call `Thread.propose_fact(...)`, the same entry point a human uses. It can never confirm, resolve, draft or publish. Those need a human with the right role, and the code enforces it.

### D4. Facts are versioned, never overwritten
Each change appends a `FieldVersion` (value, normalized value, proposed or agreed, reason, who, source message, supporters). The current value is the latest version. History is how conflicts are explained and audited.

### D5. Agreement rules (decided by the owner, see SPEC.md)
Implemented in `core/facts.py`, one unit test per rule in `tests/test_agreement.py`.
- First mention is only proposed.
- Agreed when: the reporter confirms in a batch summary; or the assignee or an admin confirms; or a second distinct participant states the same normalized value.
- The same person repeating themselves is not corroboration.
- Different value from another participant, before or after agreement, is a conflict.

Choices made while implementing, which the spec did not settle:
- **Self-edits apply to any sole proposer, not only the reporter.** If Lee proposed "staging" and nobody else backed it, Lee changing it to "production" is an edit, not a conflict with himself. Once a second person supports a value, it is agreed, and changes become conflicts.
- **After agreement, even the reporter's change is a conflict.** Agreed facts are never silently overwritten. The reporter can resolve their own conflict immediately, and the audit log shows it happened.
- **The batch summary is a snapshot of field to version.** If a value changed after the summary was shown, confirming the summary skips that field ("changed since the summary was shown") instead of agreeing to something the reporter never saw.
- **The reporter cannot confirm single fields.** That enforces "one batch summary, not one by one". The assignee and admins can confirm single fields, and can also confirm a batch.
- **Corroboration keeps the original citation.** The source message of an agreed fact is where the value was first stated. The corroborating message is recorded in the audit log.
- **Resolving a conflict resolves every open conflict on that field** and writes the chosen value as agreed. The resolver has seen all the competing values.
- **Normalization** is lowercase, collapsed whitespace, trimmed punctuation, plus field aliases (`prod`, `prd`, `live` → `production`). "Since this morning" versus "since 9am" are not normalized to the same time yet. Phase 2 can parse times.

### D6. Conflicts are a flag, not a thread status
A thread can be clarifying and have a conflict at the same time, so one status field cannot hold both. Open conflicts block drafting, approval and publishing at any stage, and `next_action` puts resolving them first.

### D7. Completeness and agreement are separate steps
Readiness counts proposed values to decide if the report is complete, so the system stops asking once every field has an answer. Drafting additionally requires every required field to be agreed. Between the two sits `awaiting_confirmation`, where the reporter gets one batch summary. Statuses: `clarifying → awaiting_confirmation → ready → drafted → approved → published`, plus `needs_info`.

### D8. Readiness threshold
Score = weight of present and valid fields / total weight. Invalid values score zero and are named invalid with a reason. Ready requires all required fields present, valid and agreed, and score ≥ 0.85. Required weights are set so required fields alone reach the threshold (a test enforces this), so optional fields add detail but never block. The threshold only starts to matter if someone changes the weights. Rules live in `core/readiness_rules.yaml` and are validated on load.

### D9. Clarification limit (decided by the owner, see SPEC.md)
Implemented in `core/thread.py`, tests in `tests/test_clarification.py`. Choices made while implementing:
- **The system waits for a reply before the next round.** After asking, `awaiting_answer` is set, so round 3 is not followed straight away by `needs_info` before anyone could answer. Any participant's reply clears it, even a reply with no usable facts. That still uses up the round.
- The needs-info summary names invalid fields as well as missing ones.
- **"Draft anyway" is only offered in `needs_info`.** Conflicts still block it, because a draft built on disputed facts would be wrong, not just incomplete.
- Rejecting an incomplete draft returns the thread to `needs_info`, and rejecting a complete one returns it to `ready`. The clarification counter is untouched either way.

### D10. Who approves
Only the reporter or an admin approves, edits or rejects a draft (spec: "the reporter approves"). The assignee can draft anyway, but not approve their own ticket.

### D11. `next_action` is a pure function
`core/workflow.py` returns what should happen next from thread state alone: ask, wait, enter needs info, resolve conflicts, request confirmation, draft, await approval, publish. Edges are deterministic. In Phase 5, LangGraph wraps this function instead of re-implementing it, so Phase 1 is not thrown away.

### D12. Priority suggestion is rule-based
Production incident in production → P1, other incidents → P2, bug in production → P2, other bugs → P3, features → P4. Each has a stated reason. An LLM can suggest later, but the rule-based baseline is what evaluation compares against.

### D13. Jira behind an interface
`TicketGateway.create_issue(draft) -> key`. `adapters/jira_fake.py` is the in-memory version for demos and tests. The real Jira REST adapter implements the same method.

### D14. Deferred tables
`embeddings` waits for Phase 4 (needs the pgvector column type) and `eval_runs` / `eval_cases` for Phase 7. `issue_fields`, `conflicts` and `ticket_drafts` use integer primary keys, plus a per-thread `local_id` (`c1`, `d1`) that matches the core.

### D15. Project name
Kept as `human_api` for now. Open question: if "Human API" was a former employer's product name, rename before the repo is shared widely.

## Phase 2: LLM extraction

### D16. Evidence quotes, verified in code
The extractor returns `{name, value, evidence}` per field. `evidence` must be a verbatim quote from the message (case and whitespace ignored). Code rejects any field whose quote is not in the message, any field that does not belong to the thread's issue type, empty values, and duplicates. This is the concrete meaning of "citations verified in code" for extraction: it catches invented facts, and it cannot be argued with.

### D17. Structured outputs, then validation anyway
Claude is called with `output_config.format` (JSON schema, `additionalProperties: false`), so the shape is constrained by the API. Pydantic still validates every response, because the provider interface must also work for providers without constrained decoding, and because semantic checks (D16) are beyond any schema.

### D18. Bounded retries with feedback
On a schema error or any rejected field, the extractor retries up to `extraction_max_attempts` (default 3), appending the rejection reasons to the prompt. After the last attempt it keeps only the verified fields from the best attempt. It never loops forever and never accepts an unverified field.

### D19. Provider interface, Claude first
`LLMProvider.complete_json(system, prompt, schema)` is the whole contract. `ClaudeProvider` uses the official `anthropic` SDK with model `claude-opus-5-5`, effort configurable (default `medium`). It opts in to server-side refusal fallbacks (`fallbacks: "default"`), and it treats `stop_reason` of `refusal` or `max_tokens` as provider errors. An OpenAI or Gemini adapter is one more class with the same method. No other provider ships yet, because none can be tested here.

### D20. A deterministic heuristic extractor
Regex-based, no network, no cost. It serves three purposes: the default when no API key is configured, the fallback when the LLM provider fails (`FallbackExtractor`), and the baseline the LLM must beat on the golden set. Its output goes through the same validator.

### D21. Clarifying questions are templates, not LLM text
Questions come from per-field templates, grouped in one message, with the round number and any invalid answer named. They are deterministic, testable and never ask for something that is already known. An LLM could rephrase them later, but it is not needed for correctness.

### D22. The unknown issue type defaults to bug_report
If the first message does not reveal the type, the thread starts as a bug report, the least urgent type with the most generic fields, and the reporter or assignee can change it.

### D23. Intake is a loop of plain steps
`IntakeService` runs extract, then propose facts, then announce new conflicts, then perform system actions from `next_action` (ask, enter needs info, request confirmation, draft) until the thread waits on a human. A reply of "confirm" from the reporter, assignee or admin confirms the last summary shown (the stored snapshot), so the stale-summary protection of D5 applies in chat too.

## Phase 3: persistence, API, real time

### D24. Normalized tables, rebuilt into the aggregate
The core keeps its in-memory `Thread`. `db/repository.py` saves it to the spec's tables (field versions and audit events are insert-only; conflicts and drafts are upserted by their per-thread id) and rebuilds it with `Thread.restore`, which sets state without re-running creation side effects. A test reloads a thread from the tables and checks facts, rounds and audit are identical. Added tables: `thread_participants`. Added columns: message `kind`/`data` for bot messages, thread `pending_summary`.

### D25. One transaction and one lock per change
`ThreadService` loads the thread, applies the change through the core, runs `intake.advance` for any system follow-up, saves, and commits, all under a per-thread lock. Two people posting at once are serialized, so neither overwrites the other's facts. A single-process lock is enough for the demo. Several API processes would need a row lock (`SELECT ... FOR UPDATE`) instead.

### D26. Schema by `create_all`, not migrations yet
Tables are created at startup. Alembic migrations come in when there is a deployed database whose data must survive schema changes.

### D27. Demo sign-in without passwords
`POST /auth/login {user_id}` returns a signed JWT (HS256, configurable secret and lifetime) for a seeded, invented user. Everything else requires the token, and the WebSocket takes it as a query parameter. Real deployments would use SSO, with identity coming from Slack or Teams. Inventing a password system adds nothing to what the project demonstrates.

### D28. WebSocket sends "something changed", not data
The server pushes `{type, thread_id}` and clients refetch the thread over REST. There is one source of truth for the thread's shape, no diffing, and missed events heal on the next fetch.

### D29. Approval publishes immediately
Approving a draft is the human gate, and publishing to the ticket gateway follows in the same transaction. A separate "publish" button would be a second approval with no new information.

### D30. Anyone can join a thread by posting
Posting adds the author as a participant. Their facts are proposals like anyone else's (D5), so joining grants no authority. Only reporter, assignee and admin can confirm, resolve or approve.

## Phase 4: duplicate detection and retrieval

### D31. Three signals, one explainable score
`score = 0.5 semantic + 0.2 keyword + 0.3 fields`. Semantic is embedding cosine. Keyword is the share of the new report's terms found in the candidate. Fields means the same service (identity tokens, ignoring generic words like "api") and the same environment, counted only when both threads state them. Without comparable fields the weights renormalize, and different issue types are penalized (x0.7). Every suggestion carries its three signals, so a reviewer can see why it fired.

### D32. Rank by fusion, decide by score
Retrieval ranks candidates by reciprocal rank fusion of BM25 and cosine (robust to different score scales). The duplicate decision uses the absolute combined score against two thresholds: `strong` (firm wording) and `possible` (offered). Below `possible` the report is new. The reporter always confirms before the thread is redirected. The thresholds are configuration and are tuned on the golden set's tuning split (Phase 7).

### D33. A local, deterministic embedder by default
`HashingEmbedder` hashes stemmed words, word bigrams and character trigrams into 512 dimensions. It is free, offline and reproducible, so CI and evaluation runs are stable. It is weaker on synonyms than a learned model, and the published duplicate metrics say so. A hosted embedding model is one class with the same `embed` method.

### D34. Two index backends with one interface
`HybridIndex` (in-process BM25 plus cosine) is the default and is rebuilt from the database at startup. `PgVectorIndex` stores vectors in a pgvector column and uses a generated `tsvector` for full-text search, with the same fusion done in SQL. Select it with `HUMAN_API_RETRIEVAL_BACKEND=pgvector`. Its test runs only when `HUMAN_API_TEST_PG_URL` is set. It has not been run in this environment (no Docker daemon was available), and that is stated rather than hidden.

### D35. Duplicates are checked while clarifying, once per candidate
The check runs after every change while the thread is pre-draft and not yet a duplicate, so a report that becomes clearer can match later. Each candidate is suggested at most once (`duplicates_seen`), and dismissing keeps them out.

### D36. Confirming a duplicate closes the report, it does not merge it
The duplicate thread moves to `duplicate`, refuses new facts (409, "post there instead"), and gets a cited summary of the canonical thread. The reporter joins the canonical thread, which gets a note. No ticket is created. Facts are not merged automatically, because merging would bypass the agreement rules. The reporter adds anything new in the canonical thread, where normal conflict detection applies.

### D37. Summaries are extractive, so they are always grounded
The late-joiner and duplicate summary lists the thread's stored facts, each with the message it came from and that message's text as the citation. Nothing is generated, so nothing can be invented. An LLM-written prose summary could be layered on later, with its citations checked the same way as D16.

### D38. Seeded past threads
Fourteen invented past threads (10 published, 4 resolved) are seeded at startup (`HUMAN_API_SEED_DEMO_THREADS`), so duplicate detection has something to find in the demo. They go through the real core path: facts proposed, confirmed, drafted, approved and published.

## Phase 5: LangGraph orchestration

### D39. The graph routes, the core decides
The intake graph (`orchestration/graph.py`) has the nodes confirm_check, extract, conflict_check, score_readiness, clarify, needs_info, request_confirmation and draft_ticket. Every conditional edge is a pure function of state: `score_readiness` calls the same `next_action` as the plain loop. No edge is chosen by a model. The nodes reuse IntakeService's steps, so the two orchestrators cannot drift. Every intake test and the HTTP demo flow run against both (`orchestrator=loop|langgraph`). Each run records a node trace (`last_trace`), so a test can check which path a message took.

### D40. Live objects go through config, not state
The Thread aggregate and the extraction outcome are passed in `config["configurable"]["turn"]`, not graph state, so nothing unserialisable is checkpointed. The intake graph has no checkpointer: the database is the source of truth for threads, and one run is one message.

### D41. Approval is a durable interrupt
Each draft starts an approval run that stops at `interrupt()` in `await_approval`. It is checkpointed with `SqliteSaver` to `HUMAN_API_CHECKPOINT_PATH`. Approve and reject resume it with `Command(resume=decision)`. A refused decision (the wrong person, an open conflict) records the error and loops back to waiting, and the API still returns 403 or 409. Tests restart the whole app on the same files and approve a draft created before the restart. Honest note: the thread's DRAFTED state was already durable in the database. What the graph adds is an explicit, inspectable record of "waiting for a human" per draft, and one place for later steps such as escalation timers.

### D42. Duplicate detection stays a service hook
Duplicate checks run as a ThreadService `after_change` hook, not a graph node, because they must also run after non-message changes (assign, resolve). Putting them in the intake graph would cover only messages.

### D43. API polish after the UI review
Every timestamp the API returns carries a UTC offset. Thread summaries carry created_at and updated_at, and updated_at changes on every save. A fact settled by resolving a conflict cites a source message, so draft citations are never null. "Draft anyway" posts a draft message naming the missing fields. Incomplete drafts fall back to the thread title for their summary. Duplicate summaries keep structured citations without inline markers. Dismissed suggestions are flagged, and conflicts name who stated the existing value (`existing_by`).

### D44. Open question: does a bystander's reply use up a clarification round?
Following D9, any participant's new fact clears "awaiting answer" and counts as the reply. So a bystander who only contradicts a fact uses up a round, and the reporter gets the next round as soon as the conflict is resolved. This matches the decided clarification rule, which does not say whose reply counts, so it is unchanged. Alternatives, if the product owner prefers: count only reporter or assignee replies, count only replies that supply an asked field, or ignore replies whose only effect is a conflict.

## Phase 6: MCP tool layer

### D45. Writes over MCP are requests, approved in the web app
`human_api.mcp` exposes `search_threads`, `get_thread_summary`, `get_request_status` (read) and `add_thread_comment`, `create_jira_draft`, `publish_jira_ticket` (write) on an mcp 2.x `MCPServer`. Read tools run at once. A write tool checks permissions immediately (the caller must be a participant, and the target must be in a valid state), then stores a pending row in `tool_requests`. A person approves or rejects it on the Agent requests page (`/tool-requests` REST). Then the write runs through the normal ThreadService path, with the approver as the acting user for drafting and publishing, so the core's own rules apply: only the reporter or an admin can publish. No MCP tool approves anything, so an agent cannot approve its own writes. MCP elicitation was not used for approval, because the human at the MCP client is not necessarily the person entitled to approve.

### D46. Identity and audit
The server acts for one user, given by a Human API JWT in `HUMAN_API_MCP_TOKEN`. Every tool call, including refused ones, is written to the audit log as `mcp.<tool>` with its arguments and outcome. Decisions are logged as `mcp.request.executed|rejected`. MCP audit rows use the target `mcp`, kept apart from thread-targeted rows, which are versioned per thread.

### D47. Separate process, shared database
The stdio server is its own process sharing the backend database. It rebuilds the in-process retrieval index before each search, so it sees threads the web app created. Approved writes execute in the web app process, which owns the Jira adapter, the WebSocket broadcaster and the approval graph. Tested in process with the MCP `Client`, and end to end with `examples/mcp_demo.py` launching the stdio server as a subprocess.

## Phase 7: evaluation

### D48. The eval replays cases through the real app
`python -m human_api.evals` runs every golden case through ThreadService in an in-memory app seeded with the invented past threads. That is the same path the API uses, including the LangGraph intake and the duplicate hook. Each case's own thread leaves the retrieval index afterwards, so cases cannot match each other. Field values are scored with normalised containment or token overlap, because golden values keep the reporter's wording.

### D49. Thresholds are tuned on one split and reported on the other
Cases alternate between a tuning split and a test split within each category. The duplicate `possible` threshold is chosen by F1 on the tuning split; duplicate precision and recall are reported on the test split only. The tuned value (0.45) replaced the hand-set 0.40. The test split holds only 9 duplicate or near-duplicate cases, so these figures are coarse.

### D50. The heuristic baseline was not tuned on the golden set
The regex extractor's misses are left in the numbers, for example production incidents classified as bugs and missing user impact. Fixing them by reading the golden cases would turn the test set into training data. The Claude extractor is measured with `--extractor claude` when an API key is available. No such run has been made here, and no figure for it is claimed.

### D51. CI gate and dashboard
`evals/floors.json` holds floors (and ceilings for `_ms` and `_usd`) a little below the measured baseline. CI fails if a change drops below them. Runs are stored in `eval_runs` and `eval_cases`, served by `GET /evals/runs`, and the committed `evals/results/latest.json` is imported on a fresh database, so the dashboard shows a measured run right after cloning.
