from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def _utc(v: datetime | None) -> datetime | None:
    if v is None:
        return None
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


class SlotRef(BaseModel):
    """Points at 'whatever is currently true' for subject.predicate."""

    subject: str
    predicate: str


class FactIn(BaseModel):
    subject: str
    predicate: str
    object: str
    statement: str | None = None
    cardinality: Literal["single", "multi"] | None = None
    context: dict[str, str] = Field(default_factory=dict)
    valid_from: datetime | None = None
    source: str
    source_kind: str | None = None
    trust: float | None = Field(default=None, ge=0, le=1)
    observed_at: datetime | None = None
    depends_on: list[SlotRef] = Field(default_factory=list)

    _tz = field_validator("valid_from", "observed_at")(_utc)


class TextIn(BaseModel):
    text: str
    source: str
    source_kind: str | None = None
    trust: float | None = Field(default=None, ge=0, le=1)
    observed_at: datetime | None = None

    _tz = field_validator("observed_at")(_utc)


class SourceOut(BaseModel):
    id: int
    name: str
    kind: str
    trust: float

    model_config = {"from_attributes": True}


class MemoryOut(BaseModel):
    id: int
    subject: str
    predicate: str
    object: str
    statement: str
    cardinality: str
    context: dict[str, Any]
    valid_from: datetime
    valid_to: datetime | None
    recorded_at: datetime
    superseded_at: datetime | None
    status: str
    confidence: float
    needs_review: bool
    review_reason: str | None
    source: SourceOut
    corroborating_source_ids: list[int]

    model_config = {"from_attributes": True}


class EdgeOut(BaseModel):
    id: int
    src_id: int
    dst_id: int
    type: str
    reason: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class DecisionOut(BaseModel):
    id: int
    seq: int
    memory_id: int | None
    action: str
    target_ids: list[int]
    scores: dict[str, Any]
    explanation: str
    cascade_ids: list[int]
    input: dict[str, Any]
    at: datetime

    model_config = {"from_attributes": True}


class IngestOut(BaseModel):
    decision: DecisionOut
    memory: MemoryOut | None


class QueryIn(BaseModel):
    question: str
    as_of: datetime | None = None      # valid time: "what was true on this date?"
    known_at: datetime | None = None   # transaction time: "what did we believe on this date?"
    context: dict[str, str] = Field(default_factory=dict)
    mode: Literal["memorymesh", "naive"] = "memorymesh"
    top_k: int = 6

    _tz = field_validator("as_of", "known_at")(_utc)


class QueryOut(BaseModel):
    answer: str
    mode: str
    used_llm: bool
    memories: list[MemoryOut]
    history: dict[str, list[MemoryOut]]


class ResolveIn(BaseModel):
    # disputed memories: "accept" makes this one win; "reject" discards it
    # needs_review memories: "confirm" keeps it (re-linked to the new prerequisite); "retire" ends it
    action: Literal["accept", "reject", "confirm", "retire"]
    note: str | None = None
