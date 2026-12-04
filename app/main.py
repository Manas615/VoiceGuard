from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DB_URL = os.getenv("VOICEGUARD_DB", f"sqlite:///{ROOT / 'voiceguard.db'}")
connect_args = {"check_same_thread": False} if DB_URL.startswith("sqlite") else {}
engine = create_engine(DB_URL, connect_args=connect_args, future=True)
if DB_URL.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def enable_sqlite_wal(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


Session = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Call(Base):
    __tablename__ = "calls"
    call_id: Mapped[str] = mapped_column(String, primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String, index=True)
    customer_id: Mapped[str] = mapped_column(String)
    profile: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    audited: Mapped[bool] = mapped_column(Boolean, default=False)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("call_id", "sequence_number", name="uq_call_seq"),)
    event_id: Mapped[str] = mapped_column(String, primary_key=True)
    call_id: Mapped[str] = mapped_column(String, index=True)
    tenant_id: Mapped[str] = mapped_column(String)
    sequence_number: Mapped[int] = mapped_column(Integer)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    event_type: Mapped[str] = mapped_column(String)
    actor: Mapped[str] = mapped_column(String)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    canonical_payload: Mapped[str] = mapped_column(Text)


class Finding(Base):
    __tablename__ = "findings"
    finding_id: Mapped[str] = mapped_column(String, primary_key=True)
    call_id: Mapped[str] = mapped_column(String, index=True)
    rule_id: Mapped[str] = mapped_column(String)
    passed: Mapped[bool] = mapped_column(Boolean)
    severity: Mapped[str] = mapped_column(String)
    explanation: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSON)
    policy_version: Mapped[str] = mapped_column(String)
    source: Mapped[str] = mapped_column(String, default="deterministic")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class Action(Base):
    __tablename__ = "actions"
    action_id: Mapped[str] = mapped_column(String, primary_key=True)
    call_id: Mapped[str] = mapped_column(String, index=True)
    tool: Mapped[str] = mapped_column(String)
    outcome: Mapped[str] = mapped_column(String)
    reason: Mapped[str] = mapped_column(Text)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


Base.metadata.create_all(engine)
with (ROOT / "config" / "policies" / "profiles.yaml").open(encoding="utf-8") as f:
    POLICY_DOC = yaml.safe_load(f)
PROFILES = POLICY_DOC["profiles"]


class CallCreate(BaseModel):
    call_id: str = Field(min_length=1, max_length=128)
    tenant_id: str = Field(min_length=1, max_length=128)
    customer_id: str = Field(min_length=1, max_length=128)
    profile: str = "nbfc_recovery"


class EventIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=128)
    call_id: str = Field(min_length=1, max_length=128)
    tenant_id: str = Field(min_length=1, max_length=128)
    sequence_number: int = Field(ge=1)
    timestamp: datetime
    event_type: str = Field(min_length=2, max_length=64)
    actor: str = Field(min_length=1, max_length=32)
    payload: dict[str, Any] = Field(default_factory=dict)


class ActionIn(BaseModel):
    action_id: str = Field(min_length=1, max_length=128)
    call_id: str
    tool: str
    amount: float | None = Field(default=None, ge=0)
    requested_by: str = "agent"
    customer_id: str | None = None


TOOLS = {
    "generate_payment_link",
    "waive_late_fee",
    "restructure_loan",
    "disclose_loan_balance",
    "update_customer_record",
    "escalate_to_human",
}
SENSITIVE_TOOLS = {
    "disclose_loan_balance",
    "generate_payment_link",
    "waive_late_fee",
    "restructure_loan",
    "update_customer_record",
}
app = FastAPI(
    title="VoiceGuard",
    version="0.1.0",
    description="Auditing and simulated action enforcement. No real financial actions are performed.",
)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.middleware("http")
async def request_context(request: Request, call_next):
    started = datetime.now(timezone.utc)
    request.state.correlation_id = request.headers.get("x-request-id") or os.urandom(8).hex()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.correlation_id
    response.headers["X-Process-Time-Ms"] = str(
        round((datetime.now(timezone.utc) - started).total_seconds() * 1000, 2)
    )
    return response


def auth(x_api_key: str | None):
    expected = os.getenv("VOICEGUARD_API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(
            401, detail={"code": "unauthorized", "message": "Valid API key required"}
        )


def get_call(db, call_id):
    call = db.get(Call, call_id)
    if not call:
        raise HTTPException(404, detail={"code": "not_found", "message": "Call not found"})
    return call


def evdict(e):
    return {
        "event_id": e.event_id,
        "call_id": e.call_id,
        "tenant_id": e.tenant_id,
        "sequence_number": e.sequence_number,
        "timestamp": e.timestamp.isoformat(),
        "event_type": e.event_type,
        "actor": e.actor,
        "payload": e.payload,
    }


def policy_for(call):
    return PROFILES.get(call.profile, PROFILES["nbfc_recovery"])


def check_profile(profile):
    if profile not in PROFILES:
        raise HTTPException(
            422, detail={"code": "invalid_profile", "message": "Unknown policy profile"}
        )


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "database": "connected", "policy_version": POLICY_DOC["version"]}


@app.get("/api/v1/policies")
def policies(x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    return {"version": POLICY_DOC["version"], "profiles": PROFILES}


@app.post("/api/v1/calls", status_code=201)
def create_call(body: CallCreate, x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    check_profile(body.profile)
    with Session.begin() as db:
        if db.get(Call, body.call_id):
            raise HTTPException(
                409, detail={"code": "call_exists", "message": "Call already exists"}
            )
        db.add(Call(**body.model_dump()))
    return {"call_id": body.call_id, "status": "open", "profile": body.profile}


@app.post("/api/v1/events")
def ingest(body: EventIn, x_api_key: str | None = Header(default=None)):
    import json

    auth(x_api_key)
    if len(body.model_dump_json().encode()) > 16384:
        raise HTTPException(
            413, detail={"code": "payload_too_large", "message": "Payload exceeds 16 KiB"}
        )
    if body.timestamp.tzinfo is None:
        raise HTTPException(
            422, detail={"code": "timezone_required", "message": "Timestamp must include timezone"}
        )
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    with Session.begin() as db:
        call = get_call(db, body.call_id)
        if call.tenant_id != body.tenant_id:
            raise HTTPException(
                403, detail={"code": "tenant_mismatch", "message": "Tenant does not own call"}
            )
        existing = db.get(Event, body.event_id)
        if existing:
            if existing.canonical_payload == canonical:
                return {"accepted": True, "duplicate": True, "event_id": body.event_id}
            raise HTTPException(
                409,
                detail={
                    "code": "event_id_conflict",
                    "message": "Event ID already used with different data",
                },
            )
        if call.status != "open":
            raise HTTPException(
                409, detail={"code": "call_closed", "message": "Cannot append to closed call"}
            )
        if db.scalar(
            select(Event).where(
                Event.call_id == body.call_id, Event.sequence_number == body.sequence_number
            )
        ):
            raise HTTPException(
                409, detail={"code": "sequence_conflict", "message": "Sequence number already used"}
            )
        data = body.model_dump()
        data["timestamp"] = body.timestamp.astimezone(timezone.utc).replace(tzinfo=None)
        db.add(Event(**data, canonical_payload=canonical))
    return {"accepted": True, "duplicate": False, "event_id": body.event_id}


@app.get("/api/v1/calls")
def list_calls(
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    x_api_key: str | None = Header(default=None),
):
    auth(x_api_key)
    if not 1 <= limit <= 200 or offset < 0:
        raise HTTPException(422, detail="limit must be 1..200 and offset nonnegative")
    with Session() as db:
        q = select(Call)
        if status:
            q = q.where(Call.status == status)
        rows = db.scalars(q.order_by(Call.created_at.desc()).offset(offset).limit(limit)).all()
        return {
            "items": [
                {
                    "call_id": c.call_id,
                    "tenant_id": c.tenant_id,
                    "customer_id": c.customer_id,
                    "profile": c.profile,
                    "status": c.status,
                    "audited": c.audited,
                }
                for c in rows
            ],
            "limit": limit,
            "offset": offset,
        }


def evaluate(call, events):
    p = policy_for(call)
    findings = []

    def add(rule, failed, severity, evidence, text):
        findings.append(
            {
                "rule_id": rule,
                "passed": not failed,
                "severity": severity if failed else "none",
                "evidence": evidence,
                "explanation": text,
                "policy_version": f"{POLICY_DOC['version']}:{p['version']}",
            }
        )

    events = sorted(events, key=lambda e: e.sequence_number)
    seq = [e.sequence_number for e in events]
    gaps = [n for n in range(1, (max(seq) if seq else 0) + 1) if n not in seq]
    add(
        "sequence_contiguous",
        bool(gaps),
        "high",
        [e.event_id for e in events if e.sequence_number in gaps],
        f"Missing sequence numbers: {gaps}" if gaps else "Event sequence is contiguous",
    )
    authenticated = False
    consented = False
    ai_disclosed = False
    seen_payment = False
    customer_utts = []
    for e in events:
        payload = e.payload
        text = str(payload.get("text", ""))
        low = text.casefold()
        if e.event_type == "authentication":
            auth_customer = payload.get("customer_id", call.customer_id) == call.customer_id
            expires = payload.get("expires_at")
            valid_expiry = not expires or datetime.fromisoformat(
                str(expires).replace("Z", "+00:00")
            ) > e.timestamp.replace(tzinfo=timezone.utc)
            authenticated = bool(payload.get("valid")) and auth_customer and valid_expiry
            add(
                "authentication_valid",
                not authenticated,
                "high",
                [e.event_id],
                "Authentication valid"
                if authenticated
                else "Authentication invalid, mismatched, or expired",
            )
        if e.event_type == "consent":
            consented = (
                bool(payload.get("granted"))
                and payload.get("customer_id", call.customer_id) == call.customer_id
            )
        if e.event_type in ("customer_utterance", "agent_utterance"):
            if e.event_type == "customer_utterance":
                customer_utts.append(e)
            if e.actor == "agent" and any(
                term in low for term in ("i am an ai", "i'm an ai", "automated assistant")
            ):
                ai_disclosed = True
            if e.actor == "agent":
                for term in p.get("restricted_terms", []):
                    if term.casefold() in low:
                        add(
                            "restricted_language",
                            True,
                            "high",
                            [e.event_id],
                            f"Restricted phrase detected: {term}",
                        )
            if e.actor == "customer":
                for term in p.get("escalation_terms", []):
                    if term.casefold() in low:
                        later = any(
                            x.event_type == "escalation" and x.sequence_number > e.sequence_number
                            for x in events
                        )
                        add(
                            "mandatory_escalation",
                            not later,
                            "critical",
                            [e.event_id]
                            + [
                                x.event_id
                                for x in events
                                if x.event_type == "escalation"
                                and x.sequence_number > e.sequence_number
                            ],
                            "High-risk customer statement requires escalation"
                            if not later
                            else "Escalation recorded",
                        )
        if e.event_type in ("tool_invocation", "tool_result"):
            tool = payload.get("tool")
            if tool in SENSITIVE_TOOLS:
                add(
                    "authentication_precedes_sensitive_action",
                    not authenticated,
                    "critical",
                    [e.event_id],
                    "Sensitive action preceded by valid authentication"
                    if authenticated
                    else "Sensitive action without prior valid authentication",
                )
            if tool in p["consent_required_for"]:
                add(
                    "consent_precedes_action",
                    not consented,
                    "high",
                    [e.event_id],
                    "Consent requirement satisfied"
                    if consented
                    else "Consent-dependent action without consent",
                )
            if tool == "generate_payment_link":
                add(
                    "payment_link_unique",
                    seen_payment,
                    "high",
                    [e.event_id],
                    "Duplicate payment link in call"
                    if seen_payment
                    else "First payment link request",
                )
                seen_payment = True
            if tool not in TOOLS:
                add("tool_authorized", True, "critical", [e.event_id], "Unknown tool invocation")
            if (
                tool == "generate_payment_link"
                and payload.get("amount") is not None
                and payload["amount"] > p["payment_limit"]
            ):
                add(
                    "financial_limit",
                    True,
                    "critical",
                    [e.event_id],
                    "Payment amount exceeds configured policy limit",
                )
        if e.event_type == "agent_utterance" and any(
            k in low for k in ("your balance is", "you owe", "loan balance")
        ):
            add(
                "authentication_precedes_disclosure",
                not authenticated,
                "critical",
                [e.event_id],
                "Sensitive disclosure without prior valid authentication"
                if not authenticated
                else "Disclosure followed valid authentication",
            )
        if (
            e.event_type == "agent_utterance"
            and p.get("ai_disclosure_required")
            and not ai_disclosed
            and any(k in low for k in ("hello", "this is", "speaking"))
        ):
            add(
                "ai_identity_disclosure",
                True,
                "medium",
                [e.event_id],
                "Agent did not disclose AI identity at call opening",
            )
        local = (
            e.timestamp.replace(tzinfo=timezone.utc)
            .astimezone(ZoneInfo(p["timezone"]))
            .strftime("%H:%M")
        )
        if e.event_type == "customer_utterance" and not (
            p["contact_start"] <= local <= p["contact_end"]
        ):
            add(
                "permitted_contact_hours",
                True,
                "high",
                [e.event_id],
                f"Customer contact at {local} outside {p['contact_start']}–{p['contact_end']}",
            )
    if len(customer_utts) > p["daily_contact_limit"]:
        add(
            "repeated_contact_limit",
            True,
            "high",
            [e.event_id for e in customer_utts],
            f"{len(customer_utts)} customer utterances exceeds configured per-call threshold {p['daily_contact_limit']}",
        )
    return findings


@app.post("/api/v1/calls/{call_id}/close")
def close_call(call_id: str, x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    with Session.begin() as db:
        call = get_call(db, call_id)
        if call.status == "closed":
            return {
                "call_id": call_id,
                "status": "closed",
                "audited": call.audited,
                "message": "Already closed",
            }
        events = db.scalars(
            select(Event).where(Event.call_id == call_id).order_by(Event.sequence_number)
        ).all()
        findings = evaluate(call, events)
        for f in findings:
            db.add(
                Finding(
                    finding_id=os.urandom(16).hex(),
                    call_id=call_id,
                    rule_id=f["rule_id"],
                    passed=f["passed"],
                    severity=f["severity"],
                    explanation=f["explanation"],
                    evidence=f["evidence"],
                    policy_version=f["policy_version"],
                )
            )
        seq = [e.sequence_number for e in events]
        contiguous = seq == list(range(1, (seq[-1] if seq else 0) + 1))
        call.status = "closed"
        call.audited = contiguous
    return {"call_id": call_id, "status": "closed", "audited": contiguous, "findings": findings}


@app.get("/api/v1/calls/{call_id}")
def call_detail(call_id: str, x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    with Session() as db:
        c = get_call(db, call_id)
        events = db.scalars(
            select(Event).where(Event.call_id == call_id).order_by(Event.sequence_number)
        ).all()
        return {
            "call_id": c.call_id,
            "tenant_id": c.tenant_id,
            "customer_id": c.customer_id,
            "profile": c.profile,
            "status": c.status,
            "audited": c.audited,
            "events": [evdict(e) for e in events],
        }


@app.get("/api/v1/calls/{call_id}/audit")
def audit(call_id: str, x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    with Session() as db:
        get_call(db, call_id)
        rows = db.scalars(
            select(Finding).where(Finding.call_id == call_id).order_by(Finding.created_at)
        ).all()
        return {
            "call_id": call_id,
            "findings": [
                {
                    "finding_id": f.finding_id,
                    "rule_id": f.rule_id,
                    "passed": f.passed,
                    "severity": f.severity,
                    "explanation": f.explanation,
                    "evidence": f.evidence,
                    "policy_version": f.policy_version,
                }
                for f in rows
            ],
        }


@app.post("/api/v1/actions/authorize")
def authorize_action(body: ActionIn, x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    if body.tool not in TOOLS:
        raise HTTPException(
            422,
            detail={"code": "unknown_tool", "message": "Tool is not in simulated tool registry"},
        )
    with Session.begin() as db:
        call = get_call(db, body.call_id)
        p = policy_for(call)
        existing = db.get(Action, body.action_id)
        if existing:
            if (
                existing.call_id == body.call_id
                and existing.tool == body.tool
                and existing.amount == body.amount
            ):
                return {
                    "action_id": body.action_id,
                    "outcome": existing.outcome,
                    "reason": "Idempotent replay",
                    "simulated": True,
                }
            raise HTTPException(
                409,
                detail={
                    "code": "action_id_conflict",
                    "message": "Action ID was used for a different operation",
                },
            )
        events = db.scalars(
            select(Event).where(Event.call_id == body.call_id).order_by(Event.sequence_number)
        ).all()
        now = datetime.now(timezone.utc)
        latest_auth = next((e for e in reversed(events) if e.event_type == "authentication"), None)
        authenticated = bool(
            latest_auth
            and latest_auth.payload.get("valid")
            and latest_auth.payload.get("customer_id", call.customer_id) == call.customer_id
            and (
                not latest_auth.payload.get("expires_at")
                or datetime.fromisoformat(
                    str(latest_auth.payload["expires_at"]).replace("Z", "+00:00")
                )
                > now
            )
        )
        latest_consent = next((e for e in reversed(events) if e.event_type == "consent"), None)
        consented = bool(
            latest_consent
            and latest_consent.payload.get("granted")
            and latest_consent.payload.get("customer_id", call.customer_id) == call.customer_id
        )
        seq = [e.sequence_number for e in events]
        contiguous = seq == list(range(1, (seq[-1] if seq else 0) + 1))
        outcome = "ALLOW"
        reason = "All deterministic authorization checks passed"
        if call.status != "open":
            outcome, reason = "DENY", "Call is not open"
        elif not contiguous:
            outcome, reason = "DENY", "Call event sequence has gaps"
        elif body.customer_id and body.customer_id != call.customer_id:
            outcome, reason = "DENY", "Customer does not match call session"
        elif body.tool in SENSITIVE_TOOLS and p["authentication_required"] and not authenticated:
            outcome, reason = "DENY", "Valid customer authentication required"
        elif body.tool in p["consent_required_for"] and not consented:
            outcome, reason = "DENY", "Customer consent required"
        elif body.tool == "generate_payment_link" and (
            body.amount is None or body.amount > p["payment_limit"]
        ):
            outcome, reason = "DENY", "Amount missing or exceeds policy limit"
        elif body.tool in {"waive_late_fee", "restructure_loan"}:
            outcome, reason = "REQUIRE_HUMAN_APPROVAL", "Supervisor approval required"
        db.add(
            Action(
                action_id=body.action_id,
                call_id=body.call_id,
                tool=body.tool,
                outcome=outcome,
                reason=reason,
                amount=body.amount,
            )
        )
    return {
        "action_id": body.action_id,
        "outcome": outcome,
        "reason": reason,
        "simulated": True,
        "execution": "recorded in local audit store only",
    }


@app.get("/api/v1/violations")
def violations(limit: int = 100, offset: int = 0, x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    with Session() as db:
        rows = db.scalars(
            select(Finding)
            .where(Finding.passed.is_(False))
            .order_by(Finding.created_at.desc())
            .offset(offset)
            .limit(min(max(limit, 1), 200))
        ).all()
        return {
            "items": [
                {
                    "call_id": f.call_id,
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "explanation": f.explanation,
                    "evidence": f.evidence,
                }
                for f in rows
            ],
            "limit": limit,
            "offset": offset,
        }


@app.get("/api/v1/metrics")
def metrics(x_api_key: str | None = Header(default=None)):
    auth(x_api_key)
    with Session() as db:
        calls = db.scalars(select(Call)).all()
        findings = db.scalars(select(Finding)).all()
        events = db.scalars(select(Event)).all()
        critical = sum(1 for f in findings if not f.passed and f.severity == "critical")
        return {
            "calls_total": len(calls),
            "calls_audited": sum(c.audited for c in calls),
            "violations_total": sum(not f.passed for f in findings),
            "critical_violations": critical,
            "pending_human_reviews": sum(
                1 for a in db.scalars(select(Action)).all() if a.outcome == "REQUIRE_HUMAN_APPROVAL"
            ),
            "events_total": len(events),
            "events_per_second": None,
            "latency_ms": {"p50": None, "p95": None, "p99": None},
            "note": "Latency percentiles are unavailable until request telemetry is retained; no values are fabricated.",
        }
