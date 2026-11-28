"""Reading and editing the role → permission matrix.

Release 2.4.2 makes the matrix the laboratory already enforces in code *visible and
editable* from the Control Center instead of asking an administrator to read
``app/core/rbac.py``. Three things are deliberate:

* **The catalogue comes from one place.** ``ROLE_PERMISSIONS`` is the policy the server
  enforces on every request; the matrix screen edits per-role *overrides* stored in
  ``role_permissions``, but the set of permissions that may be granted is
  ``PERMISSIONS`` — a screen can never invent a permission the enforcer does not know.
* **One authority to edit.** Since 2.4.3 an actor holding ``authority.grant`` — the super
  administrator and the administrator of accounts — describes any role, including one that
  outranks it (the same authority that lets it appoint that role). Everyone else may only
  edit an office whose every permission they hold themselves (``assert_can_grant``), and one
  that does not outrank them.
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

    async def people(self, principal: Principal) -> list[dict]:
        """Every account with the permissions its roles give it — the «or» of the matrix.

        The laboratory asked to see the grants per role *and per user*: a role list answers
        "who may approve calibrations"? only if you then go and read the register. Each row
        here carries the union of the permission sets of the account's roles, which is
        exactly what ``Principal.permissions`` will be at its next request, plus the source
        of each one (``baseline`` = the deployed policy, ``granted`` = added from the matrix).
        """
        from app.models.rbac import User, UserRole

        roles = (await self.session.execute(select(Role))).scalars().all()
        stored: dict[str, set[str]] = {}
        for row in (await self.session.execute(select(RolePermission))).scalars().all():
            stored.setdefault(row.role_code, set()).add(row.permission_code)
        effective: dict[str, set[str]] = {}
        granted: dict[str, set[str]] = {}
        for role in roles:
            baseline = set(ROLE_PERMISSIONS.get(role.code, ()))
            effective[role.code] = stored.get(role.code, set()) | baseline
            granted[role.code] = stored.get(role.code, set()) - baseline

        links: dict[str, list[str]] = {}
        for row in (await self.session.execute(select(UserRole))).scalars().all():
            links.setdefault(row.user_id, []).append(row.role_code)
        users = (
            await self.session.execute(select(User).order_by(User.username))
        ).scalars().all()

        out: list[dict] = []
        for user in users:
            codes = sorted(links.get(user.id, []))
            permissions: set[str] = set()
            extra: set[str] = set()
            for code in codes:
                permissions |= effective.get(code, set())
                extra |= granted.get(code, set())
            out.append(
                {
                    "id": user.id,
                    "username": user.username,
                    "full_name_ar": getattr(user, "full_name_ar", None) or user.username,
                    "full_name_en": getattr(user, "full_name_en", None) or user.username,
                    "department_id": user.department_id,
                    "roles": codes,
                    "is_active": user.is_active,
                    # a disabled account keeps its roles but can act on nothing
                    "permissions": sorted(permissions) if user.is_active else [],
                    "roles_only": sorted(permissions),
                    "granted": sorted(extra),
                }
            )
        return out

    # ───────────────────────────────── writes ─────────────────────────────── #

    def _assert_may_edit(self, principal: Principal, role_code: str) -> None:
        """One authority governs the matrix too: ``authority.grant``.

        Release 2.4.3 removed the rank veto here for the same reason it removed it from
        appointments: the office trusted with the account register is trusted to describe the
        roles it hands out. Without this, an administrator could appoint a super
        administrator but not read or correct the permission list of the office it just
        appointed — a screen that disagrees with the write path is a screen that teaches the
        wrong rule.

        What has *not* changed: every edit needs ``settings.manage``, is checked against the
        deployed policy (a permission the protocol grants cannot be withdrawn from a screen),
        and is written to the audit chain as ``ROLE_PERMISSIONS_CHANGED`` with the reason and
        the before/after lists.
        """
        principal.require("settings.manage")
        if role_code not in ROLE_PERMISSIONS:
            raise ValidationFailedError(
                message_ar="الدور غير معروف",
                message_en="Unknown role",
                field="role",
            )
        if principal.has("authority.grant"):
            return
        # Without authority.grant an actor may still describe an office it fully holds —
        # it may neither add a permission it lacks nor decide about one.
        principal.assert_role_assignable(role_code)
        for permission in ROLE_PERMISSIONS.get(role_code, ()):
            if permission in _signature_permissions() and principal.has("authority.grant"):
                continue  # unreachable by construction, kept for the reader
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
        appointing = principal.has("authority.grant")
        for permission in wanted:
            if appointing and permission in _signature_permissions():
                # conferring a signature is the delegated authority, not a signature used
                continue
            if appointing:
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
