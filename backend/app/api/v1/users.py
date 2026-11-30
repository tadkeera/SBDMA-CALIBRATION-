"""User administration: create, update, disable, reset, unlock, revoke sessions.

Every route requires ``users.manage``. The heavy lifting (escalation controls,
Part 11 separation of duties, audit entries) lives in ``UserService`` so the
rules cannot be bypassed by calling a different endpoint.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from app.api.deps import PrincipalDep, SessionDep, client_ip
from app.core.exceptions import ValidationFailedError
from app.schemas.users import CreateUserRequest, LegacyCreateUserRequest
from app.schemas.common import ok
from pydantic import BaseModel, Field

from app.schemas.users import (
    ResetPasswordRequest,
    RevokeSessionsRequest,
    UnlockUserRequest,
    UpdateUserRequest,
    UserActionRequest,
)
from app.services.user_service import UserService, serialise_user

router = APIRouter(prefix="/users", tags=["users"])

#: The shortest reason the register will file in the audit trail. Eight characters is enough
#: for "reset pw" or a ticket id, and short enough not to invite a copy-paste ritual.
REASON_MIN_LENGTH = 8


@router.get("", summary="سجل المستخدمين")
async def list_users(
    session: SessionDep,
    principal: PrincipalDep,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    active: bool | None = None,
    q: str | None = Query(default=None, max_length=80, description="بحث بالاسم أو البريد"),
):
    service = UserService(session)
    rows, total = await service.list_users(
        principal, page=page, page_size=page_size, active=active, query=q
    )
    return ok(
        [serialise_user(u) for u in rows],
        meta={
            "page": page,
            "page_size": page_size,
            "total": total,
            "pages": (total + page_size - 1) // page_size,
        },
    )


class RolePermissionsRequest(BaseModel):
    """The complete permission list for one role, plus why it changed."""

    permissions: list[str]
    reason: str = Field(min_length=8, max_length=500)


@router.get("/permissions", summary="مصفوفة الصلاحيات: الكتالوج والأدوار")
async def permission_matrix(session: SessionDep, principal: PrincipalDep):
    """Every permission the server knows, and what each role carries today.

    The screen that shows this matrix is what the laboratory asked for: see all the
    permissions, see which role holds which, and change the role's list — instead of
    reading ``app/core/rbac.py``.
    """
    from app.services.rbac_service import RbacService

    principal.require("settings.manage")
    service = RbacService(session)
    return ok({"permissions": await service.catalogue(), "roles": await service.matrix()})


@router.get("/permissions/people", summary="صلاحيات كل حساب كما سيراها في طلبه القادم")
async def permission_people(session: SessionDep, principal: PrincipalDep):
    """Who holds what — the per-user half of the matrix.

    The role matrix answers "what does this office carry"; the laboratory also asked to see
    the grants per *account*, because the question in practice is "who can approve this run"
    and a role list only answers it after a second lookup. The permission list returned for
    each account is the union of its roles' effective sets — the same thing the enforcer
    computes — and a disabled account is shown with its roles but no reachable permission.
    """
    from app.services.rbac_service import RbacService

    principal.require("settings.manage")
    return ok(await RbacService(session).people(principal))


@router.put("/roles/{role_code}/permissions", summary="تحديد صلاحيات دور")
async def set_role_permissions(
    role_code: str,
    payload: RolePermissionsRequest,
    request: Request,
    session: SessionDep,
    principal: PrincipalDep,
):
    from app.services.rbac_service import RbacService

    service = RbacService(session)
    result = await service.set_role_permissions(
        principal,
        role_code=role_code,
        permissions=payload.permissions,
        reason=payload.reason,
        ip=client_ip(request),
    )
    await session.commit()
    return ok(result)


@router.get("/roles", summary="الأدوار المتاحة وأولوياتها")
async def list_roles(session: SessionDep, principal: PrincipalDep):
    """Roles the caller may hand out, with the permissions each one carries.

    Returning only assignable roles keeps the client from offering an option the
    server will refuse — the authoritative check still runs on write.
    """
    
    from app.core.rbac import ROLE_PERMISSIONS, ROLE_RANK
    from app.models.rbac import Role

    principal.require("users.manage")
    rows = (await session.execute(select(Role).order_by(Role.rank))).scalars().all()
    from app.services.user_service import role_confers_signoff

    # Since 2.4.3 the appointing office (authority.grant) may hand out every role, including
    # one above its own rank — so the list offers exactly that. ROLE_RANK still orders the
    # list and still binds everyone else.
    appointing = principal.has("authority.grant")

    return ok(
        [
            {
                "code": r.code,
                "name_ar": r.name_ar,
                "name_en": r.name_en,
                "rank": r.rank,
                "permissions": sorted(ROLE_PERMISSIONS.get(r.code, ())),
                # A role is assignable when it does not outrank the actor and, if it
                # carries a signature, when the actor may confer one. Since 2.4.0 the
                # administrators hold ``authority.grant``, so "administrators cannot create
                # approvers" was a bug in this flag, not a rule.
                "assignable": appointing
                or (
                    r.rank <= ROLE_RANK.get(principal.primary_role, 0)
                    and not role_confers_signoff(r.code)
                ),
            }
            for r in rows
        ]
    )


@router.post("", summary="إنشاء حساب مستخدم", status_code=201)
async def create_user(
    payload: CreateUserRequest | LegacyCreateUserRequest,
    request: Request,
    session: SessionDep,
    principal: PrincipalDep,
    reason: str | None = Query(default=None, max_length=500),
):
    """Create an account from the five fields the register's modal collects.

    Release 2.5.0 reduced this to ``username``, ``password``, ``role``, ``full_name_en`` and
    ``full_name_ar``. The audit reason is still required — creating an identity is a GxP
    event, and "who created this account, when, and why" has to be answerable from the audit
    trail alone. When the client sends none, the server composes a true statement from the
    request itself; when the client sends one that is present but not a sentence (a stray
    "x", a blank, a copy-paste of the label), it is refused rather than filed, because a
    one-character reason in a Part 11 trail is worse than no reason: it looks like a record.
    """
    if reason is not None and not reason.strip():
        raise ValidationFailedError(
            message_ar="سبب الإنشاء مطلوب: اكتب سبباً موثقاً لإنشاء الحساب",
            message_en="A documented reason is required to create an account",
            field="reason",
        )
    if reason is not None and len(reason.strip()) < REASON_MIN_LENGTH:
        raise ValidationFailedError(
            message_ar=f"سبب الإنشاء قصير جداً (الحد الأدنى {REASON_MIN_LENGTH} أحرف)",
            message_en=f"The reason must be at least {REASON_MIN_LENGTH} characters",
            field="reason",
        )
    service = UserService(session)
    # Both bodies end here: the modal's single ``role`` and the older ``roles`` list produce
    # one office, because a person holds one office in the three-office model.
    if isinstance(payload, CreateUserRequest):
        office, email = payload.role, f"{payload.username}@sbdma.gov.ye"
    else:
        office = payload.role or payload.roles[0]
        email = str(payload.email) if payload.email else f"{payload.username}@sbdma.gov.ye"
    written_reason = (reason or "").strip() or (
        f"إنشاء حساب {payload.username} بدور {office} من سجل المستخدمين"
    )
    # No department is derived here, and that is the correction release 2.5.1 makes. The
    # register collects five fields and none of them says which bench the person sits at, so
    # the account is created without a department — *unconfined*, which is what lets the
    # analyst see the units of the laboratory and start a calibration on one. Guessing a
    # department would be worse than not knowing: shelving the analyst under the Physics
    # instruments because that is where the first unit lives would hide every Chemistry unit
    # from them, and the bench would report the same empty screen again.
    #
    # Confinement is still available and still enforced, but it is set deliberately: the
    # register's Manage dialog writes ``department_id`` (``users.manage``), and from that
    # moment ``app.core.scope`` confines the account to that department. What the account
    # *writes* is filed under the unit's department, never under the person's.
    user = await service.create_user(
        principal,
        username=payload.username,
        email=email,
        full_name_ar=payload.full_name_ar,
        full_name_en=payload.full_name_en,
        password=payload.password,
        roles=[office],
        department_id=payload.department_id,
        reason=written_reason,
        ip=client_ip(request),
    )
    await session.commit()
    return ok(serialise_user(user))


@router.patch("/{user_id}", summary="تحديث الأدوار أو القسم أو الحالة")
async def update_user(
    user_id: uuid.UUID,
    payload: UpdateUserRequest,
    request: Request,
    session: SessionDep,
    principal: PrincipalDep,
):
    service = UserService(session)
    user = await service.update_user(
        principal,
        user_id,
        changes=payload.model_dump(exclude_unset=True, exclude={"reason"}),
        reason=payload.reason,
        ip=client_ip(request),
    )
    await session.commit()
    return ok(serialise_user(user))


@router.post("/{user_id}/reset-password", summary="إعادة تعيين كلمة المرور")
async def reset_password(
    user_id: uuid.UUID,
    payload: ResetPasswordRequest,
    request: Request,
    session: SessionDep,
    principal: PrincipalDep,
):
    service = UserService(session)
    user = await service.reset_password(
        principal, user_id, password=payload.new_password, reason=payload.reason, ip=client_ip(request)
    )
    await session.commit()
    return ok(
        {
            "user_id": str(user.id),
            "must_change_password": True,
            "sessions_revoked": True,
            # the password itself is never echoed, logged or returned
        }
    )


@router.post("/{user_id}/unlock", summary="رفع القفل عن الحساب")
async def unlock_user(
    user_id: uuid.UUID,
    payload: UnlockUserRequest,
    request: Request,
    session: SessionDep,
    principal: PrincipalDep,
):
    service = UserService(session)
    await service.unlock(principal, user_id, reason=payload.reason, ip=client_ip(request))
    await session.commit()
    return ok({"user_id": str(user_id), "is_locked": False})


@router.post("/{user_id}/revoke-sessions", summary="إبطال جلسات المستخدم")
async def revoke_sessions(
    user_id: uuid.UUID,
    payload: RevokeSessionsRequest,
    request: Request,
    session: SessionDep,
    principal: PrincipalDep,
):
    service = UserService(session)
    count = await service.revoke_sessions(
        principal, user_id, reason=payload.reason, ip=client_ip(request)
    )
    await session.commit()
    return ok({"user_id": str(user_id), "revoked": count})
