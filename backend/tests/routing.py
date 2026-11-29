"""Every route the application actually serves, flattened.

Starlette 1.x stopped expanding ``include_router`` into ``app.routes``: a mounted router
now appears as a single ``_IncludedRouter`` entry that exposes neither ``path`` nor
``router``, and the real routes live behind ``effective_candidates()`` with the include
prefix on ``include_context.prefix``. Two guards — the Vercel cron-path check and the
RBAC coverage check — read ``app.routes`` directly, so the upgrade made them fail with
``'_IncludedRouter' object has no attribute 'path'`` while the API itself was healthy.
A test that breaks on a library upgrade is a test that is not measuring the application.

The walk below handles both shapes, so the guards keep measuring routes and not
Starlette's internals:

* Starlette 0.4x: ``app.routes`` is already flat, every entry has ``path``.
* Starlette 1.x: ``_IncludedRouter`` → ``effective_candidates()``, prefix applied here.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any


def _prefixed(prefix: str | None, path: str) -> str:
    """Join an include prefix to a route path the way Starlette does."""
    if not prefix:
        return path
    return f"{prefix.rstrip('/')}{path}"


def iter_routes(routes: Any = None, prefix: str = "") -> Iterator[tuple[str, Any]]:
    """Yield ``(full_path, route)`` for every leaf route, descending into routers."""
    if routes is None:
        from app.main import app

        routes = app.routes

    for route in routes:
        context = getattr(route, "include_context", None)
        candidates = getattr(route, "effective_candidates", None)
        if context is not None and callable(candidates):
            # ``effective_candidates()`` already returns paths with the include prefix
            # applied, so the prefix is *not* re-applied here — doing so produced
            # ``/api/v1/api/v1/api/v1/auth/login`` on the first attempt.
            yield from iter_routes(candidates(), "")
            continue

        nested = getattr(route, "routes", None)
        if nested and not getattr(route, "path", None):
            yield from iter_routes(nested, prefix)
            continue

        path = getattr(route, "path", None)
        if path:
            yield _prefixed(prefix, path), route


def route_paths() -> set[str]:
    """The set of paths the application serves, include prefixes applied."""
    return {path for path, _ in iter_routes()}


def api_routes() -> list[tuple[str, Any]]:
    """Only the ``/api/v1`` routes, which is what the RBAC guard enumerates."""
    return [(path, route) for path, route in iter_routes() if path.startswith("/api/v1")]
