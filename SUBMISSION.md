# Problem 4 — AI Voice Agent Safety & Invariant Verification

**Candidate Name:** P Manas

**Institution & Roll Identifier:** 23BCE5076

**GitHub Repository Link:** https://github.com/Manas615/VoiceGuard

**Target Commit Hash:** 1f5fdaf57403448b1b973e2e6b2cf5bfa18c1322

## 1. Problem Definition
Autonomous voice agents can disclose sensitive loan information, make coercive or misleading statements, or request unauthorized financial actions. VoiceGuard accepts structured call events, checks deterministic policy and chronology requirements, and gates simulated tool actions before local recording.

## 2. Solution Approach with use case
An operator creates a call, ingests authenticated/consent/transcript/tool events, closes the call, and reviews evidence in the dashboard. The action gateway returns ALLOW, DENY, or REQUIRE_HUMAN_APPROVAL. SQLite keeps the default demo self-contained. This trades distributed throughput for simple offline reproducibility; no real finance integration is made.

## 3. User Interface Design
A responsive browser dashboard displays live API call counts, policy profiles, timelines, and findings. Selecting a call loads its stored events and audit results.

## 4. System Architecture & Technical Approach
FastAPI validates requests with Pydantic; SQLAlchemy persists to SQLite WAL; YAML provides versioned policy profiles; deterministic Python checks create event-linked findings. Unique event IDs and `(call_id, sequence_number)` constraints protect ingestion. Operation IDs are unique in an action ledger. All action outcomes remain local simulations.

## 5. Invariants, Concurrency & Edge Conditions
Identical event replay is idempotent; changed reuse conflicts. Sequence gaps prevent audited status and action authorization. Sensitive tools require a valid, customer-matched authentication event; configured actions also require consent and amount bounds. Supervisor actions request human approval. Unique database keys bound duplicate action records. Tests cover replay, conflicting replay, sequence gaps, unauthenticated action denial, schema rejection, and primary-key constraints.

## 6. Empirical Benchmarks & Performance Metrics
On Windows with Python 3.13.6, `pytest` reported **7 passed, 0 failed**. A local Uvicorn service on loopback port 8765 served 100 sequential `/health` requests: observed p50 **11.836 ms**, p95 **31.150 ms**, and p99 **37.569 ms**. This is a small single-process smoke benchmark, not a production capacity estimate; host hardware, background load, and repeatability were not controlled.

## 7. Trade-Off Analysis & Scalability Limits
SQLite WAL and synchronous request handling simplify local setup but serialize write pressure and keep audit work in-process. At 10× load, the likely bottlenecks are database write contention, full-table metrics aggregation, and per-call audit scans. The next step is PostgreSQL with migrations, indexed/partitioned event storage, bounded worker queues, and retained latency histograms; benchmark before selecting capacities.

## 8. AI Assistance Audit Log
OpenAI Codex was used to draft and revise implementation and tests. A real implementation defect occurred in event replay handling: SQLite removes timezone metadata when storing timestamps, so comparing the ORM datetime against a timezone-aware Pydantic value rejected an identical replay. The API test exposed the failure (`KeyError` because it received a conflict response). The fix stores canonical JSON from the validated request and compares that exact representation on replay. Codex also initially generated an in-memory SQLite test configuration that created separate databases per connection; tests exposed missing tables, and the test setup was changed to use a shared file database.


