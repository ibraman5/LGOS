"""Court helpers used by other modules (e.g. the portal files violation appeals here)."""

from __future__ import annotations

import secrets

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.db import utcnow
from app.judiciary.models import CourtCase
from app.org.models import OrgUnit


def default_court(db: Session) -> OrgUnit | None:
    return db.scalar(select(OrgUnit).where(OrgUnit.independence == "judicial", OrgUnit.status == "active")
                     .order_by(OrgUnit.id.desc()).limit(1))


def new_ref(prefix: str = "CRT") -> str:
    return f"{prefix}-{utcnow():%Y}-{secrets.token_hex(3).upper()}"


def file_violation_appeal(db: Session, v, citizen, grounds: str) -> CourtCase:
    if v.appeal_status != "none":
        raise HTTPException(409, f"This violation already has an appeal ({v.appeal_status}).")
    if v.fine_paid:
        raise HTTPException(409, "A paid fine cannot be appealed here; request a refund review instead.")
    court = default_court(db)
    if court is None:
        raise HTTPException(503, "No court is configured to receive appeals.")
    case = CourtCase(ref=new_ref("APL"), court_unit_id=court.id, kind="municipal_violation_appeal",
                     title=f"Appeal against violation {v.ref or v.id}",
                     parties=[{"role": "claimant", "name": citizen.full_name, "grounds": grounds},
                              {"role": "respondent", "name": f"unit #{v.unit_id}"}],
                     violation_id=v.id, respondent_unit_id=v.unit_id, status="filed")
    db.add(case)
    db.flush()
    v.appeal_status = "pending"  # enforcement (collection) is suspended until the court decides
    audit.record(db, action="court.appeal_filed", entity_type="court_case", entity_id=case.id,
                 summary=f"Appeal {case.ref} filed against violation {v.ref or v.id}; collection suspended",
                 data={"grounds": grounds[:500]})
    return case
