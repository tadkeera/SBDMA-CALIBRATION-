"""RBAC policy layer — the single place where permission decisions are made.

Deny-by-default. A caller must present both the permission *and*, for
department-scoped resources, a matching department or supervisor status.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from app.core.exceptions import PermissionDeniedError

# Canonical permission catalogue (mirrors src/core/types.ts on the frontend)
PERMISSIONS: Final[tuple[str, ...]] = (
    "instruments.view",
    "instruments.create",
    "instruments.update",
    "instruments.delete",
    "calibration.run",
    "calibration.review",
    "calibration.approve",
    "limits.manage",
    "limits.approve",
    "formulas.manage",
    # Enabling/disabling a test in the field is a governance decision, not an editing
    # one: it changes what the laboratory is allowed to execute, so it is separated
    # from limits.manage and audited on its own.
    "tests.manage_status",
    "reports.export",
    "audit.view",
    "settings.manage",
    "users.manage",
    "maintenance.manage",
    "attachments.manage",
    # OOS deviations: raising one is separated from closing one, so the person who
    # investigates cannot also pronounce their own investigation complete.
    "deviations.raise",
    "deviations.investigate",
    "deviations.close",
    # Granting approval authority is a governance act in its own right, so it is a
    # permission instead of something implied by users.manage. Since release 2.4.0 the
    # super administrator *and* the administrator of accounts both hold it (the laboratory
    # asked for that explicitly), and QA holds it so a second approver can be appointed
    # during an absence. What remains forbidden is stated positively elsewhere: nobody may
    # grant a permission they do not hold (assert_can_grant), and nobody may sign a run they
    # executed (segregation of duties, checked on every approval and by the database).
    "authority.grant",
)

#: Permissions that constitute an electronic signature on a measurement. The certificate
#: carries the two offices that make it: the analyst who entered the readings and the
#: calibration manager who approved them.
SIGNOFF_PERMISSIONS: frozenset[str] = frozenset({"calibration.approve", "limits.approve"})

#: Roles whose responsibility is *approval or administration*, not measurement. A member of
#: these roles is not counted as an operator of the laboratory on the bench screens.
OPERATOR_ROLES: frozenset[str] = frozenset({"ANALYSIS"})

#: ── The three offices (release 2.5.0) ────────────────────────────────────────────────
#:
#: The laboratory replaced seven roles with three, and this table is the whole policy. The
#: permission vocabulary underneath is unchanged on purpose: every enforcer call already
#: names a capability (``calibration.run``, ``users.manage`` …), so the rebuild is a change
#: of *who* holds what, made in one place, rather than a rewrite of the enforcers.
#:
#:   ANALYSIS            enters readings, runs the calculation and saves a calibration. It
#:                       reads every instrument and every test, and it signs nothing: no
#:                       approval, no official certificate, no user administration.
#:   CALIBRATION_MANAGER reviews and approves what ANALYSIS saved. It is the office that
#:                       receives the approval notification, and only after it approves does
#:                       the full (non-draft) certificate become downloadable and the
#:                       "share with other departments" action appear.
#:   ADMIN               unrestricted. It holds every permission, including the two
#:                       signatures, which is what "full access" means — but it is still
#:                       bound by segregation of duties on a run: the same person cannot be
#:                       analyst, reviewer and approver of one calibration.
ROLE_PERMISSIONS: Final[dict[str, tuple[str, ...]]] = {
    "ADMIN": PERMISSIONS,
    "CALIBRATION_MANAGER": (
        # reads everything, decides on what the bench submits
        "instruments.view",
        "instruments.update",
        "calibration.run",
        "calibration.review",
        "calibration.approve",
        "limits.approve",
        "limits.manage",
        "formulas.manage",
        "tests.manage_status",
        "reports.export",
        "audit.view",
        "attachments.manage",
        "maintenance.manage",
        "deviations.raise",
        "deviations.investigate",
        "deviations.close",
    ),
    "ANALYSIS": (
        # the bench: read, measure, save. Nothing that signs.
        "instruments.view",
        "calibration.run",
        "reports.export",
        "attachments.manage",
        "deviations.raise",
    ),
}

#: Roles that read across departments. Both of the non-bench offices do; the bench does not.
SUPERVISOR_ROLES: Final[frozenset[str]] = frozenset({"ADMIN", "CALIBRATION_MANAGER"})

#: Rank orders the lists on screen and decides which office outranks which. It is not a veto
#: on appointments: ``users.manage`` is the authority to appoint, and the three offices are
#: a closed set, so there is nothing above the actor to hand out.
ROLE_RANK: Final[dict[str, int]] = {"ANALYSIS": 0, "CALIBRATION_MANAGER": 1, "ADMIN": 2}

#: Retired offices. Kept only so that a legacy account (an account that existed before
#: 2.5.0 and was archived rather than deleted) resolves to *no permission at all* instead of
#: falling through to a default. A retired role can never be assigned again: the seeder
#: removes these rows and ``users.manage`` only offers ``ROLE_PERMISSIONS``.
RETIRED_ROLES: Final[frozenset[str]] = frozenset(
    {
        "VIEWER",
        "ENGINEERING_SERVICE",
        "ANALYST",
        "SUPERVISOR",
        "QA_APPROVER",
        "SYSTEM_ADMIN",
        "SUPER_ADMIN",
        "LEGACY",
    }
)


@dataclass(slots=True)
class Principal:
    """The authenticated actor, resolved from a verified JWT."""

    user_id: UUID
    username: str
    roles: list[str]
    department_id: UUID | None
    permissions: set[str] = field(default_factory=set)
    session_id: str | None = None
    #: True while the account still uses an administrator-issued password. Such a
    #: principal may read its own identity and change the password, nothing else.
    must_change_password: bool = False
    #: True when the role mandates a second factor but the account has not
    #: enrolled. Such a principal may only reach the enrolment routes.
    mfa_enrolment_required: bool = False

    @classmethod
    def build(
        cls,
        *,
        user_id: UUID,
        username: str,
        roles: list[str],
        department_id: UUID | None,
        session_id: str | None = None,
        must_change_password: bool = False,
        mfa_enrolment_required: bool = False,
    ) -> "Principal":
        perms: set[str] = set()
        for role in roles:
            perms.update(ROLE_PERMISSIONS.get(role, ()))
        return cls(
            user_id=user_id,
            username=username,
            roles=roles,
            department_id=department_id,
            permissions=perms,
            session_id=session_id,
            must_change_password=must_change_password,
            mfa_enrolment_required=mfa_enrolment_required,
        )

    # --- capability checks -------------------------------------------------
    @property
    def primary_role(self) -> str:
        return max(self.roles, key=lambda r: ROLE_RANK.get(r, 0)) if self.roles else "VIEWER"

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        if not self.has(permission):
            raise PermissionDeniedError(
                field=permission,
                details={"required": permission, "role": self.primary_role},
            )

    def is_supervisor(self) -> bool:
        return bool(set(self.roles) & SUPERVISOR_ROLES)

    @property
    def is_operator(self) -> bool:
        """True when this actor is a bench operator of the laboratory.

        The per-unit laboratory screen is reached through this property, not through
        ``calibration.run`` alone: QA and the administrators also hold that permission
        (the super administrator holds all of them), but they do not enter readings on a
        unit and must not see the laboratory gallery. A multi-role account that holds
        ANALYST or SUPERVISOR *alongside* QA stays an operator — the capability is
        additive, and the screen is one the person legitimately works on.
        """
        return bool(set(self.roles) & OPERATOR_ROLES)

    # --- department isolation (IDOR protection) ----------------------------
    def assert_department(self, target_department_id: UUID | None) -> None:
        """Not-found semantics: an out-of-scope id must never reveal existence.

        An account with **no** department (the register collects five fields and none of
        them is a department) is not confined to one: it may work on any unit of the
        catalogue, which is what lets an ANALYSIS account created today open a unit and run
        a calibration on it. Confinement applies to accounts that *have* a department —
        that is the IDOR guard, and it is unchanged. See ``app.core.scope`` for the read
        path that has to agree with this one.
        """
        if target_department_id is None:
            return
        if self.is_supervisor() or self.department_id is None:
            return
        if self.department_id != target_department_id:
            from app.core.exceptions import NotFoundError

            raise NotFoundError(
                message_ar="العنصر غير موجود أو خارج نطاق صلاحيتك",
                message_en="Resource not found or outside your scope",
            )

    def assert_can_grant(self, permission: str) -> None:
        """No user may grant a permission they do not hold (privilege escalation)."""
        if not self.has(permission):
            raise PermissionDeniedError(
                message_ar="لا يجوز منح صلاحية لا تملكها",
                message_en="You may not grant a permission you do not hold",
                field=permission,
            )

    def assert_role_assignable(self, role_code: str) -> None:
        my_rank = ROLE_RANK.get(self.primary_role, 0)
        if ROLE_RANK.get(role_code, 99) > my_rank:
            raise PermissionDeniedError(
                message_ar="لا يجوز إسناد دور أعلى من دورك",
                message_en="You may not assign a role above your own",
                field="role",
            )


def assert_segregation_of_duties(
    *, analyst_id: UUID, reviewer_id: UUID | None, qa_approver_id: UUID | None
) -> None:
    """21 CFR Part 11 — three distinct actors for one run."""
    from app.core.exceptions import SegregationOfDutiesError

    if reviewer_id is not None and reviewer_id == analyst_id:
        raise SegregationOfDutiesError(
            message_ar="فصل المهام: مشرف المختبر لا يجوز أن يكون محلل التشغيل نفسه",
            message_en="Segregation of duties: the reviewer cannot be the executing analyst",
        )
    if qa_approver_id is not None and qa_approver_id == analyst_id:
        raise SegregationOfDutiesError(
            message_ar="فصل المهام: معتمد ضمان الجودة لا يجوز أن يكون محلل التشغيل نفسه",
            message_en="Segregation of duties: the QA approver cannot be the executing analyst",
        )
    if qa_approver_id is not None and reviewer_id is not None and qa_approver_id == reviewer_id:
        raise SegregationOfDutiesError(
            message_ar="فصل المهام: معتمد ضمان الجودة لا يجوز أن يكون مشرف المختبر نفسه",
            message_en="Segregation of duties: the QA approver cannot be the technical reviewer",
        )
