from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=1, max_length=256)


class MfaIn(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


class UserIn(BaseModel):
    username: str = Field(..., pattern=r"^[a-zA-Z0-9_.\-]{3,80}$")
    full_name: str = Field(..., min_length=2, max_length=200)
    email: str | None = None
    password: str
    locale: str = "ar"
    home_unit_id: int | None = None


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


class RoleIn(BaseModel):
    key: str = Field(..., pattern=r"^[a-z0-9_]{2,60}$")
    name_ar: str
    name_en: str
    description: str | None = None
    permissions: list[str]
    require_mfa: bool = False
    domain: str = Field("executive", pattern="^(executive|oversight|judicial)$")


class RoleUpdate(BaseModel):
    name_ar: str | None = None
    name_en: str | None = None
    description: str | None = None
    permissions: list[str] | None = None
    require_mfa: bool | None = None


class AssignmentIn(BaseModel):
    user_id: int
    role_id: int
    scope_unit_id: int | None = None
    include_descendants: bool = True
    scope_district_id: int | None = None
    is_unit_head: bool = False
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    reason: str | None = None


class DelegationIn(BaseModel):
    from_assignment_id: int
    to_user_id: int
    valid_until: datetime
    scope_unit_id: int | None = None  # must be inside the original scope
    reason: str = Field(..., min_length=3)


class ModuleToggle(BaseModel):
    enabled: bool
    justification: str | None = None


class ProfileIn(BaseModel):
    name_ar: str
    name_en: str
    gov_type: str
    level: str
    selection_model: str = "mixed"
    jurisdictions: list[str] = []
    fiscal_year_start_month: int = Field(1, ge=1, le=12)
    currency: str = "SAR"
    default_locale: str = Field("ar", pattern="^(ar|en)$")


class UnitTypeIn(BaseModel):
    key: str = Field(..., pattern=r"^[a-z0-9_]{2,40}$")
    name_ar: str
    name_en: str
    rank: int = 50
    kind: str = Field("administrative",
                      pattern="^(administrative|authority|council|company|independent|executive_office)$")
