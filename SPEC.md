# Human API v2: Build Specification for Claude Code

## How to use this document
Give this whole document to Claude Code at the start of the project, in the repo root, as `SPEC.md`. Then work phase by phase. Do not ask it to build everything in one shot. Each phase below has acceptance criteria and a suggested prompt. Review and run the tests after every phase before moving on. Keep a `DECISIONS.md` where every design choice and its reason is recorded, because those decisions are what interviews will probe.

## Clean-room rule
This is a clean-room rebuild of a concept the owner designed previously. No code, data, prompts, schemas, or confidential details from any employer may be used. Everything is written fresh from this specification. Seed data must be invented.

## Product idea in one paragraph
Engineering teams lose hours to vague issue reports in Slack and Teams. A manager writes "payment issue is failing" and the team spends ten messages extracting the environment, start time, impact, and owner. Human API sits in the chat, asks the missing questions until the report is complete enough to act on, recognises when a new message duplicates an ongoing discussion and routes the person to the canonical thread, detects conflicts when two people describe the same issue differently, and finally drafts a Jira ticket with assignee and reporter set, which a human approves before it is published. The LLM proposes structured fields. Deterministic code validates them, scores readiness, detects conflicts, and decides every state transition. The model proposes, code disposes.

## Why this project, market context
Similar products exist and validate the problem: Jitterbit Support Ticket Agent and Workativ do chat-based intake with duplicate checks for IT helpdesk, Atlassian Rovo creates Jira items from Slack and Teams and flags duplicates, Linear Asks collects missing details and flags duplicates in triage, incident.io runs incident response in chat. None of them centre on engineering issue quality. Human API differentiates on:
1. An explainable readiness score per issue type, with missing pieces named.
2. Multi-user agreement and conflict detection, so agreed facts are versioned and cannot be silently overwritten.
3. One canonical thread for duplicate reports, with cited summaries for late joiners.
4. Deterministic verification around the LLM, with schema validation and citation checks in code.
5. Published evaluation metrics from a golden dataset, gated in CI.
6. A vendor-neutral MCP tool layer with human approval on writes.

## Users and core flow
Users: a reporter (manager, QA, support, another engineer), an assignee (the engineer named in the report), and bystanders who may report the same issue again.

Core flow:
1. Reporter posts a vague message, for example "payment issue is failing".
2. The system extracts structured fields with an LLM: issue type, service, environment, since when, impact, assignee, steps to reproduce, expected versus actual.
3. Deterministic readiness scoring checks the fields against the rules for that issue type and names what is missing.
4. The system asks clarifying questions, only for missing fields, grouped in one message where possible, maximum three rounds. It accepts partial answers and never loops forever.
5. Meanwhile, duplicate detection compares the report against open canonical threads and recent resolved ones, using embeddings plus field matching. If a likely duplicate exists, the reporter is asked to confirm. On confirmation, they join the canonical thread and get a cited summary. No new ticket is created.
6. If another participant adds facts that conflict with agreed facts, for example production versus staging, or since morning versus since yesterday, the conflict is surfaced explicitly and must be resolved by a human. Agreed facts are versioned, never silently overwritten.
7. When readiness passes the threshold and no unresolved conflicts remain, the system drafts a Jira ticket: summary, description built from agreed facts with citations to source messages, assignee, reporter, priority suggestion with reasoning, labels.
8. The reporter approves, edits, or rejects the draft. Only approval publishes the ticket, through the MCP tool layer, with an audit log entry.
9. Late joiners and duplicate reporters receive a summary grounded in the thread, with citations.

## MVP scope
Build this, nothing more, first:
- Our own chat-style web UI that simulates a team channel with multiple users. No real Slack app in the MVP.
- Readiness engine with rules for three issue types: production incident, bug report, feature request.
- Clarification loop with a three-round limit.
- Duplicate detection over seeded past threads and live threads.
- Conflict detection on agreed facts.
- Draft Jira ticket with approval. Jira itself is behind an adapter: a fake in-memory Jira for the demo, real Jira REST API behind the same interface.
- Evaluation harness with a golden dataset and a dashboard page showing metrics.
- Audit log view.

Explicitly out of scope for the MVP: on-call paging, status pages, IT helpdesk automation such as password resets, auto-fixing code, real Slack or Teams apps, supporting every ticketing tool. Slack, Teams, and Linear come later through the same adapter interfaces.

## Recommended stack
- Backend: Python 3.12, FastAPI, Pydantic v2 for schemas, SQLAlchemy, PostgreSQL with pgvector, Redis for queues and caching if needed.
- Orchestration: LangGraph state machine with checkpointed state. Nodes: extract, score readiness, clarify, dedupe check, conflict check, draft ticket, await approval, publish. Edges are deterministic functions of state, not LLM choices.
- LLM access: one provider interface with adapters, so Gemini, OpenAI, or Claude can be swapped by configuration. Structured outputs only, validated against Pydantic schemas, with bounded retries on validation failure.
- Retrieval: pgvector embeddings plus PostgreSQL full-text search, hybrid ranking, optional reranker. Every retrieved claim carries a citation to a message or document chunk, verified in code.
- MCP server: typed tools such as `search_threads`, `get_thread_summary`, `create_jira_draft`, `publish_jira_ticket`, `add_thread_comment`. Write tools require human approval and check permissions. Every call is audit logged.
- Frontend: React with TypeScript, Vite, a clean chat UI, a readiness panel showing score and missing fields, a conflict banner, a draft ticket card with approve and edit, and an evaluations page.
- Auth: JWT, role-based permissions (reporter, assignee, admin), seeded demo users.
- Infra: Docker Compose for local development, GitHub Actions CI running tests and the evaluation gate, deployment on AWS later (ECS or a single EC2 with Docker is fine for a demo).

## Data model, starting point
- `users`: id, name, email, role.
- `threads`: id, title, status (clarifying, ready, conflict, drafted, published, duplicate, resolved), canonical_thread_id for duplicates, created_by, created_at.
- `messages`: id, thread_id, author_id, body, created_at. System messages are marked as such.
- `issue_fields`: thread_id, field name, value, source message id, confidence, version, agreed boolean, updated_by, updated_at. Versioning is how conflicts and agreement are represented.
- `conflicts`: id, thread_id, field name, existing value and source, proposed value and source, status, resolved_by, resolution.
- `ticket_drafts`: id, thread_id, summary, description, assignee_id, reporter_id, priority, labels, status (draft, approved, published, rejected), jira_key once published.
- `audit_log`: id, actor, action, target, details JSON, created_at.
- `embeddings`: thread_id or message_id, vector, model name.
- `eval_runs` and `eval_cases`: dataset version, per-case results, aggregate metrics, git commit, timestamp.

## Readiness rules, starting point
Production incident requires: service, environment, since when, user impact, assignee or owning team. Bug report requires: service or feature, environment, steps to reproduce, expected, actual. Feature request requires: problem statement, who it helps, desired outcome. Each field has a weight. The score is the weighted fraction present and valid, with invalid values scoring zero and being named as invalid, not just missing. Threshold to draft: 0.85 with all required fields present. These rules live in configuration, are unit tested, and the UI shows exactly which fields are missing and why the score is what it is.

## Agreement rules (decided)
- A first mention of a value is only proposed, never agreed on its own.
- A value becomes agreed when:
  - the reporter confirms it, with fields confirmed in one batch summary, not one by one; or
  - the assignee or an admin confirms it; or
  - a second distinct participant independently states the same normalized value. The same person repeating themselves does not count as corroboration.
- The reporter correcting their own proposed value before agreement is an edit that writes a new version, not a conflict.
- A different value from another participant, before or after agreement, creates a conflict, blocks drafting, and is resolved by the reporter, assignee, or admin.

## Clarification limit (decided)
- After three clarification rounds with required fields still missing, stop asking, move the thread to a `needs_info` state, post one summary naming the missing fields, and notify the reporter and assignee.
- Do not draft a ticket automatically and do not discard the thread.
- Late answers are accepted at any time and readiness is recomputed, so a completed thread proceeds normally.
- A reporter, assignee, or admin may explicitly choose "draft anyway", creating a draft clearly flagged incomplete with the missing fields listed. Publishing still needs normal approval.
- The clarification counter resets only when a human explicitly reopens clarification.

## Duplicate detection
Two signals combined: embedding similarity between the new report and open or recently resolved canonical threads, and structured field overlap (same service, same environment, overlapping time window). Above a high threshold, suggest the duplicate strongly. In a middle band, ask the reporter to confirm. Below it, treat as new. The reporter always confirms before being redirected. Thresholds are tuned on the golden dataset, and precision and recall are reported, not guessed.

## Conflict detection
When a new extracted field value disagrees with an agreed value for the same field, do not overwrite. Create a conflict record, show both values with their source messages, and ask a human to pick or correct. Resolution writes a new version of the field and keeps the history. Unresolved conflicts block ticket drafting.

## Evaluation plan
Golden dataset: at least 60 invented cases covering vague reports, complete reports, duplicates phrased differently, near-duplicates that are actually different issues, conflicting facts, and reports in informal English. Each case labels expected fields, expected missing fields, duplicate target if any, and conflicts if any.
Metrics: field extraction accuracy, missing-field detection accuracy, clarification rounds to readiness, duplicate precision and recall, conflict detection precision and recall, ticket field accuracy, end-to-end latency, and cost per thread. Run in CI on every push, fail the build if a metric drops below its floor, and show trends on the dashboard. Only measured numbers may go on the resume.

## Build phases
Phase 0, repo and skeleton: monorepo layout, Docker Compose with PostgreSQL and pgvector, FastAPI app with health check, React app shell, CI running lint and tests. Acceptance: one command starts everything, CI is green.
Phase 1, deterministic core, no LLM: data model, readiness engine, field versioning, conflict detection, state machine as plain Python, full unit tests. Acceptance: the payment example works with hand-entered fields, conflicts block drafting, tests cover every rule.
Phase 2, LLM extraction: provider interface, structured extraction with schema validation and bounded retries, clarification question generation from missing fields. Acceptance: vague messages become structured fields, invalid model output is rejected and retried, extraction accuracy measured on the golden set.
Phase 3, chat UI: multi-user channel simulation, readiness panel, clarification flow, conflict banner, draft ticket card with approval, audit log view. Acceptance: the full demo flow runs in the browser with seeded users.
Phase 4, duplicate detection and retrieval: embeddings, hybrid search over threads, duplicate suggestion with confirmation, cited summaries for late joiners. Acceptance: duplicate precision and recall reported on the golden set.
Phase 5, LangGraph orchestration: rebuild the flow as an explicit graph with checkpointing, human-in-the-loop approval node, resumable threads. Acceptance: a thread can pause for approval and resume after a server restart.
Phase 6, MCP server: typed tools, permission checks, approval on writes, audit logging, a small client demo. Acceptance: an external MCP client can search threads and, with approval, publish a ticket.
Phase 7, evaluations and polish: golden dataset complete, CI gate, dashboard, README with architecture diagram and measured results, two-minute demo video script, deployment. Acceptance: a stranger can clone, run, and reproduce the metrics.

## Suggested first prompt to Claude Code
"Read SPEC.md fully. We are building Human API v2 phase by phase. Start with Phase 0 and Phase 1 only. Before writing code, propose the repo layout and the data model, and list any questions. Then implement, with unit tests for the readiness engine, field versioning, and conflict detection. Use Python, FastAPI, Pydantic, SQLAlchemy, PostgreSQL with pgvector, React with TypeScript. No LLM calls yet. Record every design decision in DECISIONS.md. Stop after Phase 1 and summarise what was built and how to run the tests."

## Working rules for the owner
- One phase at a time. Run the tests yourself. Read the diff before accepting.
- Make Claude Code explain any decision you could not defend in an interview, and write the explanation into DECISIONS.md in your own words.
- Commit after every phase with a clear message. The commit history is part of the portfolio.
- Never paste employer code, data, or credentials into the repo or the chat. API keys live in a local `.env` file that is gitignored.
- Resume bullets and metrics only after they are built and measured.
