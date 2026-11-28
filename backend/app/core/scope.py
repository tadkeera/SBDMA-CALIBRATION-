"""Department scoping, written once.

Release 2.5.0 gives every account exactly one office, but not every office carries a
laboratory department. The account register collects five fields — username, password,
role, ``full_name_en``, ``full_name_ar`` — so an account created from the register has
``department_id IS NULL``. The laboratory it works in is therefore not a property of the
account; it is a property of the *catalogue* it reads.

That distinction used to be lost. Each read path carried its own copy of the rule

    if not principal.is_supervisor():
        stmt = stmt.where(Model.department_id == principal.department_id)

and a NULL department on the principal made that a comparison against NULL, which is never
true in SQL. An ANALYSIS account created from the register therefore saw an empty
laboratory: no units on ``/lab/units``, so nothing to calibrate. The bench reported it as
"the units are missing", and it was right — the filter was asking "which units belong to
department NULL" when the intended question was "the analyst is not confined to a
department, so which units are there".

The rule now lives here once, with the missing case stated:

* an office that reads across departments (``ADMIN``, ``CALIBRATION_MANAGER``) is unscoped;
* a principal with **no** department is unscoped — it is not confined, because it was never
  placed in a department, and inventing a confinement from a NULL value means showing it an
  empty laboratory and calling that security;
* only a principal that *has* a department is filtered to it, which is the real IDOR guard
  that ``tests/test_api_runs.py`` and the RBAC matrix exercise.

Writes are unchanged: :meth:`Principal.assert_department` still refuses a target outside
the caller's department, and a NULL-department principal is still refused a unit that
belongs to a department it is not part of — see the note on ``assert_department`` below.
"""

from __future__ import annotations

from typing import TypeVar

from app.core.rbac import Principal

T = TypeVar("T")


def reads_across_departments(principal: Principal) -> bool:
    """True when this principal is not confined to one department.

    Both halves are deliberate: the two non-bench offices read the whole laboratory, and an
    account that holds no department is not confined to one either (it has none to be
    confined to).
    """
    return principal.is_supervisor() or principal.department_id is None


def scope_condition(column, principal: Principal):
    """The ``WHERE`` clause that confines ``column`` to the principal's department.

    Returns ``None`` when no confinement applies, so callers write ``cond = ...; if cond is
    not None: stmt = stmt.where(cond)`` and read as one sentence.
    """
    if reads_across_departments(principal):
        return None
    return column == principal.department_id
