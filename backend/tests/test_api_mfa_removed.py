"""Release 2.5.0 — the second factor is gone from the login flow, and these tests say so.

The old `test_api_mfa.py` exercised TOTP enrolment, replay protection and recovery codes.
The laboratory asked for 2FA to be removed when the authentication module was rebuilt, so the
tests that pinned it are replaced by tests that pin its *absence*, and by the control that
took over: every new account is forced through a password change before it can do anything.
The columns remain in the table (dropping them is a separate decision, and the enrolment data
is still real data), but nothing in the login path reads them.
"""

from __future__ import annotations

import pytest

from tests.conftest import PASSWORDS
from tests.test_api_runs import _login

pytestmark = pytest.mark.asyncio


async def test_login_needs_only_a_password(client, prepared_db):
    """A login with no code at all succeeds — including for the administrator."""
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": PASSWORDS["admin"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["access_token"]
    assert body["user"]["mfa_enrolment_required"] is False
    assert "calibration.approve" in body["user"]["permissions"]


async def test_logging_in_twice_in_a_row_needs_no_code(client, prepared_db):
    """The old flow refused the second login until the 30-second window moved."""
    for _ in range(2):
        response = await client.post(
            "/api/v1/auth/login",
            json={"username": "analyst.phys", "password": PASSWORDS["analyst.phys"]},
        )
        assert response.status_code == 200, response.text


async def test_the_enrolment_routes_are_no_longer_offered(client, prepared_db):
    """A client cannot enrol a factor the login never asks for."""
    session = await _login(client, "admin")
    for path in ("/api/v1/auth/mfa/enrol", "/api/v1/auth/mfa/qr.svg"):
        response = await client.get(path, headers=session["hash"])
        assert response.status_code in (404, 405), (path, response.status_code)


async def test_a_new_account_is_in_the_password_gate_not_a_second_factor(client, prepared_db):
    admin = await _login(client, "admin")
    made = await client.post(
        "/api/v1/users?reason=password%20gate%20probe",
        headers=admin["hash"],
        json={
            "username": "gate.probe",
            "email": "gate.probe@sbdma.gov.ye",
            "full_name_ar": "حساب بوابة",
            "full_name_en": "Gate probe",
            "password": "G@te-Probe-Pass1x",
            "roles": ["ANALYSIS"],
        },
    )
    assert made.status_code == 201, made.text
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "gate.probe", "password": "G@te-Probe-Pass1x"},
    )
    assert login.status_code == 200
    data = login.json()["data"]
    assert data["user"]["must_change_password"] is True
    assert data["user"]["mfa_enrolment_required"] is False

    blocked = await client.get(
        "/api/v1/runs",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["errors"][0]["code"] == "PASSWORD_CHANGE_REQUIRED"
