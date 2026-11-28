"""Reading and editing the role → permission matrix.

Release 2.4.2 makes the matrix the laboratory already enforces in code *visible and
editable* from the Control Center instead of asking an administrator to read
``app/core/rbac.py``. Three things are deliberate:

* **The catalogue comes from one place.** ``ROLE_PERMISSIONS`` is the policy the server
  enforces on every request; the matrix screen edits per-role *overrides* stored in
  ``role_permissions``, but the set of permissions that may be granted is
  ``PERMISSIONS`` — a screen can never invent a permission the enforcer does not know.
* **No self-promotion.** An actor may not edit a role that holds a permission it does not
  hold itself (``assert_can_grant``, the same rule user creation follows), and may not
  edit a role that outranks it. That is what keeps ``authority.grant`` meaningful.
* **Every change is a GxP event.** The before/after permission lists go into the audit
  chain with a mandatory reason, because a permission is a control, not a preference.

The baseline stays in code on purpose: a database that drifts from the deployed policy
would be a quiet way to widen access. ``ROLE_PERMISSIONS`` therefore always holds the
floor for the permissions an office *must* have, and an override may only be additive for
permissions the actor could itself grant — which is exactly what ``assert_can_grant``
checks, and what the audit entry records.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationFailedError
from app.core.rbac import PERMISSIONS, ROLE_PERMISSIONS, ROLE_RANK, Principal
from app.models.rbac import Permission, Role, RolePermission
from app.services.audit_service import AuditService


def _signature_permissions() -> frozenset[str]:
    """The permissions that are an approver's personal signature.

    Kept next to the policy module rather than re-declared here: importing the set from
    ``user_service`` would put a service in front of a policy question.
    """
    from app.core.rbac import SIGNOFF_PERMISSIONS

    return frozenset(SIGNOFF_PERMISSIONS)


class RbacService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.audit = AuditService(session)

    # ───────────────────────────────── reads ──────────────────────────────── #

    async def catalogue(self) -> list[dict]:
        """Every permission the enforcer knows, with the Arabic wording for the screen."""
        rows = (
            await self.session.execute(select(Permission).order_by(Permission.code))
        ).scalars().all()
        known = {row.code: row for row in rows}
        out: list[dict] = []
        for code in PERMISSIONS:
            row = known.get(code)
            out.append(
                {
                    "code": code,
                    "name_ar": getattr(row, "name_ar", None) or code,
                    "name_en": getattr(row, "name_en", None) or code,
                    "group": (getattr(row, "category", None) or code.split(".")[0]),
                    "is_signature": code in _signature_permissions(),
                }
            )
        return out

    async def matrix(self) -> list[dict]:
        """Every role with the permissions it actually carries, and the code baseline."""
        roles = (await self.session.execute(select(Role).order_by(Role.rank))).scalars().all()
        stored: dict[str, set[str]] = {}
        for row in (await self.session.execute(select(RolePermission))).scalars().all():
            stored.setdefault(row.role_code, set()).add(row.permission_code)
        out = []
        for role in roles:
            baseline = set(ROLE_PERMISSIONS.get(role.code, ()))
            # the stored rows are what the enforcer will consult; the baseline is what the
            # deployed policy requires — the union is what a request actually gets today
            effective = sorted(stored.get(role.code, set()) | baseline)
            out.append(
                {
                    "code": role.code,
                    "name_ar": role.name_ar,
                    "name_en": role.name_en,
                    "rank": role.rank,
                    "permissions": effective,
                    "baseline": sorted(baseline),
                    "granted": sorted(stored.get(role.code, set()) - baseline),
                }
            )
        return out

    # ───────────────────────────────── writes ─────────────────────────────── #

    def _assert_may_edit(self, principal: Principal, role_code: str) -> None:
        principal.require("settings.manage")
        if role_code not in ROLE_PERMISSIONS:
            raise ValidationFailedError(
                message_ar="الدور غير معروف",
                message_en="Unknown role",
                field="role",
            )
        principal.assert_role_assignable(role_code)
        # Editing a role means granting and withholding what it carries: an actor that does
        # not hold a permission can neither add it nor be trusted to decide about it.
        for permission in ROLE_PERMISSIONS.get(role_code, ()):
            if permission in _signature_permissions() and principal.has("authority.grant"):
                continue  # conferring a signature is the delegated authority (see 2.4.0)
            principal.assert_can_grant(permission)

    async def set_role_permissions(
        self,
        principal: Principal,
        *,
        role_code: str,
        permissions: list[str],
        reason: str,
        ip: str | None = None,
    ) -> dict:
        self._assert_may_edit(principal, role_code)
        wanted = list(dict.fromkeys(permissions))
        unknown = sorted(set(wanted) - set(PERMISSIONS))
        if unknown:
            raise ValidationFailedError(
                message_ar=f"صلاحيات غير معروفة: {', '.join(unknown)}",
                message_en=f"Unknown permissions: {', '.join(unknown)}",
                field="permissions",
                details={"unknown": unknown},
            )
        for permission in wanted:
            if permission in _signature_permissions() and principal.has("authority.grant"):
                continue
            principal.assert_can_grant(permission)

        role = (
            await self.session.execute(select(Role).where(Role.code == role_code))
        ).scalars().first()
        if role is None:
            raise ValidationFailedError(
                message_ar="الدور غير معروف", message_en="Unknown role", field="role"
            )

        baseline = set(ROLE_PERMISSIONS.get(role_code, ()))
        current = set(
            (
                await self.session.execute(
                    select(RolePermission.permission_code).where(
                        RolePermission.role_code == role_code
                    )
                )
            ).scalars().all()
        )
        before = sorted(current | baseline)

        # The baseline is a floor: a permission the deployed policy gives this office
        # cannot be removed from the screen, because the code would still grant it on the
        # next request and the screen would be lying. Withholding it is a code change,
        # reviewed and released — which is the honest place for a control change.
        removed = baseline - set(wanted)
        if removed:
            raise ValidationFailedError(
                message_ar=(
                    "لا يمكن سحب صلاحية يمنحها البروتوكول المطبَّع لهذا الدور من الشاشة: "
                    f"{', '.join(sorted(removed))} — تغييرها يتطلب إصداراً جديداً"
                ),
                message_en=(
                    "A permission the deployed policy grants this role cannot be withdrawn "
                    f"from this screen: {', '.join(sorted(removed))} — that is a release"
                ),
                field="permissions",
                details={"baseline_removals": sorted(removed)},
            )

        for row in (
            await self.session.execute(
                select(RolePermission).where(RolePermission.role_code == role_code)
            )
        ).scalars().all():
            if row.permission_code not in wanted:
                await self.session.delete(row)
        for permission in wanted:
            if permission in current:
                continue
            self.session.add(RolePermission(role_code=role_code, permission_code=permission))

        await self.session.flush()
        after = sorted(set(wanted) | baseline)
        await self.audit.record(
            action="ROLE_PERMISSIONS_CHANGED",
            entity_type="role",
            entity_id=None,
            actor_label=principal.username,
            actor_id=principal.user_id,
            role_label=principal.primary_role,
            department_id=principal.department_id,
            old_values={"role": role_code, "permissions": before},
            new_values={
                "role": role_code,
                "permissions": after,
                "added": sorted(set(after) - set(before)),
                "removed": sorted(set(before) - set(after)),
            },
            reason=reason,
            ip_address=ip,
        )
        return {
            "code": role_code,
            "permissions": after,
            "baseline": sorted(baseline),
            "added": sorted(set(after) - set(before)),
            "removed": sorted(set(before) - set(after)),
        }
