"""Saved policy-simulation scenarios (inputs, assumptions and the computed results with their sources)."""

from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped


class Scenario(Timestamped, Base):
    __tablename__ = "scenarios"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300))
    inputs: Mapped[dict] = mapped_column(JSONType, default=dict)
    assumptions: Mapped[dict] = mapped_column(JSONType, default=dict)
    results: Mapped[dict] = mapped_column(JSONType, default=dict)
    data_as_of: Mapped[str] = mapped_column(String(40))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("restructuring_plans.id"))
    decision_id: Mapped[int | None] = mapped_column(ForeignKey("decisions.id"))
