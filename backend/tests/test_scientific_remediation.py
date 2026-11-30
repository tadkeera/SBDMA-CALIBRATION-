from decimal import Decimal
import ast
from pathlib import Path

from app.domain.protocol.blueprint import LIMITS, TESTS
from app.domain.scoring.engine import INCOMPLETE, PASS, execute_test


def _reference_inputs():
    module = ast.parse(Path(__file__).with_name("test_api_runs.py").read_text(encoding="utf-8"))
    node = next(n for n in module.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == "COMPLIANT_INPUTS")
    return ast.literal_eval(node.value)


COMPLIANT_INPUTS = _reference_inputs()


def _test(code):
    return next(test for test in TESTS if test.code == code)


def test_t04_does_not_score_normalisation_endpoint_as_independent_deviation():
    test = _test("T04")
    assert "dev_100" not in {formula.key for formula in test.formulas}
    assert "dev_100" not in test.formulas[-1].expression


def test_t04_rejects_zero_normalisation_span():
    raw = dict(COMPLIANT_INPUTS["T04"], height_100=5)
    result = execute_test(_test("T04"), raw, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert result.status == INCOMPLETE
    assert any("normalisation span" in error for error in result.formula_errors)


def test_t05_gravimetric_mass_loss_sign_is_correct():
    # Autosampler withdraws liquid from the vial: post-injection mass must be lower.
    raw = {"w1": 10.5000, "w2": 10.0008, "water_density": 0.9970, "set_vol": 50, "n_injections": 10}
    result = execute_test(_test("T05"), raw, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert result.status == PASS
    assert result.outputs["measured_vol"].quantize(Decimal("0.1")) == Decimal("500.7")


def test_t05_rejects_mass_gain_as_invalid_measurement():
    raw = {"w1": 10.0, "w2": 10.5, "water_density": 0.997, "set_vol": 50, "n_injections": 10}
    result = execute_test(_test("T05"), raw, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert result.status == INCOMPLETE
    assert any("w1-w2" in error for error in result.formula_errors)


def test_t18_method_a_only_requires_and_scores_method_a_metrics():
    result = execute_test(_test("T18"), {"method": "A", "delta_a": 1.0}, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert {item.metric_key for item in result.metric_evaluations} == {"delta_a", "stray_light_s"}
    assert result.status == PASS


def test_t18_method_b_only_requires_and_scores_method_b_metric():
    result = execute_test(_test("T18"), {"method": "B", "a_max": 2.2}, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert {item.metric_key for item in result.metric_evaluations} == {"a_max"}
    assert result.status == PASS


def test_series_requires_exact_replicate_count():
    raw = dict(COMPLIANT_INPUTS["T14"], measured_wavelengths=[250.0] * 7)
    result = execute_test(_test("T14"), raw, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert result.status == INCOMPLETE
    assert any("exactly 6" in error for error in result.formula_errors)


def test_select_values_are_closed_enums():
    raw = dict(COMPLIANT_INPUTS["T03"], upper_limiter_pass="PASS ")
    result = execute_test(_test("T03"), raw, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert result.status == INCOMPLETE
    assert any("invalid input" in error for error in result.formula_errors)


def test_all_protocol_formulas_evaluate_on_the_controlled_reference_dataset():
    from app.domain.scoring.engine import execute_run

    outcome = execute_run(
        tests=list(TESTS), raw_inputs=COMPLIANT_INPUTS, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT"
    )
    assert outcome.overall == PASS
    for test in TESTS:
        outputs = outcome.by_code[test.code].outputs
        for formula in test.formulas:
            assert formula.key in outputs, f"{test.code}:{formula.key} was not evaluated"
            assert outputs[formula.key] is not None, f"{test.code}:{formula.key} returned null"


def test_t02_flow_rate_calculation_golden_vector():
    result = execute_test(
        _test("T02"),
        {
            "flow_p1000": [1.0] * 10,
            "flow_p1500": [1.5] * 10,
            "flow_p2000": [2.0] * 10,
        },
        limits=list(LIMITS), policy_source="AUTHORITY_LIMIT",
    )
    assert result.outputs["max_abs_error"] == Decimal("0")
    assert result.outputs["max_rsd"] == Decimal("0")


def test_t19_rejects_zero_denominator():
    raw = {"abs_269": 0.65, "abs_266": 0}
    result = execute_test(_test("T19"), raw, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert result.status == INCOMPLETE
    assert any("abs_266" in error for error in result.formula_errors)


def test_t16_and_t17_reject_ambiguous_one_absorbance_boundary():
    t16 = execute_test(_test("T16"), {"crm_abs": 1.0, "measured_abs": [1.0] * 6}, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    t17 = execute_test(_test("T17"), {"crm_abs": 1.0, "measured_abs": [1.0] * 6}, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert t16.status == INCOMPLETE and t17.status == INCOMPLETE
    assert any("exactly 1.0 AU" in error for error in t16.formula_errors)
    assert any("exactly 1.0 AU" in error for error in t17.formula_errors)


def test_t06_requires_strictly_increasing_positive_volumes():
    raw = dict(COMPLIANT_INPUTS["T06"], volumes=[5, 5, 10, 20, 50])
    result = execute_test(_test("T06"), raw, limits=list(LIMITS), policy_source="AUTHORITY_LIMIT")
    assert result.status == INCOMPLETE
    assert any("strictly increasing" in error for error in result.formula_errors)
