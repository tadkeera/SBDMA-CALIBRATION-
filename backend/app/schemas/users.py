"""Request bodies for user administration.

Every mutation carries a mandatory ``reason``: an account change without a
documented justification is not acceptable in a validated system, and the string
is written verbatim into the audit chain.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class _ReasonedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=8, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 8:
            raise ValueError("سبب الإجراء مطلوب ولا يقل عن 8 أحرف")
        return cleaned


_OFFICE_NAMES = {
    "ADMIN": ("مسؤول النظام", "Administrator"),
    "CALIBRATION_MANAGER": ("مدير المعايرة", "Calibration Manager"),
    "ANALYSIS": ("التحليل", "Analysis"),
}

#: What a seven-role client should send instead of the office it used to name.
_RETIRED_TO_OFFICE = {
    "SUPER_ADMIN": "ADMIN",
    "SYSTEM_ADMIN": "ADMIN",
    "QA_APPROVER": "CALIBRATION_MANAGER",
    "SUPERVISOR": "ANALYSIS",
    "ANALYST": "ANALYSIS",
    "ENGINEERING_SERVICE": "ANALYSIS",
    "VIEWER": "ANALYSIS",
}


class CreateUserRequest(BaseModel):
    """The five fields the laboratory's "create user" modal collects — and nothing else.

    Release 2.5.0 replaced the old free-form command with this shape. ``role`` is a single
    office, not a list: a person is bench, approver or administrator. ``password`` is the
    temporary credential; the account is created with ``must_change_password = true`` so the
    administrator's password cannot end up on a signed record.
    """

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    password: str = Field(min_length=1, max_length=256)
    role: str = Field(min_length=1, max_length=48)
    full_name_en: str = Field(min_length=2, max_length=190)
    full_name_ar: str = Field(min_length=2, max_length=190)
    #: Optional, and deliberately not part of the modal: the register's five fields are the
    #: contract. ``department_id`` is accepted because the API has always scoped an account
    #: to a laboratory office, and a client that knows the office should be able to say so.
    department_id: uuid.UUID | None = None

    @field_validator("username")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("role")
    @classmethod
    def _known_office(cls, v: str) -> str:
        from app.core.rbac import ROLE_PERMISSIONS

        raw = v.strip()
        code = raw.upper().replace(" ", "_")
        if code in ROLE_PERMISSIONS:
            return code
        # The display names the modal offers ("Calibration Manager", "Analysis") map to their
        # office, so a client can send what the user saw rather than a constant.
        for candidate, (_ar, name_en) in _OFFICE_NAMES.items():
            if raw.lower() == name_en.lower():
                return candidate
        # The offices that were retired in 2.5.0 are refused *by name*, with the mapping to the
        # office that replaced them, instead of a generic "unknown role": a client written
        # against the old model is told what to send instead.
        replacement = _RETIRED_TO_OFFICE.get(code)
        if replacement:
            raise ValueError(
                f"الدور {code} أُلغي في 2.5.0 — استخدم {replacement}"
            )
        raise ValueError(f"الدور غير معروف: {v}")


class LegacyCreateUserRequest(BaseModel):
    """The pre-2.5.0 body: a list of roles and an explicit e-mail.

    Kept deliberately. The register's endpoint is called by scripts and by the export path,
    and a release that rebuilds identity should not also break a caller on a field name. The
    modal's five fields arrive through :class:`CreateUserRequest`; both shapes end at the same
    service call, and both produce one office per account.
    """

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    email: EmailStr | None = None
    full_name_ar: str = Field(min_length=2, max_length=190)
    full_name_en: str = Field(min_length=2, max_length=190)
    password: str = Field(min_length=1, max_length=256)
    roles: list[str] = Field(min_length=1, max_length=3)
    department_id: uuid.UUID | None = None
    #: a legacy client may send ``role`` as well; the service reads one office either way
    role: str | None = None

    @field_validator("roles")
    @classmethod
    def _one_office(cls, v: list[str]) -> list[str]:
        from app.core.rbac import ROLE_PERMISSIONS

        seen = []
        for raw in v:
            code = raw.strip().upper().replace(" ", "_")
            if code in ROLE_PERMISSIONS and code not in seen:
                seen.append(code)
            elif code not in ROLE_PERMISSIONS:
                replacement = _RETIRED_TO_OFFICE.get(code)
                if replacement and replacement not in seen:
                    seen.append(replacement)
                elif not replacement:
                    raise ValueError(f"الدور غير معروف: {raw}")
        if not seen:
            raise ValueError("يلزم دور واحد على الأقل")
        # one office per account: the highest office sent wins
        from app.core.rbac import ROLE_RANK

        return [max(seen, key=lambda c: ROLE_RANK.get(c, 0))]


class UpdateUserRequest(_ReasonedRequest):
    #: one office per account (2.5.0); the list form is kept for compatibility with the
    #: audit records that were written before the rebuild
    roles: list[str] | None = None
    department_id: uuid.UUID | None = None
    is_active: bool | None = None
    email: EmailStr | None = None
    full_name_ar: str | None = Field(default=None, min_length=3, max_length=190)
    full_name_en: str | None = Field(default=None, min_length=3, max_length=190)


class ResetPasswordRequest(_ReasonedRequest):
    # strength is enforced by security.password_strength_errors so the client gets
    # every failed rule at once rather than only the first
    new_password: str = Field(min_length=1, max_length=256)


class UnlockUserRequest(_ReasonedRequest):
    pass


class RevokeSessionsRequest(_ReasonedRequest):
    pass


class UserActionRequest(_ReasonedRequest):
    """Shared shape for the simple one-action endpoints."""
