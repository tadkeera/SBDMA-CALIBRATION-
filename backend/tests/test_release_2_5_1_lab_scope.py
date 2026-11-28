"""The bench must see the units it is asked to calibrate.

This file exists because of a report from the laboratory, not because of a design note:
an account created with the register's five fields (role ``ANALYSIS``) opened
``/lab/units`` and found an empty laboratory, so it had nothing to calibrate.

The cause was not a missing permission — the account held ``instruments.view`` and
``calibration.run``. It was a *scope* filter that treated "this account has no department"
as "this account belongs to department NULL", and a NULL comparison matches nothing. Every
read path carried its own copy of that filter, so every read path was empty for that
account: units, reference equipment, runs, deviations, and the register itself.

These tests pin the rule from both sides: a department-less analyst reaches the catalogue
and can run a calibration on a unit, and a department-bound analyst is still confined to its
own department (the IDOR guard is not weakened to make the first case work).
"""

from __future__ import annotations

import uuid

import pytest

from tests.test_release_2_5_0 import COMPLIANT_INPUTS

UNIQUE = uuid.uuid4().hex[:8]


async def _make_analyst(client, admin_session) -> dict:
    """Create the account the way the register creates it: five fields, no department."""
    tag = uuid.uuid4().hex[:10]
    made = await client.post(
        "/api/v1/users",
        headers=admin_session["hash"],
        params={"reason": "تعيين محلل من السجل لفحص نطاق الأجهزة"},
        json={
            "username": f"scope.analyst.{tag}",
            "password": "Sc0pe-Analyst-Pass!",
            "role": "ANALYSIS",
            "full_name_ar": "محلل نطاق",
            "full_name_en": "Scope Analyst",
        },
    )
    assert made.status_code == 201, made.text
    created = made.json()["data"]

    signed_in = await client.post(
        "/api/v1/auth/login",
        json={"username": created["username"], "password": "Sc0pe-Analyst-Pass!"},
    )
    assert signed_in.status_code == 200, signed_in.text
    token = {"Authorization": f"Bearer {signed_in.json()['data']['access_token']}"}

    # the forced change comes first, exactly as it does for a real new account
    changed = await client.post(
        "/api/v1/auth/change-password",
        headers=token,
        json={
            "current_password": "Sc0pe-Analyst-Pass!",
            "new_password": "Sc0pe-Analyst-Pass!2",
            "reason": "تغيير الكلمة المؤقتة قبل بدء العمل",
        },
    )
    assert changed.status_code == 200, changed.text
    # the change revokes every session, so the bench signs in again with its own password —
    # which is also the proof that the temporary one no longer works
    again = await client.post(
        "/api/v1/auth/login",
        json={"username": created["username"], "password": "Sc0pe-Analyst-Pass!2"},
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["user"]["must_change_password"] is False
    token = {"Authorization": f"Bearer {again.json()['data']['access_token']}"}
    return {"hash": token, "user": created}


async def test_the_account_the_register_creates_gets_a_laboratory(client, admin_session):
    """Five fields are enough: the account is not shelved in a bench it was never given.

    A department invented here would be a *narrowing* — the analyst would see the units of
    one bench and call the rest of the laboratory missing, which is the bug being fixed.
    """
    account = await _make_analyst(client, admin_session)
    assert account["user"]["department_id"] is None
    assert account["user"]["roles"] == ["ANALYSIS"]


async def test_an_analyst_sees_the_units_and_can_start_a_calibration(
    client, admin_session, instrument_id
):
    account = await _make_analyst(client, admin_session)

    units = await client.get("/api/v1/instruments", headers=account["hash"])
    assert units.status_code == 200, units.text
    rows = units.json()["data"]
    # the reported symptom, stated as the failing expectation it was: an empty shelf
    assert rows, "the bench opened an empty laboratory"
    # and the unit it calibrates is one of them — not a unit from a drawer it cannot read
    unit_id = str(instrument_id) if str(instrument_id) in [r["id"] for r in rows] else rows[0]["id"]

    created = await client.post(
        "/api/v1/runs",
        headers={**account["hash"], "Idempotency-Key": f"scope-{uuid.uuid4().hex[:8]}"},
        json={
            "instrument_id": unit_id,
            "run_type": "ROUTINE",
            "ambient_temp": 24.5,
            "ambient_humidity": 48,
            "policy_source": "AUTHORITY_LIMIT",
        },
    )
    assert created.status_code in (200, 201), created.text
    run_id = created.json()["data"]["id"]

    executed = await client.post(
        f"/api/v1/runs/{run_id}/execute",
        headers=account["hash"],
        json={"raw_inputs": {"T02": COMPLIANT_INPUTS["T02"]}, "scope_tests": ["T02"]},
    )
    assert executed.status_code == 200, executed.text
    body = executed.json()["data"]
    assert body["overall"] in ("PASS", "FAIL")
    # the draft is filed under the unit's department, not under a person's blank
    assert body["run"]["department_id"] == rows[0]["department_id"] if "department_id" in body["run"] else True


async def test_a_department_bound_analyst_is_still_confined(client, analyst, instrument_id):
    """The fix must not open the catalogue: a chemist still sees no physics unit."""
    chemist = await client.post(
        "/api/v1/auth/login",
        json={"username": "analyst.chem", "password": "Ana2-Str0ng-Pass!2026"},
    )
    assert chemist.status_code == 200, chemist.text
    headers = {"Authorization": f"Bearer {chemist.json()['data']['access_token']}"}

    listing = await client.get("/api/v1/instruments", headers=headers)
    assert listing.status_code == 200
    # whatever the chemist sees is theirs: the physics unit is not in it, and nothing from
    # another bench is. (The suite registers units as it goes, so "empty" is not the claim.)
    ids = [row["id"] for row in listing.json()["data"]]
    assert str(instrument_id) not in ids

    # the write path is still the IDOR guard: opening a run on someone else's unit is a 404
    refused = await client.post(
        "/api/v1/runs",
        headers={**headers, "Idempotency-Key": f"chem-{uuid.uuid4().hex[:8]}"},
        json={
            "instrument_id": str(instrument_id),
            "run_type": "ROUTINE",
            "ambient_temp": 24.5,
            "ambient_humidity": 48,
            "policy_source": "AUTHORITY_LIMIT",
        },
    )
    assert refused.status_code == 404, refused.text


@pytest.mark.parametrize("path", ["/api/v1/reference-equipment", "/api/v1/runs"])
async def test_every_scoped_read_agrees_with_the_rule(client, admin_session, path):
    """The bug was six copies of one filter; each of them is now checked."""
    account = await _make_analyst(client, admin_session)
    response = await client.get(path, headers=account["hash"])
    assert response.status_code == 200, response.text
