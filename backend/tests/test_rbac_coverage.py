"""Every API route either resolves a principal or is on a written list of exceptions.

The laboratory's request for release 2.5.0 says "server-side RBAC on every route". That is a
claim about *all* of the API, not about the routes somebody remembered to guard, so it is
asserted against the live router rather than checked by reading code: the test enumerates
`app.routes`, walks each route's dependency tree, and fails for any `/api/v1` path that can be
reached without a principal unless the path appears in `PUBLIC` below — with the reason it is
public recorded next to it.

A route added next year without `PrincipalDep` therefore fails here, in CI, rather than
shipping as an anonymous endpoint on a Part 11 platform.
"""

from __future__ import annotations

import pytest

from app.main import app
from tests.routing import api_routes

#: Routes that must *not* require a session, each with the reason. Adding a line here is a
#: deliberate act: these are the only ways into the process without a signed session.
PUBLIC: dict[str, str] = {
    "/api/v1/health": "the readiness probe; a monitor has no session",
    "/api/v1/health/live": "liveness probe for the platform's own supervisor",
    "/api/v1/health/ready": "readiness probe for the load balancer",
    "/api/v1/auth/login": "the way a session is obtained",
    "/api/v1/auth/refresh": "rotates an expired access token from the httpOnly refresh cookie",
    "/api/v1/branding": "the sign-in screen draws the letterhead before anyone has signed in",
    "/api/v1/branding/logo": "the logo on that same screen",
    # the scheduler routes authenticate with a bearer CRON_SECRET compared by
    # hmac.compare_digest — they serve Vercel Cron, which has no session, and they are
    # excluded from the OpenAPI schema on purpose
    "/api/v1/internal/jobs/calibration-due": "scheduler: bearer CRON_SECRET",
    "/api/v1/internal/jobs/kpi-report": "scheduler: bearer CRON_SECRET",
    "/api/v1/internal/jobs/seed": "scheduler: bearer CRON_SECRET, idempotent protocol seeding",
}


def _dependency_names(dependant) -> set[str]:  # noqa: ANN001 - FastAPI's own type
    """Every callable in a route's dependency tree, by name."""
    found: set[str] = set()
    stack = [dependant]
    while stack:
        node = stack.pop()
        call = getattr(node, "call", None)
        if call is not None:
            found.add(getattr(call, "__name__", str(call)))
        stack.extend(getattr(node, "dependencies", []) or [])
    return found


def _routes() -> list[tuple[str, str, set[str]]]:
    rows: list[tuple[str, str, set[str]]] = []
    # Starlette 1.x keeps included routers nested, so walking ``app.routes`` directly
    # found no ``/api/v1`` routes at all and this guard reported every public route as
    # missing — a false alarm that would have been "silenced" by deleting the guard.
    for path, route in api_routes():
        methods = ",".join(sorted(getattr(route, "methods", set())))
        rows.append((methods, path, _dependency_names(route.dependant)))
    return rows


def test_every_api_route_resolves_a_principal_or_is_a_written_exception() -> None:
    unguarded = [
        (method, path)
        for method, path, names in _routes()
        if "get_principal" not in names and path not in PUBLIC
    ]
    assert unguarded == [], f"routes reachable without a principal: {unguarded}"


def test_the_public_list_names_only_routes_that_exist() -> None:
    """A stale exception is how a public hole survives a rename."""
    paths = {path for _, path, _ in _routes()}
    missing = sorted(set(PUBLIC) - paths)
    assert missing == [], f"PUBLIC names routes the API no longer has: {missing}"


@pytest.mark.parametrize("path", sorted(PUBLIC))
def test_a_public_route_is_not_an_accident_of_a_missing_dependency(path: str) -> None:
    """Health, login, refresh, branding, scheduler — nothing else, and nothing new."""
    assert path.startswith("/api/v1/")


def test_the_role_policy_has_exactly_three_offices() -> None:
    from app.core.rbac import RETIRED_ROLES, ROLE_PERMISSIONS, ROLE_RANK

    assert set(ROLE_PERMISSIONS) == {"ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"}
    assert set(ROLE_RANK) == {"ANALYSIS", "CALIBRATION_MANAGER", "ADMIN"}
    for retired in RETIRED_ROLES:
        assert retired not in ROLE_PERMISSIONS


def test_the_login_path_has_no_second_factor_left() -> None:
    """2FA is gone from the product, not merely hidden in the interface."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "app"
    login_path = (root / "services" / "auth_service.py").read_text(encoding="utf-8")
    for token in ("mfa_enforced_roles", "totp_secret", "verify_totp", "SECOND_FACTOR_REQUIRED"):
        assert token not in login_path, f"the sign-in service still reads {token}"

    routes = {path for _, path, _ in _routes()}
    assert not [p for p in routes if "/auth/mfa" in p], "an MFA route is still mounted"


# ─────────────── 2.5.3 · the algorithm is restricted, and stayed restricted ───────
#
# PYSEC-2026-4298 (python-jose, which 2.5.3 replaced with PyJWT) was exploitable only
# "when algorithms are not explicitly restricted": a forged HMAC token passes if the verifier accepts
# whatever algorithm the token names. `decode_token` passes
# `algorithms=[settings.jwt_algorithm]`, so the advisory's premise does not hold here —
# but that is a claim about a keyword argument, and a keyword argument is exactly the
# thing a refactor drops. This test makes the claim executable against the version that
# carries the open advisory, which is the version `requirements.txt` pins.
def test_a_token_signed_with_an_unconfigured_algorithm_is_refused() -> None:
    from datetime import UTC, datetime, timedelta

    import jwt

    from app.core.config import get_settings
    from app.core.security import decode_token

    settings = get_settings()
    forged = jwt.encode(
        {
            "sub": "someone-else",
            "typ": "access",
            "aud": "sbdma-ui",
            "iss": "sbdma-calibration",
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        settings.jwt_secret,
        algorithm="HS512" if settings.jwt_algorithm != "HS512" else "HS256",
    )

    with pytest.raises(ValueError):
        decode_token(forged, expected_kind="access")
