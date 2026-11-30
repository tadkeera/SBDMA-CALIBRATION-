"""Calibration engine — formula execution plus the QA governance gate.

Two hard rules from the master specification:
  1. Every formula runs through the safe AST engine (never eval).
  2. A metric can never be judged PASS while its governing limit is UNAPPROVED
     or CONFLICT_REQUIRES_QA — the run escalates to UNDER_REVIEW instead.

This module is pure: it performs no I/O and is fully unit-testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from app.domain.math_engine.ast_engine import UnsafeExpression, evaluate
from app.domain.protocol.blueprint import LimitSpec, TestSpec

Status = Literal["PASS", "FAIL", "UNDER_REVIEW", "INCOMPLETE"]

PASS: Status = "PASS"
FAIL: Status = "FAIL"
UNDER_REVIEW: Status = "UNDER_REVIEW"
INCOMPLETE: Status = "INCOMPLETE"

_SEVERITY: dict[Status, int] = {PASS: 0, INCOMPLETE: 1, UNDER_REVIEW: 2, FAIL: 3}


def worst(statuses: list[Status]) -> Status:
    if not statuses:
        return PASS
    return max(statuses, key=lambda s: _SEVERITY[s])


@dataclass(slots=True)
class MetricEvaluation:
    metric_key: str
    value: Decimal | None
    unit: str
    applied_limit_id: str | None
    applied_source: str | None
    comparator: str
    limit_text: str
    status: Status
    message_ar: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "metric_key": self.metric_key,
            "value": None if self.value is None else str(self.value),
            "unit": self.unit,
            "applied_limit_id": self.applied_limit_id,
            "applied_source": self.applied_source,
            "comparator": self.comparator,
            "limit_text": self.limit_text,
            "status": self.status,
            "message_ar": self.message_ar,
        }


@dataclass(slots=True)
class TestOutcome:
    test_code: str
    outputs: dict[str, Any]
    metric_evaluations: list[MetricEvaluation]
    status: Status
    notes_ar: str | None = None
    formula_errors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RunOutcome:
    results: list[TestOutcome]
    overall: Status

    @property
    def by_code(self) -> dict[str, TestOutcome]:
        return {r.test_code: r for r in self.results}

    def summary(self) -> dict[str, int]:
        return {
            "pass": sum(1 for r in self.results if r.status == PASS),
            "fail": sum(1 for r in self.results if r.status == FAIL),
            "review": sum(1 for r in self.results if r.status == UNDER_REVIEW),
            "incomplete": sum(1 for r in self.results if r.status == INCOMPLETE),
        }


# ─────────────────────────────── limit helpers ────────────────────────────── #


def find_limit(
    limits: list[LimitSpec], test_code: str, metric_key: str, source: str
) -> LimitSpec | None:
    for lim in limits:
        if (
            lim.test_code == test_code
            and lim.metric_key == metric_key
            and lim.source_type == source
        ):
            return lim
    return None


def format_limit(limit: LimitSpec | None) -> str:
    if limit is None:
        return "—"
    value = limit.min_value if limit.operator == "gte" else limit.max_value
    rendered = "—" if value is None else _trim(value)
    match limit.operator:
        case "lte":
            return f"≤ {rendered} {limit.unit}"
        case "gte":
            return f"≥ {rendered} {limit.unit}"
        case "abs_lte":
            return f"|x| ≤ {rendered} {limit.unit}"
        case "between":
            return f"{_trim(limit.min_value)} … {_trim(limit.max_value)} {limit.unit}"
        case "equals":
            return f"= {rendered} {limit.unit}"
    return "—"


def _trim(value: Decimal | None) -> str:
    if value is None:
        return "—"
    normalized = value.normalize()
    text = format(normalized, "f")
    return text


def _compare(value: Decimal, limit: LimitSpec) -> bool:
    match limit.operator:
        case "lte":
            return limit.max_value is not None and value <= limit.max_value
        case "gte":
            return limit.min_value is not None and value >= limit.min_value
        case "abs_lte":
            return limit.max_value is not None and abs(value) <= limit.max_value
        case "between":
            return (
                limit.min_value is not None
                and limit.max_value is not None
                and limit.min_value <= value <= limit.max_value
            )
        case "equals":
            return limit.min_value is not None and value == limit.min_value
    return False


def evaluate_metric(
    *,
    test_code: str,
    metric_key: str,
    value: Decimal | None,
    source: str,
    unit: str,
    limits: list[LimitSpec],
    limit_id_lookup: dict[tuple[str, str, str], str] | None = None,
) -> MetricEvaluation:
    """The single choke point that decides a metric verdict."""
    limit = find_limit(limits, test_code, metric_key, source)
    applied_id = None
    if limit and limit_id_lookup:
        applied_id = limit_id_lookup.get((test_code, metric_key, source))

    base = dict(
        metric_key=metric_key,
        value=value,
        unit=limit.unit if limit else unit,
        applied_limit_id=applied_id,
        applied_source=source,
        comparator=limit.operator if limit else "—",
        limit_text=format_limit(limit),
    )

    if limit is None:
        return MetricEvaluation(
            **base,
            status=UNDER_REVIEW,
            message_ar="لا يوجد حد قبول مسجل لهذا المقياس من المصدر المختار — يلزم اعتماد QA.",
        )
    if value is None:
        return MetricEvaluation(**base, status=INCOMPLETE, message_ar="قيمة غير محسوبة أو غير صالحة.")
    if limit.approval_status == "REJECTED":
        return MetricEvaluation(
            **base, status=UNDER_REVIEW, message_ar="الحد مرفوض من ضمان الجودة ولا يجوز استخدامه."
        )
    if limit.approval_status in ("UNAPPROVED", "CONFLICT_REQUIRES_QA"):
        msg = (
            "الحد متعارض أو موثّق الخطأ ويلزم حسم ضمان الجودة قبل إصدار الحكم."
            if limit.approval_status == "CONFLICT_REQUIRES_QA"
            else "الحد غير معتمد من ضمان الجودة."
        )
        return MetricEvaluation(**base, status=UNDER_REVIEW, message_ar=msg)

    ok = _compare(value, limit)
    return MetricEvaluation(
        **base,
        status=PASS if ok else FAIL,
        message_ar=None if ok else "القيمة خارج حد القبول المعتمد — انحراف OOS.",
    )


# ───────────────────────────────── execution ──────────────────────────────── #


def _coerce_inputs(test: TestSpec, raw: dict[str, Any]) -> tuple[dict[str, Any], bool, list[str]]:
    """Coerce inputs without silently dropping invalid values or extra replicates."""
    scope: dict[str, Any] = {}
    errors: list[str] = []
    complete = True
    selected_method = raw.get("method") if test.code == "T18" else None
    for fspec in test.fields:
        value = raw.get(fspec.key)
        required = fspec.required
        if test.code == "T18" and fspec.key == "delta_a":
            required = selected_method == "A"
        elif test.code == "T18" and fspec.key == "a_max":
            required = selected_method == "B"
        if value in (None, "", []):
            if required:
                complete = False
                errors.append(f"{fspec.key}: required")
            scope[fspec.key] = [] if fspec.type in ("series", "spectrum") else Decimal("0")
            continue
        try:
            if fspec.type in ("series", "spectrum"):
                parts = [p for p in value.replace(";", ",").split(",") if p.strip()] if isinstance(value, str) else list(value)
                nums = [Decimal(str(p)) for p in parts]
                if any(not x.is_finite() for x in nums):
                    raise ValueError("non-finite value")
                if fspec.length is not None and len(nums) != fspec.length:
                    raise ValueError(f"expected exactly {fspec.length} readings, got {len(nums)}")
                scope[fspec.key] = nums
            elif fspec.type == "select":
                if fspec.options and value not in fspec.options:
                    raise ValueError(f"value must be one of {fspec.options}")
                scope[fspec.key] = value
            elif fspec.type == "boolean":
                scope[fspec.key] = Decimal(1 if value else 0)
            elif fspec.type == "integer":
                number = Decimal(str(value))
                if not number.is_finite() or number != number.to_integral_value():
                    raise ValueError("must be a finite integer")
                scope[fspec.key] = number
            else:
                number = Decimal(str(value))
                if not number.is_finite():
                    raise ValueError("must be finite")
                scope[fspec.key] = number
        except (ValueError, TypeError, ArithmeticError) as exc:
            complete = False
            errors.append(f"{fspec.key}: invalid input ({exc})")
            scope[fspec.key] = [] if fspec.type in ("series", "spectrum") else Decimal("0")

    # Scientific domain checks that cannot be expressed by the generic field schema.
    def positive(key: str) -> None:
        value = scope.get(key)
        if isinstance(value, Decimal) and value <= 0:
            errors.append(f"{key}: must be > 0")
    def positive_series(key: str) -> None:
        if any(x <= 0 for x in scope.get(key, [])):
            errors.append(f"{key}: all readings must be > 0")
    def increasing_series(key: str) -> None:
        values = scope.get(key, [])
        if any(b <= a for a, b in zip(values, values[1:])):
            errors.append(f"{key}: readings must be strictly increasing")

    if test.code == "T01":
        for key in ("d2_energy", "pulsation", "noise"):
            if scope.get(key, Decimal(0)) < 0: errors.append(f"{key}: must be >= 0")
    elif test.code == "T02":
        for key in ("flow_p1000", "flow_p1500", "flow_p2000"):
            positive_series(key)
    elif test.code == "T03":
        if scope.get("pulsation", Decimal(0)) < 0: errors.append("pulsation: must be >= 0")
    elif test.code == "T04":
        if scope.get("height_100", Decimal(0)) <= scope.get("height_0", Decimal(0)):
            errors.append("height_100-height_0: normalisation span must be > 0")
    elif test.code == "T05":
        positive("water_density"); positive("set_vol"); positive("n_injections")
        if scope.get("w1", Decimal(0)) <= scope.get("w2", Decimal(0)):
            errors.append("w1-w2: pre-injection vial mass must exceed post-injection mass")
    elif test.code == "T06":
        positive_series("volumes"); positive_series("linearity_areas"); positive_series("loop_areas"); increasing_series("volumes")
    elif test.code == "T08":
        increasing_series("t_set")
        if scope.get("fluctuation", Decimal(0)) < 0: errors.append("fluctuation: must be >= 0")
    elif test.code == "T09":
        if scope.get("lamp_hours", Decimal(0)) < 0: errors.append("lamp_hours: must be >= 0")
        positive("d2_energy"); positive("peak_205"); positive("valley_245"); positive("peak_273")
    elif test.code == "T10":
        positive_series("concs"); positive_series("heights"); increasing_series("concs")
    elif test.code == "T11":
        if scope.get("noise", Decimal(0)) < 0: errors.append("noise: must be >= 0")
    elif test.code == "T12":
        positive_series("rt_values"); positive_series("areas"); positive("area_sample_250")
        if scope.get("area_blank", Decimal(0)) < 0: errors.append("area_blank: must be >= 0")
    elif test.code in ("T14", "T15"):
        low, high = (Decimal(200), Decimal(400)) if test.code == "T14" else (Decimal(400), Decimal(780))
        if not low <= scope.get("crm_wavelength", Decimal(0)) <= high:
            errors.append(f"crm_wavelength: must be within {low}–{high} nm")
        if any(x < low or x > high for x in scope.get("measured_wavelengths", [])):
            errors.append(f"measured_wavelengths: readings must be within {low}–{high} nm")
    elif test.code == "T16":
        if not Decimal(0) < scope.get("crm_abs", Decimal(0)) < Decimal(1): errors.append("crm_abs: T16 applies only to 0 < CRM < 1.0 AU; exactly 1.0 AU requires QA classification")
        positive_series("measured_abs")
    elif test.code == "T17":
        if scope.get("crm_abs", Decimal(0)) <= Decimal(1): errors.append("crm_abs: T17 applies only to CRM > 1.0 AU; exactly 1.0 AU requires QA classification")
        positive_series("measured_abs")
    elif test.code == "T18":
        if selected_method not in ("A", "B"):
            errors.append("method: choose A or B")
        if selected_method == "A": positive("delta_a")
        if selected_method == "B": positive("a_max")
    elif test.code == "T19":
        positive("abs_266"); positive("abs_269")
    elif test.code == "T20":
        for key in ("peak_height_h", "blank_noise_h", "w_005", "d_leading", "tr1", "tr2", "wh1", "wh2"):
            positive(key)
        if scope.get("tr2", Decimal(0)) <= scope.get("tr1", Decimal(0)):
            errors.append("tr2-tr1: second retention time must exceed first")
    if errors:
        complete = False
    return scope, complete, errors


#: Select values that count as a failure. The protocol uses ``PASS``/``FAIL``; the
#: earlier revision used ``Passed``/``Failed``. Both are accepted, in any case, so a
#: reading stored by either version is read the same way instead of silently passing
#: a failed sensor.
_FAIL_VALUES = frozenset({"fail", "failed", "reject", "rejected"})


def _is_failed(value: object) -> bool:
    return isinstance(value, str) and value.strip().lower() in _FAIL_VALUES


def _select_gate(test: TestSpec, raw: dict[str, Any]) -> list[str]:
    """Select-type fields that gate the verdict (e.g. leak sensors, limiters)."""
    return [
        fspec.label_ar
        for fspec in test.fields
        if fspec.type == "select" and _is_failed(raw.get(fspec.key))
    ]


def execute_test(
    test: TestSpec,
    raw_inputs: dict[str, Any],
    *,
    limits: list[LimitSpec],
    policy_source: str,
    limit_id_lookup: dict[tuple[str, str, str], str] | None = None,
) -> TestOutcome:
    scope, complete, input_errors = _coerce_inputs(test, raw_inputs)

    if not complete:
        incomplete_metrics = list(test.metrics)
        if test.code == "T18":
            incomplete_metrics = ["delta_a", "stray_light_s"] if raw_inputs.get("method") == "A" else ["a_max"]
        evaluations = [
            evaluate_metric(
                test_code=test.code,
                metric_key=m,
                value=None,
                source=policy_source,
                unit="",
                limits=limits,
                limit_id_lookup=limit_id_lookup,
            )
            for m in incomplete_metrics
        ]
        return TestOutcome(
            test_code=test.code,
            outputs={},
            metric_evaluations=evaluations,
            status=INCOMPLETE,
            notes_ar="؛ ".join(input_errors) or None,
            formula_errors=input_errors,
        )

    outputs: dict[str, Any] = {}
    formula_errors: list[str] = []
    for formula in test.formulas:
        try:
            result = evaluate(formula.expression, scope)
            outputs[formula.key] = result
            scope[formula.key] = result
        except (UnsafeExpression, ArithmeticError, ValueError, TypeError) as exc:
            formula_errors.append(f"{formula.key}: {exc}")
            outputs[formula.key] = None

    active_metrics = list(test.metrics)
    if test.code == "T18":
        active_metrics = ["delta_a", "stray_light_s"] if raw_inputs.get("method") == "A" else ["a_max"]
    evaluations: list[MetricEvaluation] = []
    for metric in active_metrics:
        value = outputs.get(metric)
        numeric = value if isinstance(value, Decimal) else None
        unit = next((f.unit for f in test.fields if f.key == metric), None) or ""
        evaluations.append(
            evaluate_metric(
                test_code=test.code,
                metric_key=metric,
                value=numeric,
                source=policy_source,
                unit=unit,
                limits=limits,
                limit_id_lookup=limit_id_lookup,
            )
        )

    failures = _select_gate(test, raw_inputs)
    if formula_errors:
        status = INCOMPLETE
        notes = "تعذر حساب مقياس مطلوب: " + "؛ ".join(formula_errors)
    elif failures:
        status: Status = FAIL
        notes = f"عناصر غير مطابقة: {'، '.join(failures)}"
    else:
        status = worst([e.status for e in evaluations])
        notes = None

    return TestOutcome(
        test_code=test.code,
        outputs=outputs,
        metric_evaluations=evaluations,
        status=status,
        notes_ar=notes,
        formula_errors=formula_errors,
    )


def execute_run(
    *,
    tests: list[TestSpec],
    raw_inputs: dict[str, dict[str, Any]],
    limits: list[LimitSpec],
    policy_source: str,
    limit_id_lookup: dict[tuple[str, str, str], str] | None = None,
) -> RunOutcome:
    results = [
        execute_test(
            test,
            raw_inputs.get(test.code, {}),
            limits=limits,
            policy_source=policy_source,
            limit_id_lookup=limit_id_lookup,
        )
        for test in tests
    ]
    return RunOutcome(results=results, overall=worst([r.status for r in results]))


def serialise_outputs(outputs: dict[str, Any]) -> dict[str, Any]:
    """Decimal is rendered as a string so JSON never loses precision."""
    def convert(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, list):
            return [convert(v) for v in value]
        return value

    return {k: convert(v) for k, v in outputs.items()}
