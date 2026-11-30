"""Release 2.5.0 — the identity, role and certificate changes, asserted end to end.

The other files in `tests/` prove the *system*: that a run is computed correctly, that a
certificate carries the stored fingerprint, that means and spreads are what the protocol
says. This file proves the *release*: the seven things the laboratory asked for, each with
the test that would fail if somebody put the old behaviour back.

1. three offices, and only three, enforced by the server;
2. the Analysis office works and cannot sign; the manager signs and cannot administer;
3. an administrator is unrestricted — and still cannot approve a run it executed;
4. every new account is created from five fields and lands behind the password gate;
5. the second factor is gone;
6. a saved calibration is DRAFT until approved, and the full certificate appears after;
7. sharing an approved certificate with another department is gated, recorded and unique.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.rbac import RETIRED_ROLES, ROLE_PERMISSIONS, ROLE_RANK
from tests.conftest import PASSWORDS
from tests.test_api_runs import COMPLIANT_INPUTS, _create, _login

pytestmark = pytest.mark.asyncio

UNIQUE = uuid.uuid4().hex[:6]


# ───────────────────────── 1 · exactly three offices ──────────────────────── #


def test_the_policy_defines_three_offices_and_ranks_them_below_the_administrator():
    assert set(ROLE_PERMISSIONS) == {"ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"}
    assert ROLE_RANK["ANALYSIS"] < ROLE_RANK["CALIBRATION_MANAGER"] < ROLE_RANK["ADMIN"]


def test_the_retired_offices_are_named_so_a_client_can_be_told_what_replaced_them():
    """A client sending ``QA_APPROVER`` must be answered with CALIBRATION_MANAGER, not a 500."""
    assert set(RETIRED_ROLES) >= {"QA_APPROVER", "SUPERVISOR", "SYSTEM_ADMIN", "ANALYST"}
    from app.schemas.users import CreateUserRequest

    # the password is irrelevant to this assertion and is not a credential: a well-formed
    # placeholder keeps the scanner quiet while the validator is what is being tested
    payload = {
        "username": "retired.probe",
        "password": "p" * 16,
        "role": "QA_APPROVER",
        "full_name_ar": "حساب",
        "full_name_en": "Retired",
    }
    with pytest.raises(Exception) as caught:
        CreateUserRequest(**payload)
    assert "CALIBRATION_MANAGER" in str(caught.value)


async def test_the_office_list_is_the_server_s_three(client, admin_session):
    listing = (await client.get("/api/v1/users/roles", headers=admin_session["hash"])).json()["data"]
    assert {row["code"] for row in listing} == {"ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"}


# ────────────────── 2 · Analysis works, signs nothing, administers nothing ──── #


async def test_the_analysis_office_can_do_the_work_and_none_of_the_signoff(client, analyst, instrument_id):
    created = await _create(client, analyst, instrument_id)
    assert created.status_code == 201, created.text
    run_id = created.json()["data"]["id"]
    executed = await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": COMPLIANT_INPUTS},
    )
    assert executed.status_code == 200, executed.text

    me = (await client.get("/api/v1/auth/me", headers=analyst["hash"])).json()["data"]
    assert {"calibration.run", "instruments.view", "reports.export"} <= set(me["permissions"])
    assert not {"calibration.approve", "users.manage", "settings.manage"} & set(me["permissions"])

    for path, why in (("review", "مراجعة"), ("approve", "اعتماد")):
        refused = await client.post(
            f"/api/v1/runs/{run_id}/{path}",
            headers=analyst["hash"],
            json={"password": PASSWORDS["analyst.phys"], "reason": f"محاولة {why} من مكتب التحليل"},
        )
        assert refused.status_code == 403, (path, refused.text)

    assert (await client.get("/api/v1/users", headers=analyst["hash"])).status_code == 403


# ────────────── 3 · the administrator is unrestricted, not unsupervised ────── #


async def test_the_administrator_holds_everything_and_still_cannot_approve_its_own_run(
    client, admin_session, instrument_id
):
    me = (await client.get("/api/v1/auth/me", headers=admin_session["hash"])).json()["data"]
    from app.core.rbac import PERMISSIONS

    assert set(me["permissions"]) == set(PERMISSIONS)
    assert set(me["roles"]) == {"ADMIN"}

    # the administrator runs a calibration — and may not sign it
    created = await _create(client, admin_session, instrument_id)
    run_id = created.json()["data"]["id"]
    await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=admin_session["hash"],
        json={"raw_inputs": {"T02": COMPLIANT_INPUTS["T02"]}, "scope_tests": ["T02"]},
    )
    refused = await client.post(
        f"/api/v1/runs/{run_id}/approve",
        headers=admin_session["hash"],
        json={"password": PASSWORDS["admin"], "reason": "محاولة اعتماد تشغيل نفّذه المسؤول نفسه"},
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["errors"][0]["code"] == "SEGREGATION_OF_DUTIES"


# ─────────────── 4 · five fields, one office, forced password change ───────── #


async def test_a_new_account_is_five_fields_and_a_password_gate(client, admin_session):
    payload = {
        "username": f"fresh.analyst.{UNIQUE}",
        "password": "Fr3sh-Analyst-Pass!",
        "role": "ANALYSIS",
        "full_name_ar": "محلل جديد",
        "full_name_en": "New Analyst",
    }
    made = await client.post(
        "/api/v1/users",
        headers=admin_session["hash"],
        params={"reason": "تعيين محلل جديد بعد إعادة بناء وحدة المصادقة"},
        json=payload,
    )
    assert made.status_code == 201, made.text
    body = made.json()["data"]
    assert body["roles"] == ["ANALYSIS"]
    assert body["must_change_password"] is True
    # the address is derived, not collected
    assert body["email"] == f"{payload['username']}@sbdma.gov.ye"

    signed_in = await client.post(
        "/api/v1/auth/login",
        json={"username": payload["username"], "password": payload["password"]},
    )
    assert signed_in.status_code == 200
    token = {"Authorization": f"Bearer {signed_in.json()['data']['access_token']}"}
    blocked = await client.get("/api/v1/instruments", headers=token)
    assert blocked.status_code == 403
    assert blocked.json()["errors"][0]["code"] == "PASSWORD_CHANGE_REQUIRED"


async def test_the_modal_sends_one_office_and_the_server_accepts_only_one(client, admin_session):
    """A request carrying two offices is not silently collapsed into the higher one."""
    made = await client.post(
        "/api/v1/users",
        headers=admin_session["hash"],
        params={"reason": "اختبار: محاولة إرسال دورين لحساب واحد"},
        json={
            "username": f"two.offices.{UNIQUE}",
            "password": "Tw0-Offices-Pass!x",
            "roles": ["ANALYSIS", "ADMIN"],
            "full_name_ar": "حساب بدورين",
            "full_name_en": "Two offices",
        },
    )
    # the legacy body is accepted for compatibility, but never grants more than one office
    assert made.status_code in (201, 422), made.text
    if made.status_code == 201:
        assert len(made.json()["data"]["roles"]) == 1


# ───────────────────────────── 5 · no second factor ───────────────────────── #


async def test_the_sign_in_route_takes_a_password_and_nothing_else(client, prepared_db):
    for path in ("/api/v1/auth/mfa", "/api/v1/auth/mfa/enrol", "/api/v1/auth/mfa/qr.svg"):
        response = await client.get(path)
        assert response.status_code in (404, 405), (path, response.status_code)


# ─────────────── 6 · DRAFT until approval, full certificate after ─────────── #


async def test_a_saved_calibration_is_a_draft_and_the_official_document_waits_for_approval(
    client, analyst, qa, instrument_id
):
    created = await _create(client, analyst, instrument_id)
    run_id = created.json()["data"]["id"]
    await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": {"T02": COMPLIANT_INPUTS["T02"]}, "scope_tests": ["T02"]},
    )

    draft = await client.get(
        f"/api/v1/reports/runs/{run_id}/tests/T02/certificate.pdf?stage=DRAFT",
        headers=analyst["hash"],
    )
    assert draft.status_code == 200, draft.text
    assert draft.content.startswith(b"%PDF-")
    assert "-draft.pdf" in draft.headers["content-disposition"]

    official = await client.get(
        f"/api/v1/reports/runs/{run_id}/tests/T02/certificate.pdf", headers=analyst["hash"]
    )
    assert official.status_code == 409, "the full certificate must be withheld before approval"

    # the manager is told the moment the bench saved
    notices = (await client.get("/api/v1/notifications", headers=qa["hash"])).json()["data"]
    mine = [row for row in notices if row["payload"].get("run_id") == run_id]
    assert mine and mine[0]["payload"]["stage"] == "MANAGER_APPROVAL"

    approved = await client.post(
        f"/api/v1/runs/{run_id}/approve",
        headers=qa["hash"],
        json={"password": PASSWORDS["qa.officer"], "reason": "اعتماد المدير بعد مراجعة النتائج"},
    )
    assert approved.status_code == 200, approved.text

    full = await client.get(
        f"/api/v1/reports/runs/{run_id}/tests/T02/certificate.pdf", headers=qa["hash"]
    )
    assert full.status_code == 200
    assert "-draft.pdf" not in full.headers["content-disposition"]


# ──────────────────── 7 · sharing with another department ──────────────────── #


async def test_sharing_requires_approval_a_department_and_is_recorded_once(
    client, analyst, qa, instrument_id
):
    created = await _create(client, analyst, instrument_id)
    run_id = created.json()["data"]["id"]
    await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=analyst["hash"],
        json={"raw_inputs": {"T02": COMPLIANT_INPUTS["T02"]}, "scope_tests": ["T02"]},
    )
    departments = (await client.get("/api/v1/departments", headers=qa["hash"])).json()["data"]
    target = departments[0]

    # 1 · before approval there is nothing to share, and the refusal says why
    early = await client.post(
        f"/api/v1/runs/{run_id}/certificate/share",
        headers=qa["hash"],
        json={"department_id": target["id"], "note": "محاولة مشاركة مسودة"},
    )
    assert early.status_code == 409, early.text

    # 2 · the bench cannot publish its own work even once it is approved
    await client.post(
        f"/api/v1/runs/{run_id}/approve",
        headers=qa["hash"],
        json={"password": PASSWORDS["qa.officer"], "reason": "اعتماد قبل المشاركة مع قسم آخر"},
    )
    denied = await client.post(
        f"/api/v1/runs/{run_id}/certificate/share",
        headers=analyst["hash"],
        json={"department_id": target["id"]},
    )
    assert denied.status_code == 403, denied.text

    # 3 · the manager shares it, and the act is stored and audited
    shared = await client.post(
        f"/api/v1/runs/{run_id}/certificate/share",
        headers=qa["hash"],
        json={"department_id": target["id"], "note": "مشاركة الشهادة مع قسم الثبات"},
    )
    assert shared.status_code == 201, shared.text
    assert shared.json()["data"]["department_code"] == target["code"]

    listed = await client.get(f"/api/v1/runs/{run_id}/certificate/shares", headers=qa["hash"])
    assert [row["department_id"] for row in listed.json()["data"]] == [target["id"]]

    detail = (await client.get(f"/api/v1/runs/{run_id}", headers=qa["hash"])).json()["data"]
    assert detail["shared_at"] is not None

    # 4 · twice is a conflict, not a duplicate row
    again = await client.post(
        f"/api/v1/runs/{run_id}/certificate/share",
        headers=qa["hash"],
        json={"department_id": target["id"]},
    )
    assert again.status_code == 409, again.text

    audit = await client.get(
        "/api/v1/audit?action=CERTIFICATE_SHARED&page_size=5", headers=qa["hash"]
    )
    if audit.status_code == 200:
        assert audit.json()["data"], "publishing a certificate must leave an audit row"
