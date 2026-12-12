"""AI-assisted suggestions (pre-trained models only; nothing is trained or fine-tuned here).
Every suggestion is stored with the model that produced it and whether a human accepted it, so
accuracy can be monitored and the model swapped - never silently auto-applied."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped


class AiSuggestion(Timestamped, Base):
    __tablename__ = "ai_suggestions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(30), index=True)  # classify_request | photo_violation
    entity_type: Mapped[str | None] = mapped_column(String(30))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    input_summary: Mapped[str | None] = mapped_column(Text)
    output: Mapped[dict] = mapped_column(JSONType, default=dict)
    engine: Mapped[str] = mapped_column(String(80))  # "llm:<model>" or "rules"
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    accepted: Mapped[bool | None] = mapped_column(Boolean)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
