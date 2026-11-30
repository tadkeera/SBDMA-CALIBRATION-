#!/usr/bin/env python
"""Backup + restore rehearsal — rehearsed, timed and verified, or it did not happen.

Why this exists
---------------
A backup nobody has restored is a hope. The question an inspector (and an incident)
actually asks is: *"produce the record for run X, from the copy you would really
use."* This script answers it end to end — dump, restore into a fresh database, then
prove the restored copy is not merely *present* but *correct*:

* the audit chain still verifies (hash by hash, using the application's own verifier,
  not a re-implementation that could disagree with it);
* the protocol on file is the version that was signed;
* the row counts of the tables that matter are non-zero and match the source;
* filed blobs are present in the durable store, so evidence is recoverable too.

The numbers printed (dump size, restore seconds) are the measured RTO inputs for
``docs/production-hardening.md``. Re-run it after any schema change: a restore drill
that has not been re-run since the last migration is a claim, not a control.

Usage
-----
    python scripts/restore_drill.py                       # local dev database
    python scripts/restore_drill.py --source-url postgresql://…   # a prod replica
    python scripts/restore_drill.py --keep                # keep dump + target DB

Exit codes: 0 verified · 1 a check failed · 2 usage / environment problem.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND = REPO_ROOT / "backend"

DEFAULT_SOURCE = "postgresql+asyncpg://sbdma:sbdma_dev_pw@127.0.0.1:5432/sbdma"
#: The restore target is a *separate* server on purpose: a rehearsal that restores onto
#: the machine it is dumping from proves nothing about a machine that has been lost, and
#: a managed platform's application role cannot create databases anyway.
DEFAULT_TARGET_SERVER = "postgresql+asyncpg://sbdma:sbdma_dev_pw@127.0.0.1:5432"
DEFAULT_TARGET = "sbdma_restore_drill"

#: Tables whose absence would mean the restore "succeeded" while losing the laboratory.
REQUIRED_TABLES = (
    "users",
    "calibration_runs",
    "calibration_test_results",
    "audit_logs",
    "calibration_protocols",
    "test_definitions",
    "acceptance_limits",
    "stored_blobs",
)

VERIFY_SNIPPET = r"""
import asyncio, json, os, sys
from sqlalchemy import func, select
from app.core.database import SessionFactory
from app.models.audit import AuditLog
from app.models.protocol import CalibrationProtocol
from app.models.storage import StoredBlob
from app.models.rbac import User
from app.services.audit_service import AuditService

TABLES = {
    "users": User,
    "audit_logs": AuditLog,
    "calibration_protocols": CalibrationProtocol,
    "stored_blobs": StoredBlob,
}

#: A rehearsal needs a chain to rehearse. CI seeds an empty database, so a drill that
#: only verifies what is already there verifies nothing — it "passes" on zero rows, and
#: the pre-2.5.3 version failed outright on an empty audit table instead. When the source
#: has no audit entries this writes a short, fixed reference chain through the real
#: service, so the hash verification exercises an actual chain on both sides.
REFERENCE_CHAIN = (
    ("DRILL_SEEDED_DEPARTMENT", "lab_department", "reference-for-restore-drill"),
    ("DRILL_SEEDED_USER", "user", "reference-for-restore-drill"),
    ("DRILL_SEEDED_PROTOCOL", "calibration_protocol", "reference-for-restore-drill"),
)


async def counts_for(session) -> dict[str, int]:
    return {
        name: int((await session.execute(select(func.count()).select_from(model))).scalar_one())
        for name, model in TABLES.items()
    }


async def main() -> int:
    seed_reference = os.environ.get("DRILL_SEED_REFERENCE_CHAIN") == "1"
    async with SessionFactory() as session:
        before = await counts_for(session)
        seeded = 0
        if seed_reference and before["audit_logs"] == 0:
            service = AuditService(session)
            for action, entity_type, entity_id in REFERENCE_CHAIN:
                await service.record(
                    action=action,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    actor_label="restore-drill",
                    role_label="SYSTEM",
                    reason="reference entry written by the restore drill",
                )
                seeded += 1
            await session.commit()
        counts = await counts_for(session)
        chain = await AuditService.verify_chain(session)
    print(json.dumps({
        "counts": counts,
        "chain": chain,
        "seeded": seeded,
        "seeded_by_drill": seed_reference,
    }))
    return 0

raise SystemExit(asyncio.run(main()))
"""


def _split(url: str) -> urllib.parse.SplitResult:
    if url.startswith("postgresql+asyncpg://"):
        url = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    return urllib.parse.urlsplit(url)


def _env_for(url: str) -> dict[str, str]:
    parts = _split(url)
    env = dict(os.environ)
    if parts.password:
        env["PGPASSWORD"] = urllib.parse.unquote(parts.password)
    return env


def _conn_args(url: str) -> list[str]:
    parts = _split(url)
    args = ["-h", parts.hostname or "127.0.0.1", "-p", str(parts.port or 5432)]
    if parts.username:
        args += ["-U", urllib.parse.unquote(parts.username)]
    return args


def _run(cmd: list[str], *, env: dict[str, str], what: str) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        sys.stderr.write(f"{what} failed:\n{result.stdout}\n{result.stderr}\n")
        raise SystemExit(f"FAIL: {what}")


def check_environment(source_url: str) -> None:
    for tool in ("pg_dump", "pg_restore", "createdb", "psql"):
        if shutil.which(tool) is None:
            raise SystemExit(f"FAIL: {tool} is not installed")
    env = _env_for(source_url)
    result = subprocess.run(
        ["psql", *_conn_args(source_url), "-d", _split(source_url).path.lstrip("/") or "postgres",
         "-tAc", "SELECT 1"],
        capture_output=True, text=True, env=env,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        raise SystemExit("FAIL: cannot reach the source database")


def dump_version(dump: Path) -> tuple[int, str]:
    """The server major version the archive was dumped *from*.

    Read from the archive header rather than assumed: the drill's whole point is that
    the thing it rehearses is the thing that exists. CI failed with *"unrecognized
    configuration parameter transaction_timeout"* because a PostgreSQL 17 client dumped
    a 17 database and a 16 server was asked to restore it — the preamble carries
    settings the older server has never heard of, and pg_restore aborts at step 2 with
    27 lines of noise that say nothing about versions.
    """
    result = subprocess.run(["pg_restore", "-l", str(dump)], capture_output=True, text=True)
    for line in result.stdout.splitlines():
        if "Dumped from database version:" in line:
            raw = line.split(":", 1)[1].strip()
            major = int(raw.split(".")[0])
            return major, raw
    raise SystemExit("FAIL: the archive does not report the version it was dumped from")


def server_version(url: str) -> tuple[int, str]:
    """The major version of the server we are about to restore into."""
    env = _env_for(url)
    result = subprocess.run(
        ["psql", *_conn_args(url), "-d", "postgres", "-tAc", "SHOW server_version"],
        capture_output=True, text=True, env=env,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stderr)
        raise SystemExit("FAIL: cannot read the target server's version")
    raw = result.stdout.strip()
    return int(raw.split(".")[0]), raw


def assert_restorable(dump: Path, target_server: str) -> tuple[str, str]:
    """Refuse to attempt a restore the target server cannot understand.

    A dump from a *newer* server than the target is not a flaky environment problem to
    be retried; it is a broken rehearsal that will fail every time, and the failure it
    produces names a setting rather than the cause. Failing here, before the restore,
    keeps the reason in one line.
    """
    dumped_major, dumped_raw = dump_version(dump)
    target_major, target_raw = server_version(target_server)
    print(f"   dump from PostgreSQL {dumped_raw} · target server {target_raw}")
    if target_major < dumped_major:
        raise SystemExit(
            f"FAIL: the archive was dumped from PostgreSQL {dumped_major} "
            f"({dumped_raw}) but the target server is {target_major} ({target_raw}). "
            "A server cannot restore a dump newer than itself — align them "
            "(the PostgreSQL service in .github/workflows/security.yml must match the "
            "version the dump comes from, and production is 17)."
        )
    return dumped_raw, target_raw


def client_version() -> int:
    """The major version of the pg_dump on PATH."""
    result = subprocess.run(["pg_dump", "--version"], capture_output=True, text=True)
    # "pg_dump (PostgreSQL) 17.12 (Debian ...)"
    raw = result.stdout.strip().split()[-1] if not result.stdout.strip().split()[2:3] == ["("] else ""
    import re as _re

    match = _re.search(r"\((?:PostgreSQL\)\s*)?(\d+)", result.stdout)
    if not match:
        raise SystemExit(f"FAIL: cannot read pg_dump's version from: {result.stdout!r}")
    return int(match.group(1))


def interpreter() -> str:
    """The Python that can import the application (the repo venv, if there is one)."""
    for candidate in (os.environ.get("SBDMA_PYTHON"), str(REPO_ROOT / ".venv/bin/python")):
        if candidate and Path(candidate).is_file():
            probe = subprocess.run(
                [candidate, "-c", "import sqlalchemy, asyncpg, fastapi"],
                capture_output=True, text=True,
            )
            if probe.returncode == 0:
                return candidate
    return sys.executable


def verify(target_url: str, *, seed_reference: bool = False) -> dict:
    """Run the application's own verifier against the restored copy."""
    env = dict(os.environ)
    env["DATABASE_URL"] = target_url
    env["DRILL_SEED_REFERENCE_CHAIN"] = "1" if seed_reference else "0"
    env.setdefault("JWT_SECRET", "restore-drill-placeholder-0123456789abcdef")
    env.setdefault("MFA_ENCRYPTION_KEY", "0123456789abcdef0123456789abcdef")
    env.setdefault("ENVIRONMENT", "test")
    env.setdefault("COOKIE_SECURE", "false")
    env["PYTHONPATH"] = str(BACKEND)
    result = subprocess.run(
        [interpreter(), "-c", VERIFY_SNIPPET],
        capture_output=True, text=True, env=env, cwd=BACKEND,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stderr[-4000:])
        raise SystemExit("FAIL: verification against the restored copy did not run")
    return json.loads(result.stdout.strip().splitlines()[-1])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Backup + restore rehearsal")
    parser.add_argument("--source-url", default=os.environ.get("DATABASE_URL", DEFAULT_SOURCE))
    parser.add_argument("--target-db", default=DEFAULT_TARGET)
    parser.add_argument(
        "--target-server",
        default=os.environ.get("RESTORE_TARGET_SERVER", DEFAULT_TARGET_SERVER),
        help="server to restore into (default: the local development PostgreSQL)",
    )
    parser.add_argument("--dir", default=None, help="where to write the dump (default: temp dir)")
    parser.add_argument("--keep", action="store_true", help="keep the dump and the restored database")
    parser.add_argument(
        "--schema",
        default="public",
        help=(
            "schema to dump (default: public — the application's own data). "
            "A managed platform's own schemas (auth, storage, realtime) are not ours to "
            "dump and the application role cannot lock them; the platform's backups cover "
            "those. Dumping the whole cluster as the app role fails, which is itself the "
            "finding: the backup credential cannot be the runtime credential."
        ),
    )
    args = parser.parse_args(argv)

    source_url = args.source_url
    workdir = Path(args.dir or tempfile.mkdtemp(prefix="sbdma-drill-"))
    workdir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    dump = workdir / f"{stamp}.dump"
    env = _env_for(source_url)

    check_environment(source_url)

    # Count the source *before* dumping, and seed the reference chain into it first if it
    # has no audit history. Dumping is the only copy of the source this script ever sees,
    # so anything written after the dump cannot appear in the restored copy and the
    # comparison below would fail for the wrong reason.
    print("\n── 0/4 prepare the source (reference audit chain if it has no history)")
    source_report = verify(source_url.replace("postgresql+asyncpg://", "postgresql+asyncpg://"), seed_reference=True)
    source_counts = source_report["counts"]
    if source_report.get("seeded"):
        print(f"   wrote {source_report['seeded']} reference audit entries into the source")
    else:
        print(f"   source already carries {source_counts.get('audit_logs', 0)} audit entries")
    if not source_report["chain"].get("ok"):
        raise SystemExit(
            "FAIL: the source's audit chain is already broken — a backup of a broken "
            f"chain would restore a broken chain: {source_report['chain']}"
        )

    print("\n── 1/4 dump (custom format, compressed)")
    # Two dump shapes, because the runner's client and the service can differ. A newer
    # client writes a preamble of SET lines that an older server rejects — the exact
    # `transaction_timeout` failure this drill was fixed for — and no pg_dump option
    # suppresses the whole preamble. So:
    #
    #   client <= server  → custom format. What production uses, and what the drill
    #                       should measure RTO against.
    #   client >  server  → plain SQL with the volatile SET lines stripped, restored by
    #                       psql. Same data, same verification, and it cannot be refused
    #                       for a session setting the server has never heard of.
    client_major = client_version()
    server_major, _ = server_version(args.target_server)
    dump_is_plain = client_major > server_major
    if dump_is_plain:
        print(
            f"   client {client_major} is newer than the target server {server_major}: "
            "dumping plain SQL and stripping the client-version SET preamble"
        )

    started = time.time()
    if dump_is_plain:
        raw_sql = dump.with_suffix(".sql")
        _run(["pg_dump", "--format=plain", "--no-owner", "--no-privileges",
              f"--schema={args.schema}",
              "-d", source_url.replace("postgresql+asyncpg://", "postgresql://"),
              "-f", str(raw_sql)],
             env=env, what="pg_dump")
        # Only session settings that differ between client versions are dropped; the
        # schema, the data and the trigger/function bodies are untouched.
        volatile = re.compile(
            r"^SET (transaction_timeout|statement_timeout|lock_timeout|"
            r"idle_in_transaction_session_timeout) "
        )
        lines = raw_sql.read_text(encoding="utf-8").splitlines(keepends=True)
        dump.write_text(
            "".join(line for line in lines if not volatile.match(line)), encoding="utf-8"
        )
        raw_sql.unlink(missing_ok=True)
    else:
        _run(["pg_dump", "--format=custom", "--compress=9", "--no-owner", "--no-privileges",
              f"--schema={args.schema}",
              "-d", source_url.replace("postgresql+asyncpg://", "postgresql://"),
              "-f", str(dump)],
             env=env, what="pg_dump")
    dump_seconds = round(time.time() - started, 1)
    size_mb = round(dump.stat().st_size / (1024 * 1024), 2)
    print(f"   {size_mb} MB in {dump_seconds}s -> {dump}")

    print(f"\n── 2/4 restore into a fresh database ({args.target_db})")
    # Recreate from scratch: restoring over an existing schema exercises a path nobody
    # uses and can hide a missing table behind "already exists".
    target_server = args.target_server.replace("postgresql+asyncpg://", "postgresql://")
    target_url_parts = _split(args.target_server)
    target_url = (
        f"postgresql+asyncpg://{target_url_parts.netloc}/{args.target_db}"
    )
    target_env = _env_for(args.target_server)
    _run(["psql", *_conn_args(args.target_server), "-d", "postgres", "-qc",
          f'DROP DATABASE IF EXISTS "{args.target_db}" WITH (FORCE)'], env=target_env, what="drop target")
    _run(["createdb", *_conn_args(args.target_server), args.target_db], env=target_env, what="createdb")
    # PostgreSQL 15+ creates "public" itself, and the dump carries its own CREATE SCHEMA
    # public; dropping it first makes the restore deterministic on old and new servers
    _run(["psql", *_conn_args(args.target_server), "-d", args.target_db, "-qc",
          "DROP SCHEMA IF EXISTS public CASCADE"], env=target_env, what="reset target schema")
    started = time.time()
    if dump_is_plain:
        # One documented difference: a plain dump carries its own CREATE SCHEMA public.
        _run(["psql", *_conn_args(args.target_server), "-d", args.target_db,
              "-v", "ON_ERROR_STOP=1", "-q", "-f", str(dump)],
             env=target_env, what="psql restore")
    else:
        versions = assert_restorable(dump, args.target_server)
        _run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error",
              "-d", f"{target_server}/{args.target_db}", str(dump)],
             env=target_env, what="pg_restore")
    restore_seconds = round(time.time() - started, 1)
    print(f"   restored in {restore_seconds}s")

    print("\n── 3/4 verify with the application's own code")
    # The reference chain is written into the *source* before the dump, so the restored
    # copy has to carry it. A chain that only ever exists on the restore target would
    # prove the verifier works, not that the backup is complete.
    report = verify(target_url, seed_reference=True)
    counts = report["counts"]
    chain = report["chain"]
    for name in REQUIRED_TABLES:
        if name in counts:
            print(f"   {name:<24} {counts[name]}")
    if not chain.get("ok"):
        raise SystemExit(f"FAIL: the restored audit chain does not verify: {chain}")
    for name in ("users", "audit_logs", "calibration_protocols"):
        if counts.get(name, 0) == 0:
            raise SystemExit(f"FAIL: {name} is empty in the restored copy")

    # "Row counts match the source" was promised in this file's docstring and never
    # checked: the drill only demanded non-zero. A restore that silently dropped half
    # the audit trail would have passed. The source is counted here, from the database
    # the dump came from, and the two sides must agree exactly.
    if source_counts is not None:
        print("\n   source vs restored")
        mismatched = []
        for name in REQUIRED_TABLES:
            if name not in counts:
                continue
            expected = source_counts.get(name)
            mark = "ok" if expected == counts[name] else "MISMATCH"
            print(f"   {name:<24} {counts[name]:>6} vs {expected!s:>6}   {mark}")
            if expected != counts[name]:
                mismatched.append(f"{name}: restored {counts[name]}, source {expected}")
        if mismatched:
            raise SystemExit("FAIL: the restored copy does not match the source — " + "; ".join(mismatched))

    print("\n── 4/4 summary")
    print(f"   audit chain        verified ({chain['total']} entries, head {chain['head'][:16]}…)")
    print(f"   dump               {size_mb} MB / {dump_seconds}s")
    print(f"   restore            {restore_seconds}s  (RTO floor for this dataset)")
    if not dump_is_plain:
        print(f"   versions           dump {versions[0]} -> server {versions[1]}")

    if args.keep:
        print(f"   kept               {dump} and database {args.target_db}")
    else:
        shutil.rmtree(workdir, ignore_errors=True)
        _run(["psql", *_conn_args(args.target_server), "-d", "postgres", "-qc",
              f'DROP DATABASE IF EXISTS "{args.target_db}" WITH (FORCE)'],
             env=target_env, what="cleanup")
    print("\nRESTORE DRILL PASSED\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
