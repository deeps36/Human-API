# Human API

Turns vague issue reports in team chat into complete, agreed, human-approved tickets. The LLM proposes structured fields; deterministic code validates them, scores readiness, detects conflicts, and decides every state transition.

- [SPEC.md](SPEC.md): what is being built, phase by phase
- [DECISIONS.md](DECISIONS.md): every design choice and why

## Status
- Phase 0, skeleton: done (FastAPI, React, Docker Compose, CI)
- Phase 1, deterministic core: done (readiness, versioned facts, agreement, conflicts, clarification limit, drafts, audit log)

## Run everything
```
docker compose up --build
```
Backend on http://localhost:8000/health, frontend on http://localhost:5173, Postgres with pgvector on port 5432.

## Backend without Docker
```
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows; use source .venv/bin/activate elsewhere
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
uvicorn human_api.main:app --reload
```

## Frontend without Docker
```
cd frontend
npm install
npm run dev
```

## Layout
```
backend/src/human_api/
  core/          deterministic rules, no I/O
    facts.py         versioned facts, agreement, conflicts
    readiness.py     explainable scoring; rules in readiness_rules.yaml
    thread.py        thread state, permissions, clarification limit, drafts, audit
    workflow.py      next_action(thread): pure decision function
    drafting.py      ticket draft with citations
  adapters/      Jira (in-memory fake for now)
  db/            SQLAlchemy schema
backend/tests/   one test file per rule area; test_payment_flow.py is the end-to-end example
frontend/        React + TypeScript + Vite
```
