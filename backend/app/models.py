"""Database tables.

Memory is bi-temporal:
  * valid_from / valid_to      -> when the fact was true in the real world ("valid time")
  * recorded_at / superseded_at -> when MemoryMesh learned it / stopped treating it as current ("transaction time")
"""
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .config import settings
from .db import Base


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[str] = mapped_column(String(50), default="unknown")
    trust: Mapped[float] = mapped_column(Float, default=0.5)


class Memory(Base):
    __tablename__ = "memories"

    id: Mapped[int] = mapped_column(primary_key=True)
    subject: Mapped[str] = mapped_column(String(200), index=True)
    predicate: Mapped[str] = mapped_column(String(200), index=True)
    object: Mapped[str] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(Text)
    cardinality: Mapped[str] = mapped_column(String(10), default="single")  # single | multi
    context: Mapped[dict] = mapped_column(JSONB, default=dict)

    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # active | historical | rejected | disputed
    status: Mapped[str] = mapped_column(String(20), index=True, default="active")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    corroborating_source_ids: Mapped[list] = mapped_column(JSONB, default=list)
    embedding = mapped_column(Vector(settings.embedding_dim))

    source: Mapped[Source] = relationship(lazy="joined")

    __table_args__ = (Index("ix_memories_slot", "subject", "predicate"),)


class MemoryEdge(Base):
    """Typed links between memories.

    supersedes:     new  -> old   (REPLACE)
    refines:        new  -> old   (MODIFY)
    coexists_with:  new  -> other (COEXIST)
    contradicts:    new  -> other (REJECT / DISPUTE)
    corroborates:   n/a  (stored on memory.corroborating_source_ids)
    depends_on:     dependent -> prerequisite
    """

    __tablename__ = "memory_edges"

    id: Mapped[int] = mapped_column(primary_key=True)
    src_id: Mapped[int] = mapped_column(ForeignKey("memories.id", ondelete="CASCADE"), index=True)
    dst_id: Mapped[int] = mapped_column(ForeignKey("memories.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Decision(Base):
    """Audit log: one row per ingestion decision, with the evidence behind it."""

    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    memory_id: Mapped[int | None] = mapped_column(ForeignKey("memories.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(20), index=True)
    target_ids: Mapped[list] = mapped_column(JSONB, default=list)
    scores: Mapped[dict] = mapped_column(JSONB, default=dict)
    explanation: Mapped[str] = mapped_column(Text)
    cascade_ids: Mapped[list] = mapped_column(JSONB, default=list)
    input: Mapped[dict] = mapped_column(JSONB, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    seq: Mapped[int] = mapped_column(Integer, default=0)
