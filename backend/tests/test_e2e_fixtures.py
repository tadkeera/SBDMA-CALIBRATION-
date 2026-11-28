"""Guards that keep the end-to-end suite aligned with the backend.

The Playwright suite lives outside pytest, so nothing would notice if the reference
dataset it types into the browser drifted away from the one the API tests assert on,
or if a seeded password variable were renamed. These tests close that gap: they read
the same files the browser reads and compare them with the backend's own source of
truth.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_api_runs import COMPLIANT_INPUTS

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "e2e" / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_e2e_dataset_matches_the_reference_compliant_inputs() -> None:
    """The browser types exactly the dataset the API tests prove is a full PASS."""
    fixture = _load("compliant_inputs.json")
    assert fixture == COMPLIANT_INPUTS
    assert len(fixture) == 20
    # every protocol test has inputs, and every metric key is present
    assert sum(len(values) for values in fixture.values()) == 77


def test_e2e_accounts_exist_in_the_seed_and_have_passwords() -> None:
    """`accounts.json` names accounts the seeder creates, and carries a password."""
    from app.seed.seed_users import SEED_USERS

    seeded = {row[0]: row[6] for row in SEED_USERS}  # username -> password env var
    accounts = _load("accounts.json")

    entries = {key: value for key, value in accounts.items() if not key.startswith("_")}
    assert entries, "accounts.json declares no accounts"

    for key, entry in entries.items():
        assert entry["password"], f"{key} has an empty password"
        assert entry["username"] in seeded, f"{entry['username']} is not seeded"
        assert entry["env"] == seeded[entry["username"]], (
            f"{key} expects {entry['env']} but the seeder reads {seeded[entry['username']]}"
        )


def test_e2e_accounts_carry_the_three_offices_and_no_second_factor() -> None:
    """The suite signs in with a password and nothing else, as the product now requires.

    The old guard checked that the accounts the browser enrols are exactly the roles 2FA was
    enforced for. Release 2.5.0 removed the factor, so the guard now checks the two things
    that can still silently rot: every account the suite uses holds one of the three offices,
    and no browser step anywhere in the suite asks for a code.
    """
    from app.core.rbac import ROLE_PERMISSIONS
    from app.seed.seed_users import SEED_USERS

    offices = {row[0]: row[5] for row in SEED_USERS}  # username -> primary office
    accounts = _load("accounts.json")

    for key, entry in accounts.items():
        if key.startswith("_"):
            continue
        office = offices[entry["username"]]
        assert office in ROLE_PERMISSIONS, f"{entry['username']} holds a role the policy does not know"
        assert office in {"ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"}, office

    # three offices are represented, so a broken office would fail a spec rather than be skipped
    assert {offices[e["username"]] for k, e in accounts.items() if not k.startswith("_")} == {
        "ANALYSIS",
        "CALIBRATION_MANAGER",
        "ADMIN",
    }

    # no spec still types a one-time code
    for spec in (REPO_ROOT / "e2e").glob("*.ts"):
        text = spec.read_text(encoding="utf-8")
        for token in ("totp", "one-time code", "authenticator"):
            assert token not in text.lower(), f"{spec.name} still asks for {token}"


def test_playwright_config_points_at_the_e2e_database() -> None:
    """The suite must never be able to run its lifecycle against a real database."""
    config = (REPO_ROOT / "playwright.config.ts").read_text(encoding="utf-8")
    assert "sbdma_e2e" in config
    # the loopback cookie exception is explicit, not accidental
    assert "COOKIE_SECURE: 'false'" in config.replace('"', "'")
    assert "globalSetup" in config and "webServer" in config


@pytest.mark.parametrize(
    "spec",
    ["auth.spec.ts", "calibration-lifecycle.spec.ts", "registers.spec.ts"],
)
def test_e2e_specs_exist(spec: str) -> None:
    path = REPO_ROOT / "e2e" / spec
    assert path.is_file(), f"{spec} is missing from the suite"
    assert "test(" in path.read_text(encoding="utf-8")
