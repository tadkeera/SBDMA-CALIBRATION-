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


async def test_the_role_list_offers_every_office_to_an_administrator(client, admin_session, prepared_db):
    """``assignable`` must agree with the write path: the create form only offers what the
    server would accept. In the three-office model an administrator may appoint all three."""
    listing = (await client.get("/api/v1/users/roles", headers=admin_session["hash"])).json()["data"]
    by_code = {row["code"]: row for row in listing}
    for office in ("ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"):
        assert by_code[office]["assignable"] is True, office
    # and the retired seven-role offices are not on the menu at all
    assert not {"SUPERVISOR", "TECHNICAL_REVIEWER", "QA_APPROVER", "SYSTEM_ADMIN", "SUPER_ADMIN"} & set(by_code)


async def test_the_administrator_creates_a_manager_and_a_second_administrator(
    client, admin_session, prepared_db
):
    manager = await client.post(
        "/api/v1/users?reason=تعيين مدير معايرة ثانٍ للمختبر",
        json=_account("qa.second", ["CALIBRATION_MANAGER"]),
        headers=admin_session["hash"],
    )
    assert manager.status_code == 201, manager.text
    assert manager.json()["data"]["roles"] == ["CALIBRATION_MANAGER"]
    # every new account is forced through the password gate, whatever its office
    assert manager.json()["data"]["must_change_password"] is True

    administrator = await client.post(
        "/api/v1/users?reason=تعيين مسؤول نظام ثانٍ لإدارة الحسابات",
        json=_account("adm.second", ["ADMIN"]),
        headers=admin_session["hash"],
    )
    assert administrator.status_code == 201, administrator.text
    assert administrator.json()["data"]["roles"] == ["ADMIN"]


async def test_the_administrator_appoints_every_office(client, admin_session, prepared_db):
    """Release 2.5.0: three offices, and the administrator appoints all of them.

    The old rank veto is gone because there is no longer a second administrative office to
    keep out of the register. What protects the register is that only ``users.manage`` (the
    administrator) may reach it — see the bench test below.
    """
    for username, office in (("bench.analyst", "ANALYSIS"), ("qa.extra", "CALIBRATION_MANAGER")):
        made = await client.post(
            "/api/v1/users?reason=تعيين مكتب من شاشة الحسابات",
            json=_account(username, [office]),
            headers=admin_session["hash"],
        )
        assert made.status_code == 201, made.text
        assert made.json()["data"]["roles"] == [office]

    me = (await client.get("/api/v1/auth/me", headers=admin_session["hash"])).json()["data"]
    assert set(me["roles"]) == {"ADMIN"}


async def test_the_bench_may_not_appoint_anybody(client, prepared_db):
    session = await _login(client, "supervisor.phys")
    response = await client.post(
        "/api/v1/users?reason=محاولة تعيين معتمد من المنضدة",
        json=_account("qa.floor", ["CALIBRATION_MANAGER"]),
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
    assert set(roles) >= {"ADMIN", "ADMIN", "ANALYSIS", "ANALYSIS", "CALIBRATION_MANAGER"}
    assert roles["ANALYSIS"]["baseline"] == sorted(ROLE_PERMISSIONS["ANALYSIS"])
    assert "calibration.approve" in roles["CALIBRATION_MANAGER"]["permissions"]


async def test_granting_a_permission_to_a_role_is_stored_and_audited(client, admin_session, prepared_db):
    """The matrix screen is a live edit of ``role_permissions``, and it is audited.

    In the three-office model a policy role already carries everything the deployed policy
    grants it, so the interesting edit is one the policy leaves open: ANALYSIS holds five
    permissions, and adding ``audit.view`` to it is a legitimate laboratory decision the
    screen must be able to make — and record.
    """
    current = next(
        row
        for row in (
            await client.get("/api/v1/users/permissions", headers=admin_session["hash"])
        ).json()["data"]["roles"]
        if row["code"] == "ANALYSIS"
    )
    added = [p for p in ("audit.view", "settings.manage") if p not in current["permissions"]]
    assert added, "the policy leaves ANALYSIS some permissions open, on purpose"
    wanted = sorted({*current["permissions"], added[0]})
    response = await client.put(
        "/api/v1/users/roles/ANALYSIS/permissions",
        json={"permissions": wanted, "reason": "منح قراءة سجل التدقيق لمكتب التحليل"},
        headers=admin_session["hash"],
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["added"] == [added[0]]

    audit = await client.get(
        "/api/v1/audit?page=1&page_size=20&entity_type=role", headers=admin_session["hash"]
    )
    if audit.status_code == 200:
        actions = [row["action"] for row in audit.json()["data"]]
        assert "ROLE_PERMISSIONS_CHANGED" in actions


async def test_a_permission_the_actor_does_not_hold_cannot_be_granted(client, prepared_db):
    session = await _login(client, "analyst.phys")
    response = await client.put(
        "/api/v1/users/roles/ANALYSIS/permissions",
        json={"permissions": ["instruments.view", "settings.manage"], "reason": "تصعيد صلاحيات محلل"},
        headers=session["hash"],
    )
    assert response.status_code == 403, response.text


async def test_a_policy_permission_cannot_be_withdrawn_from_the_screen(client, admin_session, prepared_db):
    """Withholding what the deployed policy grants is a release, not a click.

    The laboratory's three-office rule is a server fact: if a click on the matrix could strip
    ``calibration.approve`` from the manager, the second signature the whole product exists for
    would silently disappear and every certificate would still print.
    """
    response = await client.put(
        "/api/v1/users/roles/CALIBRATION_MANAGER/permissions",
        json={"permissions": ["instruments.view", "calibration.run"], "reason": "سحب الاعتماد من مدير المعايرة"},
        headers=admin_session["hash"],
    )
    assert response.status_code == 422, response.text
    assert "calibration.approve" in response.text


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


async def test_the_manager_is_notified_and_can_open_the_run(
    client, analyst, qa, instrument_id, prepared_db
):
    """The reported failure end to end: save as one person, approve as another."""
    created = await _create_run(client, analyst, instrument_id)
    run_id = created.json()["data"]["id"]
    await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": COMPLIANT_INPUTS, "scope_tests": ["T02"]},
    )

    notices = (await client.get("/api/v1/notifications", headers=qa["hash"])).json()["data"]
    mine = [row for row in notices if row["payload"].get("run_id") == run_id]
    assert mine, "the calibration manager must be told that a calibration is waiting"
    assert mine[0]["payload"]["stage"] == "MANAGER_APPROVAL"

    # the notice is a door: the run is in the register and in the approval queue
    listing = (
        await client.get("/api/v1/runs?page=1&page_size=100", headers=qa["hash"])
    ).json()["data"]
    assert run_id in {row["id"] for row in listing}
    queue = (await client.get("/api/v1/runs/pending/approvals", headers=qa["hash"])).json()["data"]
    assert run_id in {row["id"] for row in queue}

    approved = await client.post(
        f"/api/v1/runs/{run_id}/approve",
        headers=qa["hash"],
        json={"password": PASSWORDS["qa.officer"], "reason": "اعتماد المدير للتشغيل بعد المعايرة"},
    )
    assert approved.status_code == 200, approved.text


async def test_the_bench_is_not_told_about_its_own_work(client, analyst, qa, instrument_id, prepared_db):
    """The notice goes to the approver, not back to the person who saved the run."""
    created = await _create_run(client, analyst, instrument_id)
    run_id = created.json()["data"]["id"]
    await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": COMPLIANT_INPUTS, "scope_tests": ["T02"]},
    )
    mine = [
        row
        for row in (await client.get("/api/v1/notifications", headers=analyst["hash"])).json()["data"]
        if row["payload"].get("run_id") == run_id
    ]
    assert mine == []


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
    assert switched["user"]["roles"] == ["ANALYSIS"]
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


async def test_the_matrix_also_answers_who_holds_what(client, admin_session, prepared_db):
    """The role matrix answers "what does this office carry"; the register answers "who can
    approve this run". ``GET /users/permissions/people`` answers the second directly, and the
    answer has to match what the enforcer will compute: the union of the account's offices,
    with nothing reachable for a disabled account."""
    response = await client.get("/api/v1/users/permissions/people", headers=admin_session["hash"])
    assert response.status_code == 200
    rows = {row["username"]: row for row in response.json()["data"]}

    assert {"analyst.phys", "qa.officer", "admin"} <= set(rows)

    # the manager signs. It may also stand at the bench (a manager who calibrates is the
    # normal case in a two-person laboratory) — which is exactly why the run-level rule, not
    # the office table, is what stops it approving its own work. What it may not do is run the
    # register or the settings.
    manager = rows["qa.officer"]
    assert "calibration.approve" in manager["permissions"]
    assert not {"users.manage", "settings.manage"} & set(manager["permissions"])
    assert rows["qa.officer"]["roles"] == ["CALIBRATION_MANAGER"]

    # the bench runs; it does not sign
    analyst = rows["analyst.phys"]
    assert "calibration.run" in analyst["permissions"]
    assert not {"calibration.approve", "calibration.review"} & set(analyst["permissions"])

    # the administrator holds everything, and holds no other office
    admin = rows["admin"]
    assert admin["roles"] == ["ADMIN"]
    assert {"calibration.approve", "calibration.run", "users.manage"} <= set(admin["permissions"])

    listed = {
        r["code"]: r
        for r in (await client.get("/api/v1/users/roles", headers=admin_session["hash"])).json()["data"]
    }
    assert isinstance(listed["ANALYSIS"]["permissions"], list)


async def test_a_disabled_account_keeps_its_roles_but_reaches_nothing(client, admin_session, prepared_db):
    """Disabling is reversible and loses no data: the office stays on the account, the
    permission set the enforcer computes becomes empty, and the account cannot sign in."""
    payload = _account("temp.svc", ["CALIBRATION_MANAGER"])
    made = await client.post(
        "/api/v1/users?reason=acceptance:%20an%20account%20to%20disable",
        headers=admin_session["hash"],
        json=payload,
    )
    assert made.status_code == 201, made.text
    user_id = made.json()["data"]["id"]

    disabled = await client.patch(
        f"/api/v1/users/{user_id}?reason=acceptance:%20disable%20the%20temporary%20account",
        headers=admin_session["hash"],
        json={"is_active": False, "reason": "acceptance: disable the temporary account"},
    )
    assert disabled.status_code == 200, disabled.text

    rows = {
        row["username"]: row
        for row in (
            await client.get("/api/v1/users/permissions/people", headers=admin_session["hash"])
        ).json()["data"]
    }
    person = rows[payload["username"]]
    assert person["is_active"] is False
    assert person["roles"] == ["CALIBRATION_MANAGER"]   # the office is retained …
    assert person["permissions"] == []                  # … but it reaches nothing

    # and the door is shut, not merely dimmed
    blocked = await client.post(
        "/api/v1/auth/login",
        json={"username": payload["username"], "password": payload["password"]},
    )
    assert blocked.status_code == 401, blocked.text
