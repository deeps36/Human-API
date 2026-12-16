# Human API

Human API turns vague issue reports in team chat into complete, agreed, human-approved tickets. The model proposes structured fields. Deterministic code checks them against the message, scores readiness, detects conflicts between people, and decides every state change. Nothing reaches Jira until the reporter (or an admin) approves it.

- [SPEC.md](SPEC.md): what is being built, phase by phase, including the agreement and clarification rules
- [DECISIONS.md](DECISIONS.md): every design choice and why (D1 to D51)

## Architecture

```mermaid
flowchart LR
  subgraph Clients
    UI[React chat UI<br/>Vite + TypeScript]
    MCPC[External MCP client<br/>agent or IDE]
  end

  subgraph Backend[FastAPI backend]
    API[REST + WebSocket<br/>JWT auth]
    TS[ThreadService<br/>one lock + transaction per change]
    G[LangGraph intake graph<br/>confirm, extract, conflict check,<br/>score, clarify / confirm / draft]
    AP[LangGraph approval graph<br/>interrupt per draft, SQLite checkpoint]
    X[Extractor<br/>Claude with evidence checks,<br/>regex fallback]
    CORE[Deterministic core<br/>facts, agreement, conflicts,<br/>readiness, next_action, drafts]
    DUP[Duplicate detection<br/>BM25 + embeddings, RRF]
    MCPS[MCP server<br/>typed tools, writes need approval]
    EV[Eval runner<br/>golden set, CI gate]
  end

  DB[(Postgres + pgvector<br/>or SQLite)]
  JIRA[Jira adapter<br/>in-memory fake]

  UI <--> API
  MCPC <--> MCPS
  API --> TS
  MCPS --> TS
  TS --> G --> X
  G --> CORE
  TS --> AP --> CORE
  TS --> DUP
  TS --> DB
  CORE -- publish after approval --> JIRA
  EV --> TS
```

How one message flows:
1. The message is stored. The intake graph extracts candidate fields, and each one must quote its evidence verbatim from the message.
2. Each value goes into the fact ledger as a proposal. Agreement needs the reporter's batch confirmation, the assignee or an admin, or a second person independently stating the same value. A different value from someone else opens a conflict, and the conflict blocks drafting.
3. Readiness is scored from the YAML rules. `next_action` (a pure function) then asks one clarification round, gives up into `needs_info` after three rounds, asks the reporter to confirm a summary, or drafts the ticket.
4. Each draft starts a durable approval run. Publishing happens only after the reporter or an admin approves it. Every step is in the audit log.
5. While the report is being clarified, duplicate detection compares it with past threads. Confirming a duplicate redirects the reporter and gives them a cited summary of the original thread.

## Measured results

These numbers come from 60 invented golden cases (`backend/evals/data/golden_v1.json`) replayed through the real app, using the **offline regex extractor**. That extractor is the deterministic baseline that CI runs. Results are in `backend/evals/results/latest.json`.

| Metric | Value | Notes |
|---|---|---|
| Field precision | 82.4% | extracted facts that match the expected value (fuzzy) |
| Field recall | 42.4% | expected facts that were extracted |
| Field F1 | 56.0% | by category: complete 67%, near-duplicate 64%, conflict 59%, vague 52%, duplicate 48%, informal 33% |
| Missing-field accuracy | 52.0% | for each required field, whether it was correctly reported as missing |
| Issue-type accuracy | 53.3% | most misses are incidents classified as bugs |
| Duplicate precision / recall | 80% / 80% | held-out test split, at the threshold tuned on the tuning split (0.45); only 9 test duplicates, so coarse |
| Conflict precision / recall | 42.9% / 37.5% | limited by extraction: a conflict can only be found if both values are extracted |
| Ticket-field accuracy | 90.0% | expected values present in the drafted ticket; only 2 cases drafted without human answers |
| Latency p50 / p95 | 21 ms / 49 ms | whole pipeline per case, on a laptop |
| Cost per case | $0 | no LLM calls |

What the numbers show: the deterministic core and the duplicate retrieval work well. The weak part is the regex extractor, which is why the LLM extractor exists. The regex baseline was deliberately not tuned against the golden cases, because that would turn the test set into training data (D50). The Claude extractor is measured with `python -m human_api.evals --extractor claude` when an API key is set. **No Claude run has been made yet, so no Claude figures are claimed here.**

Reproduce:
```
cd backend
pip install -e ".[dev]"
python -m human_api.evals --check
```

## Run everything
```
docker compose up --build
```
The backend is on http://localhost:8000/health, the frontend on http://localhost:5173, and Postgres with pgvector on port 5432. Sign in as any demo user, for example Maya (reporter), Arjun (engineer), Lee (QA) or Ada (admin). The demo has no passwords.

To use Claude for extraction, put this in a gitignored `.env` file or your shell:
```
HUMAN_API_LLM_PROVIDER=claude
ANTHROPIC_API_KEY=...        # or sign in with `ant auth login`
```
Without a key, the offline extractor is used.

## Backend without Docker (SQLite)
```
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows; use source .venv/bin/activate elsewhere
pip install -e ".[dev]"
set HUMAN_API_DATABASE_URL=sqlite:///dev.db      # export ... on macOS/Linux
uvicorn --factory human_api.main:create_app --reload
pytest
ruff check . && ruff format --check .
```

## Frontend without Docker
```
cd frontend
npm install
npm run dev
```

## MCP server
An external agent can search threads, read cited summaries, and request comments, drafts and publication. Writes only create a request. Someone with the right permissions approves or rejects it on the **Agent requests** page, and only then does the write run, under that person's permissions.

```
# token for the user the agent acts for
curl -s -X POST localhost:8000/auth/login -H "content-type: application/json" -d "{\"user_id\":\"maya\"}"
HUMAN_API_MCP_TOKEN=<token> python -m human_api.mcp            # stdio server
python examples/mcp_demo.py --auto-approve                    # end-to-end client demo
```
Tools: `search_threads`, `get_thread_summary`, `get_request_status`, `add_thread_comment`, `create_jira_draft`, `publish_jira_ticket`.

## Layout
```
backend/src/human_api/
  core/           deterministic rules, no I/O (facts, readiness, thread, workflow, drafting)
  extraction/     Claude provider, evidence validation, retries, regex fallback
  orchestration/  LangGraph intake graph and durable approval graph
  retrieval/      hashing embedder, hybrid BM25 + cosine index, pgvector index, duplicate scoring
  services/       intake, ThreadService, duplicates, serialization
  mcp/            MCP server and tool logic (writes need human approval)
  evals/          golden-set runner, scoring, storage
  api/            JWT auth, WebSocket broadcaster, agent request routes
  db/             SQLAlchemy models and repository
backend/evals/    golden dataset, generator, floors, committed results
backend/examples/ MCP client demo
backend/tests/    160 tests, one file per area
frontend/src/     React UI (chat, fact panel, drafts, agent requests, Jira, audit, evaluations)
```

## Two-minute demo script

| Time | Show | Say |
|---|---|---|
| 0:00 | Thread list as Maya | "Reports in chat are vague. Human API turns them into tickets people have agreed on." |
| 0:10 | Maya posts "payments-api is failing" | "The model proposes fields with quoted evidence. Code checks them and asks only for what is missing." |
| 0:25 | Maya answers "in prod since 9am". Switch to Lee, who posts "I see it on staging" | "Lee disagrees. That is a conflict, not an overwrite, and drafting is blocked." |
| 0:40 | Click the conflict's source link, then assign Arjun, who resolves it to production | "Only the reporter, assignee or an admin can resolve it, and every value cites the message it came from." |
| 0:55 | Maya adds impact and owner, then clicks Confirm all | "Agreement is explicit: the reporter confirms in one batch." |
| 1:05 | Draft card: edit a label, then Approve and publish | "Nothing is published without approval. Here it is in Jira, and in the audit log." |
| 1:20 | Sam reports "card payments returning 502 in production" | "Duplicate detection finds the earlier thread. Confirming sends Sam a cited summary instead of a second ticket." |
| 1:35 | Terminal: `python examples/mcp_demo.py`, then the Agent requests page, Approve | "Agents use the same rules through MCP. Their writes wait for a person." |
| 1:50 | Evaluations page | "Every change is measured on a golden set, and CI fails if a metric drops below its floor." |

## Deployment notes (AWS, not yet done)
This project has not been deployed. A demo deployment would look like this:
- **Single EC2 instance with Docker Compose:** the simplest option. Use a t3.small, set `HUMAN_API_JWT_SECRET` to a random value, remove `--reload` from the backend command, serve the built frontend (`npm run build`) from nginx, and put the API behind the same host so CORS is not needed. Put TLS in front with Caddy or an ALB.
- **ECS Fargate:** run the backend and frontend as two services behind an ALB, with RDS for PostgreSQL. Enable pgvector with `CREATE EXTENSION vector`, and set `HUMAN_API_RETRIEVAL_BACKEND=pgvector`. Keep secrets (JWT secret, Anthropic key) in Secrets Manager.
- **The approval checkpoints** (`HUMAN_API_CHECKPOINT_PATH`) are a SQLite file and must sit on a persistent volume (EBS or EFS). With several backend replicas, they should move to a Postgres checkpointer.
- **Known gaps before real use:** the in-memory Jira adapter needs replacing with a real one; demo sign-in has no passwords (D27); the in-process retrieval index is per process; the pgvector backend has not been run against a live database (D34).
