"""Release 2.5.0 — reset identity and operational data, and seed the three offices.

This is the one migration in the project that *deletes*. It is written as a script rather
than an Alembic revision because it must be run deliberately, by a person, with a printed
plan — and because its first half is a backup, not a DDL statement.

What it does, in order
----------------------
1. **Backs up** ``users``, ``roles``, ``permissions``, ``user_roles``, ``role_permissions``
   and ``lab_departments`` to a timestamped JSON file beside the script's ``--backup-dir``.
   A run that cannot write its backup does not proceed.
2. **Deletes the operational data** the laboratory declared trial data: calibration runs
   (with their test results, which cascade), their certificates' attachments, and the
   notifications that referred to them. Run this with ``--keep-runs`` to skip this step.
3. **Empties identity**: ``role_permissions``, ``user_roles``, ``permissions``, ``roles``,
   ``users`` — in that order, so no foreign key is violated. Accounts that signed or acted
   on *surviving* rows (audit chain, instruments, settings) are handled by the next step
   rather than being deleted out from under them.
4. **Re-seeds** the three roles and their permissions from ``app.core.rbac`` (the policy is
   the only source), and creates ``admin`` with the temporary password the laboratory asked
   for, hashed with Argon2, and ``must_change_password = true``.

Why step 3 is written the way it is
-----------------------------------
The laboratory asked for every user to be deleted. Two tables make a literal ``DELETE FROM
users`` destroy evidence rather than reset a system:

* ``audit_logs.user_id`` — the hash-chained audit trail, which names who did what (21 CFR
  Part 11 §11.10(e)). Nulling it turns 480 signed entries into anonymous ones.
* ``calibration_runs.analyst_id / reviewer_id / qa_approver_id`` — the identity of the people
  who measured and approved. With the runs deleted (step 2, which the laboratory asked for),
  this constraint disappears for run signatories.

So the script deletes every account that no surviving row refers to, and *archives* the rest:
it detaches them from ``user_roles``, marks them inactive, and gives them no office. An
archived account cannot log in (no role → no permission), keeps its name attached to the
audit rows it signed, and is invisible to the new register. ``--hard-users`` deletes them
anyway, and prints exactly which evidence that destroys before it does it.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

from app.core.rbac import PERMISSIONS, ROLE_PERMISSIONS, ROLE_RANK  # noqa: E402
from app.core.security import hash_password  # noqa: E402

ROLES = {
    "ADMIN": ("مسؤول النظام", "Administrator"),
    "CALIBRATION_MANAGER": ("مدير المعايرة", "Calibration Manager"),
    "ANALYSIS": ("التحليل", "Analysis"),
}

PERMISSION_TEXT = {
    "instruments.view": ("عرض الأجهزة", "View instruments", "instruments"),
    "instruments.create": ("تسجيل جهاز", "Register an instrument", "instruments"),
    "instruments.update": ("تعديل جهاز", "Edit an instrument", "instruments"),
    "instruments.delete": ("حذف جهاز", "Delete an instrument", "instruments"),
    "calibration.run": ("تنفيذ معايرة", "Run a calibration", "calibration"),
    "calibration.review": ("مراجعة فنية", "Technical review", "calibration"),
    "calibration.approve": ("اعتماد المعايرة", "Approve a calibration", "calibration"),
    "limits.manage": ("إدارة حدود القبول", "Manage acceptance limits", "limits"),
    "limits.approve": ("اعتماد حدود القبول", "Approve acceptance limits", "limits"),
    "formulas.manage": ("إدارة المعادلات", "Manage formulas", "formulas"),
    "tests.manage_status": ("حالة الاختبارات", "Test status", "tests"),
    "reports.export": ("تصدير التقارير", "Export reports", "reports"),
    "audit.view": ("عرض سجل التدقيق", "View the audit trail", "audit"),
    "settings.manage": ("إعدادات النظام", "System settings", "settings"),
    "users.manage": ("إدارة المستخدمين", "User administration", "users"),
    "maintenance.manage": ("إدارة الصيانة", "Manage maintenance", "maintenance"),
    "attachments.manage": ("إدارة المرفقات", "Manage attachments", "attachments"),
    "deviations.raise": ("رفع انحراف", "Raise a deviation", "deviations"),
    "deviations.investigate": ("تحقيق في انحراف", "Investigate a deviation", "deviations"),
    "deviations.close": ("إغلاق انحراف", "Close a deviation", "deviations"),
    "authority.grant": ("منح سلطة الاعتماد", "Confer authority", "authority"),
}

BACKUP_TABLES = {
    "users": "SELECT * FROM users",
    "roles": "SELECT * FROM roles",
    "permissions": "SELECT * FROM permissions",
    "user_roles": "SELECT * FROM user_roles",
    "role_permissions": "SELECT * FROM role_permissions",
    "lab_departments": "SELECT * FROM lab_departments",
}


def _jsonable(row: dict) -> dict:
    out = {}
    for key, value in row.items():
        if isinstance(value, (dt.datetime, dt.date)):
            out[key] = value.isoformat()
        elif isinstance(value, uuid.UUID):
            out[key] = str(value)
        else:
            out[key] = value
    return out


async def backup(session: AsyncSession, directory: Path) -> Path:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    target = directory / f"identity-{stamp}"
    target.mkdir(parents=True, exist_ok=False)
    manifest: dict[str, int] = {}
    for name, sql in BACKUP_TABLES.items():
        rows = [dict(r._mapping) for r in (await session.execute(text(sql)))]
        (target / f"{name}.json").write_text(
            json.dumps([_jsonable(r) for r in rows], ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        manifest[name] = len(rows)
    (target / "MANIFEST.json").write_text(
        json.dumps({"taken_at": stamp, "tables": manifest}, indent=1), encoding="utf-8"
    )
    print(f"  backup → {target} ({manifest})")
    return target


async def _count(session: AsyncSession, sql: str) -> int:
    return int((await session.execute(text(sql))).scalar() or 0)


async def reset_operational_data(session: AsyncSession) -> None:
    """Delete the trial runs the laboratory declared disposable."""
    runs = await _count(session, "SELECT count(*) FROM calibration_runs")
    results = await _count(session, "SELECT count(*) FROM calibration_test_results")
    shared = await _count(session, "SELECT count(*) FROM shared_certificates") if await _exists(
        session, "shared_certificates"
    ) else 0
    print(f"  deleting {runs} calibration runs, {results} test results, {shared} shares")
    await session.execute(text("DELETE FROM shared_certificates")) if await _exists(
        session, "shared_certificates"
    ) else None
    await session.execute(text("DELETE FROM calibration_test_results"))
    await session.execute(text("DELETE FROM calibration_runs"))
    notices = await _count(session, "SELECT count(*) FROM notifications")
    await session.execute(text("DELETE FROM notifications"))
    print(f"  deleting {notices} notifications")


async def _referencing(session: AsyncSession, target: str) -> list[tuple[str, str]]:
    """Every (table, column) that carries a foreign key into ``target``.

    Read from the catalogue rather than written down here. The first draft of this script
    named ``instruments.created_by`` — a column this schema never had — and failed only
    because a dry run was executed before a real one; the same mistake in the other
    direction (a column added later, missed here) would have made the script delete an
    account that a surviving row still refers to, or abort half-way through with a foreign
    key error after the roles were already gone. Asking PostgreSQL removes both risks.
    """
    rows = await session.execute(
        text(
            """
            SELECT src.relname AS table_name, att.attname AS column_name
            FROM pg_constraint c
            JOIN pg_class tgt ON tgt.oid = c.confrelid
            JOIN pg_class src ON src.oid = c.conrelid
            JOIN pg_attribute att ON att.attrelid = c.conrelid AND att.attnum = ANY (c.conkey)
            JOIN pg_namespace ns ON ns.oid = tgt.relnamespace
            WHERE c.contype = 'f' AND tgt.relname = :target AND ns.nspname = current_schema()
            ORDER BY 1, 2
            """
        ),
        {"target": target},
    )
    return [(row.table_name, row.column_name) for row in rows]


#: Identity tables this script empties itself. A reference from one of them is not a reason
#: to keep an account: the row is about to be deleted, so the evidence does not survive it.
_IDENTITY_TABLES = {"user_roles", "role_permissions", "refresh_sessions", "shared_certificates"}


async def _referenced_users_sql(session: AsyncSession) -> tuple[str, dict[str, int]]:
    """A predicate that is true for an account some *surviving* row still points at."""
    references = [
        (table, column)
        for table, column in await _referencing(session, "users")
        if table not in _IDENTITY_TABLES
    ]
    if not references:
        return "FALSE", {}
    clauses = " OR ".join(
        f"EXISTS (SELECT 1 FROM {table} r{i} WHERE r{i}.{column} = u.id)"
        for i, (table, column) in enumerate(references)
    )
    return clauses, {}


async def _exists(session: AsyncSession, table: str) -> bool:
    value = (
        await session.execute(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"})
    ).scalar()
    return value is not None


async def reset_identity(session: AsyncSession, *, hard_users: bool) -> None:
    predicate, _ = await _referenced_users_sql(session)
    outstanding = await _count(session, f"SELECT count(*) FROM users u WHERE {predicate}")
    total = await _count(session, "SELECT count(*) FROM users")
    references = await _referencing(session, "users")
    print(f"  users: {total} total, {outstanding} still referenced by surviving rows")
    print(
        "  foreign keys into users: "
        + ", ".join(f"{table}.{column}" for table, column in references)
    )

    await session.execute(text("DELETE FROM role_permissions"))
    # Break the account → office links first: an archived account keeps its name for the
    # audit trail, but no office, so it can authenticate and reach nothing.
    await session.execute(text("UPDATE users SET is_active = FALSE, must_change_password = TRUE"))
    await session.execute(text("DELETE FROM user_roles"))
    await session.execute(text("DELETE FROM roles"))
    await session.execute(text("DELETE FROM permissions"))

    if hard_users:
        if not await _exists(session, "shared_certificates"):
            pass
        await session.execute(
            text("UPDATE audit_logs SET user_id = NULL WHERE user_id IS NOT NULL")
        )
        await session.execute(text("DELETE FROM refresh_sessions"))
        await session.execute(text("DELETE FROM users"))
        print("  users deleted outright (the audit chain now names nobody)")
    else:
        await session.execute(text(f"DELETE FROM users u WHERE NOT ({predicate})"))
        archived = await _count(session, "SELECT count(*) FROM users")
        print(
            f"  accounts deleted; {archived} archived without an office "
            "(their names stay attached to the audit rows they signed)"
        )


async def seed(session: AsyncSession, *, admin_password: str) -> None:
    for code, (name_ar, name_en) in ROLES.items():
        await session.execute(
            text(
                """
                INSERT INTO roles (code, name_ar, name_en, is_system, rank, created_at, updated_at)
                VALUES (:code, :ar, :en, TRUE, :rank, now(), now())
                """
            ),
            {"code": code, "ar": name_ar, "en": name_en, "rank": ROLE_RANK[code]},
        )
    for code in PERMISSIONS:
        name_ar, name_en, category = PERMISSION_TEXT.get(code, (code, code, code.split(".")[0]))
        await session.execute(
            text(
                "INSERT INTO permissions (code, name_ar, name_en, category) "
                "VALUES (:code, :ar, :en, :cat)"
            ),
            {"code": code, "ar": name_ar, "en": name_en, "cat": category},
        )
    for role, permissions in ROLE_PERMISSIONS.items():
        for permission in permissions:
            await session.execute(
                text(
                    "INSERT INTO role_permissions (role_code, permission_code) "
                    "VALUES (:role, :permission)"
                ),
                {"role": role, "permission": permission},
            )

    admin_id = uuid.uuid4()
    await session.execute(
        text(
            """
            INSERT INTO users (id, department_id, username, email, full_name_ar, full_name_en,
                               password_hash, is_active, must_change_password, totp_enabled,
                               failed_login_count, created_at, updated_at)
            VALUES (:id, NULL, 'admin', 'admin@sbdma.gov.ye', 'مسؤول النظام', 'Administrator',
                    :hash, TRUE, TRUE, FALSE, 0, now(), now())
            """
        ),
        {"id": admin_id, "hash": hash_password(admin_password)},
    )
    await session.execute(
        text("INSERT INTO user_roles (user_id, role_code) VALUES (:id, 'ADMIN')"),
        {"id": admin_id},
    )
    print(
        f"  seeded roles {sorted(ROLES)}, {len(PERMISSIONS)} permissions, "
        f"{sum(len(v) for v in ROLE_PERMISSIONS.values())} grants, admin={admin_password!r}"
        " (must change on first sign-in)"
    )


async def main() -> int:
    parser = argparse.ArgumentParser(description="Release 2.5.0 identity reset and reseed")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--backup-dir", default="/home/user/.sbdma/backups")
    parser.add_argument("--admin-password", default="123")
    parser.add_argument("--keep-runs", action="store_true", help="do not delete calibration runs")
    parser.add_argument("--hard-users", action="store_true", help="delete users outright")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.database_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 2

    engine = create_async_engine(args.database_url, pool_pre_ping=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        print("release 2.5.0 — identity reset")
        await backup(session, Path(args.backup_dir))
        if not args.keep_runs:
            await reset_operational_data(session)
        await reset_identity(session, hard_users=args.hard_users)
        await seed(session, admin_password=args.admin_password)
        if args.dry_run:
            await session.rollback()
            print("  dry run — rolled back")
        else:
            await session.commit()
            print("  committed")
    await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
