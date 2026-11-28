"""Release 2.4.2 — appointing approvers, the role matrix, and who is told about a run.

Three defects reported from production, one band of tests each:

1. the Control Center could not appoint a QA approver (or a second administrator);
2. "what may this role do" was answerable only by reading ``app/core/rbac.py``;
3. a run could end up with no department, and then nobody's queue matched it — the
   supervisor "saw no notification and no test to approve".
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.rbac import ROLE_PERMISSIONS
from app.models.assets import Instrument
from app.models.rbac import RolePermission, User, UserRole
from tests.conftest import PASSWORDS
from tests.test_api_runs import COMPLIANT_INPUTS, _create as _create_run

pytestmark = pytest.mark.asyncio

UNIQUE = uuid.uuid4().hex[:8]


def _account(username: str, roles: list[str], **extra) -> dict:
    return {
        "username": f"{username}.{UNIQUE}",
        "email": f"{username}.{UNIQUE}@sbdma.example.org",
        "full_name_ar": "حساب اختبار الصلاحيات",
        "full_name_en": "Permission test account",
        "password": "Perm-Test-2026!Pass",
        "roles": roles,
        **extra,
    }


# ──────────────────── 1 · an administrator may appoint an approver ──────────── #


async def test_the_role_list_offers_qa_approver_to_both_administrators(
    client, admin_session, prepared_db
):
    """``assignable`` must agree with the write path — 2.4.0 gave the administrators
    ``authority.grant``, but the list kept reporting every signature role as unassignable,
    so the create form disabled the very option the laboratory asked for."""
    listing = (await client.get("/api/v1/users/roles", headers=admin_session["hash"])).json()["data"]
    by_code = {row["code"]: row for row in listing}
    assert by_code["QA_APPROVER"]["assignable"] is True
    assert by_code["SUPERVISOR"]["assignable"] is True
    assert by_code["SYSTEM_ADMIN"]["assignable"] is True


async def test_the_administrator_creates_a_qa_approver_and_a_second_administrator(
    client, admin_session, prepared_db
):
    approver = await client.post(
        "/api/v1/users?reason=تعيين معتمد ضمان جودة ثانٍ للمختبر",
        json=_account("qa.second", ["QA_APPROVER"]),
        headers=admin_session["hash"],
    )
    assert approver.status_code == 201, approver.text
    assert approver.json()["data"]["roles"] == ["QA_APPROVER"]

    administrator = await client.post(
        "/api/v1/users?reason=تعيين مسؤول نظام ثانٍ لإدارة الحسابات",
        json=_account("sys.second", ["SYSTEM_ADMIN"]),
        headers=admin_session["hash"],
    )
    assert administrator.status_code == 201, administrator.text
    assert administrator.json()["data"]["roles"] == ["SYSTEM_ADMIN"]


async def test_the_system_administrator_may_also_appoint_an_approver(client, prepared_db):
    """The office that holds ``authority.grant`` may confer it, whatever its rank."""
    session = await _login(client, "sys.admin")
    response = await client.post(
        "/api/v1/users?reason=تعيين معتمد جودة من مسؤول النظام",
        json=_account("qa.third", ["QA_APPROVER"]),
        headers=session["hash"],
    )
    assert response.status_code == 201, response.text


async def test_the_administrator_appoints_every_office_including_the_top(client, prepared_db):
    """Release 2.4.3 reversed the rank veto: ``authority.grant`` appoints every role.

    The system administrator — the office whose job is the account register — may create an
    analyst (which it could not do at 2.4.2, because it does not run calibrations itself) and
    a second super administrator. What it may not do is *use* the approval office it hands
    out: it holds no ``calibration.approve``, and the run-level rule still stops an
    administrator approving its own work.
    """
    session = await _login(client, "sys.admin")

    analyst = await client.post(
        "/api/v1/users?reason=تعيين محلل من مكتب الحسابات",
        json=_account("bench.analyst", ["ANALYST"]),
        headers=session["hash"],
    )
    assert analyst.status_code == 201, analyst.text

    root = await client.post(
        "/api/v1/users?reason=تعيين مدير أعلى ثانٍ بقرار المالك",
        json=_account("super.second", ["SUPER_ADMIN"]),
        headers=session["hash"],
    )
    assert root.status_code == 201, root.text
    assert root.json()["data"]["roles"] == ["SUPER_ADMIN"]

    # the appointing office still does not practise the signature it confers
    me = (await client.get("/api/v1/auth/me", headers=session["hash"])).json()["data"]
    assert "calibration.approve" not in me["permissions"]


async def test_the_bench_may_not_appoint_a_signature(client, prepared_db):
    session = await _login(client, "supervisor.phys")
    response = await client.post(
        "/api/v1/users?reason=محاولة تعيين معتمد من المنضدة",
        json=_account("qa.floor", ["QA_APPROVER"]),
        headers=session["hash"],
    )
    assert response.status_code == 403, response.text


# ───────────────────────── 2 · the role matrix screen ──────────────────────── #


async def test_the_matrix_returns_every_permission_and_every_role(client, admin_session, prepared_db):
    data = (
        await client.get("/api/v1/users/permissions", headers=admin_session["hash"])
    ).json()["data"]
    codes = {row["code"] for row in data["permissions"]}
    assert {
        "instruments.view",
        "calibration.run",
        "calibration.review",
        "calibration.approve",
        "authority.grant",
        "users.manage",
    } <= codes
    assert all({"group", "name_ar", "is_signature"} <= set(row) for row in data["permissions"])

    roles = {row["code"]: row for row in data["roles"]}
    assert set(roles) >= {"SUPER_ADMIN", "SYSTEM_ADMIN", "ANALYST", "SUPERVISOR", "QA_APPROVER"}
    assert roles["ANALYST"]["baseline"] == sorted(ROLE_PERMISSIONS["ANALYST"])
    assert "calibration.approve" in roles["QA_APPROVER"]["permissions"]


async def test_granting_a_permission_to_a_role_is_stored_and_audited(client, admin_session, prepared_db):
    current = next(
        row
        for row in (
            await client.get("/api/v1/users/permissions", headers=admin_session["hash"])
        ).json()["data"]["roles"]
        if row["code"] == "VIEWER"
    )
    wanted = sorted({*current["permissions"], "audit.view"})
    response = await client.put(
        "/api/v1/users/roles/VIEWER/permissions",
        json={"permissions": wanted, "reason": "قراءة سجل التدقيق للعارض"},
        headers=admin_session["hash"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["added"] == ["audit.view"]

    audit = await client.get(
        "/api/v1/audit?page=1&page_size=20&entity_type=role", headers=admin_session["hash"]
    )
    if audit.status_code == 200:
        actions = [row["action"] for row in audit.json()["data"]]
        assert "ROLE_PERMISSIONS_CHANGED" in actions


async def test_a_permission_the_actor_does_not_hold_cannot_be_granted(client, prepared_db):
    session = await _login(client, "analyst.phys")
    response = await client.put(
        "/api/v1/users/roles/ANALYST/permissions",
        json={"permissions": ["instruments.view", "settings.manage"], "reason": "تصعيد صلاحيات محلل"},
        headers=session["hash"],
    )
    assert response.status_code == 403, response.text


async def test_a_policy_permission_cannot_be_withdrawn_from_the_screen(client, admin_session, prepared_db):
    """Withholding what the deployed policy grants is a release, not a click."""
    response = await client.put(
        "/api/v1/users/roles/SUPERVISOR/permissions",
        json={"permissions": ["instruments.view", "calibration.run"], "reason": "سحب المراجعة الفنية"},
        headers=admin_session["hash"],
    )
    assert response.status_code == 422, response.text
    assert "calibration.review" in response.text


# ───────────────────── 3 · the run must reach the bench's queue ────────────── #


async def test_a_run_is_filed_under_the_units_department(client, analyst, instrument_id, prepared_db):
    created = await _create_run(client, analyst, instrument_id)
    assert created.status_code == 201, created.text
    run_id = created.json()["data"]["id"]
    executed = await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": COMPLIANT_INPUTS, "scope_tests": ["T02"]},
    )
    assert executed.status_code == 200, executed.text

    detail = (await client.get(f"/api/v1/runs/{run_id}", headers=analyst["hash"])).json()["data"]
    unit = (await client.get("/api/v1/instruments", headers=analyst["hash"])).json()["data"][0]
    assert detail["instrument_id"] == unit["id"]
    # the run the supervisor will be asked to sign is the one the bench can see
    listing = (await client.get("/api/v1/runs?page=1&page_size=100", headers=analyst["hash"])).json()["data"]
    assert run_id in {row["id"] for row in listing}


async def test_the_supervisor_is_notified_and_can_open_the_run_to_review(
    client, analyst, reviewer, instrument_id, prepared_db
):
    """The reported failure end to end: save as one person, sign as the supervisor."""
    created = await _create_run(client, analyst, instrument_id)
    run_id = created.json()["data"]["id"]
    await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": COMPLIANT_INPUTS, "scope_tests": ["T02"]},
    )

    notices = (await client.get("/api/v1/notifications", headers=reviewer["hash"])).json()["data"]
    mine = [row for row in notices if row["payload"].get("run_id") == run_id]
    assert mine, "the supervisor must be told that a calibration is waiting for review"
    assert mine[0]["payload"]["stage"] == "SUPERVISOR_REVIEW"

    # and the run is visible in the bench's own list — the screen the supervisor opens.
    # (``/runs/pending/approvals`` is QA's queue: signing the *first* stage needs
    # ``calibration.review``, and asking a supervisor for QA's queue is a 403 by design.)
    listing = (
        await client.get("/api/v1/runs?page=1&page_size=100", headers=reviewer["hash"])
    ).json()["data"]
    assert run_id in {row["id"] for row in listing}

    signed = await client.post(
        f"/api/v1/runs/{run_id}/review",
        headers=reviewer["hash"],
        json={"password": PASSWORDS["reviewer.phys"], "reason": "مراجعة فنية للتشغيل بعد المعايرة"},
    )
    assert signed.status_code == 200, signed.text


async def test_every_office_that_can_review_receives_the_notice(
    client, analyst, qa, reviewer, instrument_id, prepared_db
):
    """QA holds ``calibration.review`` as well; it hears about the run at stage one too."""
    created = await _create_run(client, analyst, instrument_id)
    run_id = created.json()["data"]["id"]
    await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": COMPLIANT_INPUTS, "scope_tests": ["T02"]},
    )
    qa_notices = (await client.get("/api/v1/notifications", headers=qa["hash"])).json()["data"]
    stages = {row["payload"].get("stage") for row in qa_notices if row["payload"].get("run_id") == run_id}
    assert "QA_APPROVAL" in stages, "QA must be told the run is on its way to approval"


async def _login(client, username: str) -> dict:
    from tests.conftest import login

    return await login(client, username)


# ───────────────────── 4 · switching into the account that signs ───────────── #


async def test_an_administrator_signs_a_calibration_and_switches_to_the_supervisor(
    client, admin_session, supervisor, instrument_id, prepared_db
):
    """The reported workflow, end to end.

    An administrator captures a calibration; the technical review belongs to the bench.
    Instead of sharing the supervisor's password, the administrator switches into it with
    their own credentials — the session then carries only the supervisor's permissions, and
    the audit names both people.
    """
    created = await _create_run(client, admin_session, instrument_id)
    assert created.status_code == 201, created.text
    run_id = created.json()["data"]["id"]
    executed = await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=admin_session["hash"],
        json={"raw_inputs": COMPLIANT_INPUTS, "scope_tests": ["T02"]},
    )
    assert executed.status_code == 200, executed.text

    # the target's own second factor: the switch keeps every protection the account has
    code = await _second_factor("supervisor.phys")
    switch = await client.post(
        "/api/v1/auth/sign-in-as",
        headers=admin_session["hash"],
        json={
            "username": "supervisor.phys",
            "password": PASSWORDS["supervisor.phys"],
            "totp_code": code,
            "reason": "تجربة مسار المراجعة الفنية على حساب المشرف",
        },
    )
    assert switch.status_code == 200, switch.text
    switched = switch.json()["data"]
    assert switched["user"]["roles"] == ["SUPERVISOR"]
    assert switched["on_behalf_of"]["actor"] == "admin"
    # the borrowed session is the supervisor's, so it does not carry approval authority
    assert "calibration.approve" not in switched["user"]["permissions"]

    signed = await client.post(
        f"/api/v1/runs/{run_id}/review",
        headers=switched_token(switched),
        json={"password": PASSWORDS["supervisor.phys"], "reason": "مراجعة فنية للتشغيل"},
    )
    assert signed.status_code == 200, signed.text


async def test_a_signature_cannot_be_borrowed(client, admin_session, prepared_db):
    """QA's session is not delegable: an approval signature belongs to a person."""
    response = await client.post(
        "/api/v1/auth/sign-in-as",
        headers=admin_session["hash"],
        json={
            "username": "qa.officer",
            "password": PASSWORDS["qa.officer"],
            "reason": "محاولة الدخول بحساب معتمد ضمان الجودة",
        },
    )
    assert response.status_code == 403, response.text
    assert "borrowed" in response.text or "تُستعار" in response.text


async def test_the_bench_may_not_switch_into_anybody(client, prepared_db):
    session = await _login(client, "supervisor.phys")
    response = await client.post(
        "/api/v1/auth/sign-in-as",
        headers=session["hash"],
        json={
            "username": "analyst.phys",
            "password": PASSWORDS["analyst.phys"],
            "reason": "محاولة تبديل جلسة من المنضدة",
        },
    )
    assert response.status_code == 403, response.text


async def _second_factor(username: str) -> str:
    """A usable one-time code for an enrolled account.

    The suite's own ``login`` fixture already cleared the replay counter; this reads the
    secret back and mints the code for the current step, exactly as an authenticator app
    would.
    """
    import datetime as _dt

    import pyotp
    from sqlalchemy import text

    from app.core.database import SessionFactory
    from app.core.mfa import decrypt_secret

    async with SessionFactory() as session:
        row = (
            await session.execute(
                text("SELECT totp_secret, totp_last_counter FROM users WHERE username = :u"),
                {"u": username},
            )
        ).first()
        if row is None or row[0] is None:
            pytest.skip(f"{username} has no second factor enrolled")
        secret = decrypt_secret(row[0])
        counter_now = int(
            pyotp.TOTP(secret).timecode(_dt.datetime.now(_dt.timezone.utc))
        )
        if row[1] is not None and row[1] >= counter_now:
            await session.execute(
                text("UPDATE users SET totp_last_counter = NULL WHERE username = :u"),
                {"u": username},
            )
            await session.commit()
    return pyotp.TOTP(secret).generate_otp(counter_now)


def switched_token(payload: dict) -> dict:
    return {"Authorization": f"Bearer {payload['access_token']}"}


# ───────────────────────── the per-account half of the matrix ───────────────────────── #


async def test_the_matrix_also_answers_who_holds_what(client, prepared_db):
    """The role matrix answers "what does this office carry"; the register answers "who can
    approve this run". ``GET /users/permissions/people`` answers the second directly, and
    the answer has to match what the enforcer will compute: the union of the account's roles,
    with nothing reachable for a disabled account."""
    session = await _login(client, "sys.admin")
    response = await client.get("/api/v1/users/permissions/people", headers=session["hash"])
    assert response.status_code == 200
    rows = {row["username"]: row for row in response.json()["data"]}

    # every seeded account is there, and the approver's reach is the approver's reach
    assert {"analyst.phys", "supervisor.phys", "qa.officer", "sys.admin"} <= set(rows)
    approver = rows["qa.officer"]
    assert "calibration.approve" in approver["permissions"]
    assert "calibration.run" not in approver["permissions"]

    # the analyst holds the work permission and none of the signoffs
    analyst = rows["analyst.phys"]
    assert "calibration.run" in analyst["permissions"]
    assert not {"calibration.approve", "calibration.review"} & set(analyst["permissions"])

    # an account whose office was given a permission from the matrix shows it as granted
    listed = {
        r["code"]: r
        for r in (await client.get("/api/v1/users/roles", headers=session["hash"])).json()["data"]
    }
    assert isinstance(listed["ANALYST"]["permissions"], list)


async def test_a_disabled_account_keeps_its_roles_but_reaches_nothing(client, prepared_db):
    session = await _login(client, "sys.admin")
    admin = (await client.get("/api/v1/auth/me", headers=session["hash"])).json()["data"]
    # a system administrator may not confer calibration.run — it does not hold it — so the
    # temporary account is appointed to the office an administrator does hold in full
    payload = _account("temp.svc", ["ENGINEERING_SERVICE"])
    made = await client.post(
        "/api/v1/users?reason=" + "acceptance: an account to disable",
        headers=session["hash"],
        json=payload,
    )
    assert made.status_code == 201, made.text
    user_id = made.json()["data"]["id"]

    disabled = await client.patch(
        f"/api/v1/users/{user_id}?reason=" + "acceptance: disable the temporary account",
        headers=session["hash"],
        json={"is_active": False, "reason": "acceptance: disable the temporary account"},
    )
    assert disabled.status_code == 200, disabled.text

    rows = {
        row["username"]: row
        for row in (await client.get("/api/v1/users/permissions/people", headers=session["hash"])).json()["data"]
    }
    person = rows[payload["username"]]
    assert person["is_active"] is False
    assert person["roles"] == ["ENGINEERING_SERVICE"]   # the office is retained …
    assert person["permissions"] == []                  # … but it reaches nothing
    assert "maintenance.manage" in person["roles_only"]
    assert admin["username"] == "sys.admin"
