"""Seed the initial user set.

Passwords are taken from environment variables when provided; otherwise a
random password is generated and printed once. A hard-coded default password is
never written.

The ``must_change_password`` flag is honoured by the API: a flagged principal may
only read its own identity and change the password. Seeded accounts therefore
default to *not* flagged, so a development instance is usable immediately. Set
``SBDMA_SEED_FORCE_PASSWORD_CHANGE=1`` to seed them the way a real deployment
would hand them out — the first sign-in then only opens the change-password
screen.
"""

from __future__ import annotations

import os
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.rbac import LabDepartment, Role, User

FORCE_PASSWORD_CHANGE = os.environ.get("SBDMA_SEED_FORCE_PASSWORD_CHANGE", "0") == "1"

#: The demo set for a *fresh* development database, expressed in the three offices of release
#: 2.5.0. The usernames are unchanged so the documents, screenshots and reports written for
#: earlier releases still name a real account; what changed is the office each one holds.
#:
#: ``qa.officer`` and ``qa.manager`` are Calibration Managers (they approve), the two
#: analysts hold Analysis (they measure), and ``supervisor.phys`` / ``reviewer.phys`` read and
#: measure like an analyst — the three-office model has no separate reviewer office, so a
#: "supervisor" in this seed set is a senior analyst. ``sys.admin`` is the second
#: Administrator, which is what the laboratory asked a system administrator to be.
SEED_USERS = (
    ("admin", "admin@sbdma.gov.ye", "مسؤول النظام", "Administrator", "QA", "ADMIN", "SBDMA_ADMIN_PASSWORD"),
    ("sys.admin", "sys.admin@sbdma.gov.ye", "مسؤول النظام — ثانٍ", "Administrator (second)", "QA", "ADMIN", "SBDMA_SYSADMIN_PASSWORD"),
    ("qa.manager", "qa.manager@sbdma.gov.ye", "مدير المعايرة", "Calibration Manager", "QA", "CALIBRATION_MANAGER", "SBDMA_QA_MANAGER_PASSWORD"),
    ("qa.officer", "qa.officer@sbdma.gov.ye", "مدير المعايرة — ثانٍ", "Calibration Manager (second)", "QA", "CALIBRATION_MANAGER", "SBDMA_QA_OFFICER_PASSWORD"),
    ("supervisor.phys", "supervisor.phys@sbdma.gov.ye", "محلل أول — الفيزياء", "Senior Analyst — Physics", "PHYS", "ANALYSIS", "SBDMA_SUPERVISOR_PASSWORD"),
    ("analyst.phys", "analyst.phys@sbdma.gov.ye", "محلل مختبر الفيزياء", "Physics Lab Analyst", "PHYS", "ANALYSIS", "SBDMA_ANALYST_PASSWORD"),
    ("analyst.chem", "analyst.chem@sbdma.gov.ye", "محلل مختبر الكيمياء", "Chemistry Lab Analyst", "CHEM", "ANALYSIS", "SBDMA_ANALYST2_PASSWORD"),
    ("reviewer.phys", "reviewer.phys@sbdma.gov.ye", "محلل أول — الفيزياء (ثانٍ)", "Senior Analyst — Physics (second)", "PHYS", "ANALYSIS", "SBDMA_REVIEWER_PASSWORD"),
    ("technician", "technician@sbdma.gov.ye", "فني صيانة — بصلاحية تحليل", "Maintenance Technician (analysis)", "PHYS", "ANALYSIS", "SBDMA_TECHNICIAN_PASSWORD"),
    ("viewer", "viewer@sbdma.gov.ye", "محلل — قراءة فقط", "Analyst (read-only)", "QA", "ANALYSIS", "SBDMA_VIEWER_PASSWORD"),
)

CREDENTIALS_FILE = os.environ.get("SBDMA_CREDENTIALS_FILE", "/tmp/sbdma-seed-credentials.txt")


async def seed_users(session: AsyncSession) -> dict[str, int]:
    created = {"users": 0}
    generated: list[str] = []

    departments = {
        d.code: d.id for d in (await session.execute(select(LabDepartment))).scalars().all()
    }
    roles = {r.code for r in (await session.execute(select(Role))).scalars().all()}

    for username, email, name_ar, name_en, dept, role_code, env_key in SEED_USERS:
        exists = (
            await session.execute(select(User).where(User.username == username))
        ).scalar_one_or_none()
        if exists is not None:
            continue
        if role_code not in roles:
            raise RuntimeError(f"role {role_code} must be seeded before users")
        password = os.environ.get(env_key)
        password_was_generated = not password
        if password_was_generated:
            password = secrets.token_urlsafe(18)
            generated.append(f"{username}\t{password}")
        role = await session.get(Role, role_code)
        user = User(
            id=uuid.uuid4(),
            department_id=departments.get(dept),
            username=username,
            email=email,
            full_name_ar=name_ar,
            full_name_en=name_en,
            password_hash=hash_password(password),
            is_active=True,
            # an environment-supplied password is a deliberate dev choice; a
            # generated one was never seen by the operator and must be replaced
            must_change_password=FORCE_PASSWORD_CHANGE or password_was_generated,
        )
        user.roles = [role]
        session.add(user)
        created["users"] += 1

    await session.flush()

    if generated:
        with open(CREDENTIALS_FILE, "w", encoding="utf-8") as fh:
            fh.write("# SBDMA initial credentials — delete after first sign-in\n")
            fh.write("# username\tpassword\n")
            fh.write("\n".join(generated) + "\n")
        os.chmod(CREDENTIALS_FILE, 0o600)
        created["credentials_file_written"] = 1

    return created
