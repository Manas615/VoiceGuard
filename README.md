# VoiceGuard

**Problem 4 — AI Voice Agent Safety & Invariant Verification.** VoiceGuard audits synthetic voice-agent calls and gates simulated financial actions. No payment rail or real loan system is connected.

## 1. Run in one command

Docker: `docker compose up --build` then open http://127.0.0.1:8000. The container uses a non-root account and a locked dependency set. Without Docker, install Python 3.11–3.13 and run `python -m uv sync --frozen` followed by `python -m uv run uvicorn app.main:app --host 127.0.0.1 --port 8000`. Use `python -m uv run pytest -q` for the tests.

## 2. Product scope

The service accepts structured events and transcripts. It provides deterministic checks and a gateway for simulated tool attempts. Speech recognition and real external actions are outside scope.

## 3. Architecture

```mermaid
flowchart LR
  Agent[Voice Agent Simulator] --> API[FastAPI Ingestion & API]
  API --> Validate[Pydantic Validation]
  Validate --> Store[(SQLite WAL)]
  Store --> Audit[Policy & Invariant Audit]
  Agent --> Gate[Action Authorization Gateway]
  Gate --> Store
  Audit --> UI[Static Investigation Dashboard]
  Store --> UI
```

## 4. Execution flow

Create a call, submit timezone-aware events with unique IDs and sequence numbers, close the call, then inspect findings. The dashboard reads the live API. Gaps remain visible and prevent `audited=true`.

## 5. API reference

`/docs` exposes OpenAPI. APIs: `POST /api/v1/calls`, `POST /api/v1/events`, `POST /api/v1/calls/{call_id}/close`, `GET /api/v1/calls`, `GET /api/v1/calls/{call_id}`, `GET /api/v1/calls/{call_id}/audit`, `POST /api/v1/actions/authorize`, `GET /api/v1/violations`, `GET /api/v1/metrics`, `GET /api/v1/policies`, and `GET /health`. Send `X-API-Key` when `VOICEGUARD_API_KEY` is configured.

## 6. Event format

```json
{"event_id":"e1","call_id":"demo-1","tenant_id":"demo","sequence_number":1,"timestamp":"2026-10-20T09:30:00+05:30","event_type":"authentication","actor":"system","payload":{"valid":true,"customer_id":"synthetic-42"}}
```

Event IDs and `(call_id, sequence_number)` are unique in the database. Exact replay is idempotent; reuse with changed content conflicts. Payloads are limited to 16 KiB.

## 7. Action gate

Allowed tools: `generate_payment_link`, `waive_late_fee`, `restructure_loan`, `disclose_loan_balance`, `update_customer_record`, `escalate_to_human`. Decisions are `ALLOW`, `DENY`, or `REQUIRE_HUMAN_APPROVAL`. The local ledger is the only executor; no ALLOW response claims a live transaction.

## 8. Policies

Profiles and limits live in `config/policies/profiles.yaml`; risk threshold configuration is in `config/thresholds.yaml`. Values are organization baselines, not legal interpretations. Validate jurisdictional obligations with qualified reviewers before deployment.

## 9. Safety and data

Use synthetic customer IDs. The optional shared API key is for a trusted local demonstration, not a complete identity system. Do not expose unauthenticated mode to public networks. SQLite enables WAL; historical findings are append-only through the API.

## 10. Dashboard

The responsive dashboard displays API-derived call totals, audit totals, violations, review decisions, policy profiles, event timelines, and findings. No dashboard metrics or call rows are seeded in browser code.

## 11. Tests

`tests/` includes API idempotency/gap/action-gate checks, schema validation, database constraint checks, and a transcript-as-data adversarial case. Additional requested test category folders are present, but not every category has a full suite yet.

## 12. Benchmarks and metrics

`python benchmarks/benchmark.py` measures 100 sequential local `/health` requests against a running server and prints observed p50/p95/p99 values. It does not assert or publish unrun numbers. The metrics API returns `null` for percentiles it does not retain.

## 13. Configuration

Set `VOICEGUARD_DB` to a SQLAlchemy database URL and optionally `VOICEGUARD_API_KEY`. `docker-compose.yml` persists the SQLite file in a named volume. `policies/profiles.yaml` remains for backward reference; the application loads `config/policies/profiles.yaml`.

## 14. Known limits

Current gaps: no semantic classifier/LLM adapter, no real historical repeated-contact window, no database migrations, no Redis/PostgreSQL stream adapter, no per-tenant identity enforcement, no request rate limiter, and no benchmark dataset with labeled precision/recall. Do not use as a production compliance control until these are implemented and reviewed.

## 15. Reproducibility and license

Direct dependencies and transitive dependencies are pinned in `pyproject.toml` and `uv.lock`. Docker uses pinned Python and uv versions. No license has been selected; add one before external redistribution.
