"""Regression guards for the two certificate-chart findings.

VAL-REP-01 (T04) and VAL-REP-02 (T08) were raised against Application 2.5.4 /
Protocol 2.1.1. Both were reported as figure defects, and both were: the T04 figure
printed a 100 % category the protocol never computes, and T08 printed no figure at all.
These tests assert against the *drawn primitives*, not against the function's return
value being non-empty — the old T04 code also returned a chart, it just drew a bar from
``None``.
"""

from __future__ import annotations

import pytest
from reportlab.graphics.shapes import Drawing

from app.services.test_certificate_charts import build_test_charts

#: T04 as the engine stores it: three deviations and no 100 % entry, because the
#: protocol normalises on 100 % rather than measuring at it.
T04_OUTPUTS = {
    "actual_10": 10.2, "actual_50": 49.7, "actual_90": 90.4,
    "dev_10": 0.2, "dev_50": -0.3, "dev_90": 0.4,
    "max_abs_dev": 0.4,
}
T04_RAW = {
    "channel_pair": "A/B", "height_0": 10.0, "height_10": 110.0,
    "height_50": 500.0, "height_90": 905.0, "height_100": 1000.0,
}
T04_METRICS = [{
    "metric_key": "max_abs_dev", "value": "0.4", "status": "PASS", "unit": "%",
    "lower": None, "upper": "2.0", "limit_text": "≤ 2.0",
}]

#: T08 as the engine stores it: four programmed temperatures, four readings each.
T08_RAW = {
    "t_set": [25, 40, 50, 60],
    "t_display": [25.1, 39.9, 50.2, 59.8],
    "t_ref_raw": [24.98, 40.03, 49.97, 60.02],
    "ref_offset": 0.02,
    "fluctuation": 0.15,
    "gas_sensor_pass": "PASS",
}
#: ``error_set`` and ``error_display`` are, by the protocol's own formulas, the maxima of
#: |t_set − t_ref_corrected| = 0.05 and |t_display − t_ref_corrected| = 0.24 for the
#: readings above. The values previously written here — 0.04 and 0.18 — agreed with no
#: arithmetic of the inputs at all, and nothing noticed because the figure did not plot
#: the terms of those formulas. A fixture that a chart is checked against must itself be
#: arithmetically sound, so these are the real maxima.
T08_OUTPUTS = {"error_set": 0.05, "error_display": 0.24, "fluctuation": 0.15}


def _bar_chart(drawing: Drawing):  # noqa: ANN202 - reportlab type
    from reportlab.graphics.charts.barcharts import VerticalBarChart

    return next(o for o in drawing.contents if isinstance(o, VerticalBarChart))


def _line_plot(drawing: Drawing):  # noqa: ANN202 - reportlab type
    from reportlab.graphics.charts.lineplots import LinePlot

    return next(o for o in drawing.contents if isinstance(o, LinePlot))


def test_val_rep_01_t04_chart_has_exactly_three_categories() -> None:
    """VAL-REP-01: 10 %, 50 % and 90 % — never a fourth."""
    charts = build_test_charts(
        test={"code": "T04", "name_en": "Gradient"},
        chart="gradient", outputs=T04_OUTPUTS, metrics=T04_METRICS, raw=T04_RAW,
    )
    assert len(charts) == 1
    axis = _bar_chart(charts[0]).categoryAxis
    assert list(axis.categoryNames) == ["10 %", "50 %", "90 %"]


def test_val_rep_01_t04_chart_values_match_the_calculation() -> None:
    """The bars are the stored ``actual_*`` and ``dev_*``, not recomputed or invented."""
    charts = build_test_charts(
        test={"code": "T04", "name_en": "Gradient"},
        chart="gradient", outputs=T04_OUTPUTS, metrics=T04_METRICS, raw=T04_RAW,
    )
    data = _bar_chart(charts[0]).data
    measured = list(data[0])
    deviation = list(data[1])
    assert measured == [T04_OUTPUTS["actual_10"], T04_OUTPUTS["actual_50"], T04_OUTPUTS["actual_90"]]
    assert deviation == [T04_OUTPUTS["dev_10"], T04_OUTPUTS["dev_50"], T04_OUTPUTS["dev_90"]]


def test_val_rep_01_no_bar_is_drawn_from_nothing() -> None:
    """Every plotted value is a real number: the defect was a bar built from ``None``."""
    charts = build_test_charts(
        test={"code": "T04", "name_en": "Gradient"},
        chart="gradient", outputs=T04_OUTPUTS, metrics=T04_METRICS, raw=T04_RAW,
    )
    for series_index, series in enumerate(_bar_chart(charts[0]).data):
        for index in range(len(series)):
            value = series[index]
            assert isinstance(value, float), f"series {series_index} bar {index} has no value"
            assert value == value, f"series {series_index} bar {index} is NaN"


def test_val_rep_02_t08_prints_a_chart_at_all() -> None:
    """VAL-REP-02: T08 used to produce zero figures.

    Two are expected now: the absolute four-point chart the finding asked for, and the
    deviation chart that shows what the test actually judges — on a conforming oven the
    three absolute series sit within a couple of tenths of a degree of each other and draw
    as a single line.
    """
    charts = build_test_charts(
        test={"code": "T08", "name_en": "Oven"},
        chart="temperature", outputs=T08_OUTPUTS, metrics=[], raw=T08_RAW,
    )
    assert len(charts) >= 1, "T08 must print at least the four-point chart"
    # the first is the absolute chart the finding named; it must be a line, not a bar
    assert _line_plot(charts[0]) is not None


def test_val_rep_02_t08_plots_four_points_per_series() -> None:
    """Three series — set, display, corrected reference — each with the four real points."""
    charts = build_test_charts(
        test={"code": "T08", "name_en": "Oven"},
        chart="temperature", outputs=T08_OUTPUTS, metrics=[], raw=T08_RAW,
    )
    plot = _line_plot(charts[0])
    assert len(plot.data) == 3, "set, display and corrected reference"
    for series in plot.data:
        assert len(series) == 4, f"expected the four programmed points, got {len(series)}"


def test_val_rep_02_corrected_reference_follows_the_protocol_formula() -> None:
    """``t_ref_corrected = t_ref_raw + ref_offset`` — the protocol's own definition."""
    charts = build_test_charts(
        test={"code": "T08", "name_en": "Oven"},
        chart="temperature", outputs=T08_OUTPUTS, metrics=[], raw=T08_RAW,
    )
    plot = _line_plot(charts[0])
    corrected = [y for _x, y in plot.data[2]]
    expected = [raw + T08_RAW["ref_offset"] for raw in T08_RAW["t_ref_raw"]]
    assert corrected == pytest.approx(expected)


def test_val_rep_02_display_series_is_the_stored_reading() -> None:
    """The drawn display series equals ``t_display`` — nothing interpolated."""
    charts = build_test_charts(
        test={"code": "T08", "name_en": "Oven"},
        chart="temperature", outputs=T08_OUTPUTS, metrics=[], raw=T08_RAW,
    )
    plot = _line_plot(charts[0])
    drawn = [y for _x, y in plot.data[1]]
    assert drawn == pytest.approx(T08_RAW["t_display"])


def test_val_rep_02_honours_a_stored_corrected_series() -> None:
    """When the engine did store ``t_ref_corrected``, it is used verbatim."""
    raw = dict(T08_RAW)
    raw["t_ref_corrected"] = [25.0, 40.05, 49.99, 60.04]
    charts = build_test_charts(
        test={"code": "T08", "name_en": "Oven"},
        chart="temperature", outputs=T08_OUTPUTS, metrics=[], raw=raw,
    )
    plot = _line_plot(charts[0])
    assert [y for _x, y in plot.data[2]] == pytest.approx(raw["t_ref_corrected"])


# ══════════════════════════════════════════════════════════════════════════════
# Independent audit of 2.5.4 — corrective change
#
# Five findings were raised against the figures above. Each test below fails on the
# 2.5.4 code as shipped and passes after the correction, so the suite is a guard
# against the defect returning, not a description of the code that happens to pass.
#
#   A1  T04 included a category when only one of actual_N / dev_N was stored.
#   A2  The T08 deviation figure plotted T_display − T_set, which is not the
#       protocol's error_display (that is |T_display − T_ref_corrected|).
#   A3  One limit was picked for both deviation series.
#   A4  A missing ref_offset was silently read as zero and labelled "corrected".
#   A5  An incomplete series was described as four programmed points.
# ══════════════════════════════════════════════════════════════════════════════

from reportlab.graphics.charts.legends import Legend  # noqa: E402
from reportlab.graphics.shapes import Line  # noqa: E402

# aliased: a plain ``test_by_code`` import is collected by pytest as a test function
from app.domain.protocol.blueprint import test_by_code as lookup_test_spec  # noqa: E402


def _charts(outputs, raw, metrics=None, code="T08"):
    return build_test_charts(
        test={"code": code, "name_en": "Oven" if code == "T08" else "Cooler"},
        chart="temperature" if code in ("T07", "T08") else "gradient",
        outputs=outputs,
        metrics=metrics or [],
        raw=raw,
    )


def _strings(drawing):  # noqa: ANN202
    return [o.text for o in drawing.contents if hasattr(o, "text")]


def _legend_names(drawing):  # noqa: ANN202
    legend = next(o for o in drawing.contents if isinstance(o, Legend))
    return [name for _colour, name in legend.colorNamePairs]


def _dashed_y_values(drawing):  # noqa: ANN202
    """The y position of every dashed acceptance line actually drawn."""
    return [
        round(o.y1, 6)
        for o in drawing.contents
        if isinstance(o, Line) and getattr(o, "strokeDashArray", None)
    ]


def _printed_limit_texts(drawing):  # noqa: ANN202
    """The numbers printed beside the dashed lines."""
    found = []
    for text in _strings(drawing):
        try:
            found.append(float(text))
        except (TypeError, ValueError):
            continue
    return found


def _deviation_chart(charts):  # noqa: ANN202
    """The T08 chart whose title names the corrected reference."""
    for chart in charts:
        if any("Deviation from the corrected reference" in text for text in _strings(chart)):
            return chart
    raise AssertionError("no deviation chart was produced")


# ── A1: T04 — a category needs both halves ───────────────────────────────────

@pytest.mark.parametrize("missing", ["dev_90", "actual_90", "actual_10", "dev_50"])
def test_t04_category_requires_both_actual_and_dev(missing: str) -> None:
    """A level is plotted only when both ``actual_N`` and ``dev_N`` exist."""
    outputs = dict(T04_OUTPUTS)
    del outputs[missing]
    charts = _charts(outputs, T04_RAW, T04_METRICS, code="T04")
    names = list(_bar_chart(charts[0]).categoryAxis.categoryNames)
    level = missing.split("_")[1]
    assert f"{level} %" not in names, f"{level} % was drawn without its {missing}"
    assert len(names) == 2, f"expected the two complete levels, got {names}"


def test_t04_a_half_written_category_is_named_not_drawn() -> None:
    """Dropping the level silently would be the same lie in the other direction."""
    outputs = dict(T04_OUTPUTS)
    del outputs["dev_90"]
    charts = _charts(outputs, T04_RAW, T04_METRICS, code="T04")
    subtitle = _strings(charts[0])[1]
    assert "Partial" in subtitle
    assert "2 of 3" in subtitle
    assert "90 %" in subtitle, "the missing level must be named in the subtitle"


def test_t04_complete_data_makes_no_partial_claim() -> None:
    charts = _charts(T04_OUTPUTS, T04_RAW, T04_METRICS, code="T04")
    subtitle = _strings(charts[0])[1]
    assert "Partial" not in subtitle
    assert list(_bar_chart(charts[0]).categoryAxis.categoryNames) == ["10 %", "50 %", "90 %"]


def test_t04_a_null_output_counts_as_missing() -> None:
    """``actual_90`` present but null is not a value — it may not become a category."""
    outputs = dict(T04_OUTPUTS, actual_90=None)
    charts = _charts(outputs, T04_RAW, T04_METRICS, code="T04")
    names = list(_bar_chart(charts[0]).categoryAxis.categoryNames)
    assert "90 %" not in names


# ── A2: T08 — the deviation series must be the protocol's difference ─────────

def test_t08_deviation_coordinates_are_the_protocol_differences() -> None:
    """x is the set point, y is ``T − T_ref_corrected``, point by point.

    The expected values are computed from the protocol's own formulas, read out of the
    blueprint, not from the figure: ``error_set`` is the max of the first series and
    ``error_display`` the max of the second, so this asserts the drawn points *are* the
    terms of the two formulas.
    """
    spec = lookup_test_spec("T08")
    formula = {f.key: f.expression for f in spec.formulas}
    assert formula["error_set"] == "max(abs(t_set - (t_ref_raw + ref_offset)))"
    assert formula["error_display"] == "max(abs(t_display - (t_ref_raw + ref_offset)))"

    charts = _charts(T08_OUTPUTS, T08_RAW)
    plot = _line_plot(_deviation_chart(charts))

    corrected = [raw + T08_RAW["ref_offset"] for raw in T08_RAW["t_ref_raw"]]
    expected_set = [a - b for a, b in zip(T08_RAW["t_set"], corrected)]
    expected_display = [a - b for a, b in zip(T08_RAW["t_display"], corrected)]

    assert len(plot.data) == 2
    assert [x for x, _y in plot.data[0]] == pytest.approx(T08_RAW["t_set"])
    assert [x for x, _y in plot.data[1]] == pytest.approx(T08_RAW["t_set"])
    assert [y for _x, y in plot.data[0]] == pytest.approx(expected_set, abs=1e-9)
    assert [y for _x, y in plot.data[1]] == pytest.approx(expected_display, abs=1e-9)

    # and the maxima of the plotted points reproduce the two stored metrics
    assert max(abs(y) for _x, y in plot.data[0]) == pytest.approx(T08_OUTPUTS["error_set"], abs=1e-9)
    assert max(abs(y) for _x, y in plot.data[1]) == pytest.approx(T08_OUTPUTS["error_display"], abs=1e-9)


def test_t08_display_series_is_not_the_display_minus_set_difference() -> None:
    """The withdrawn series: ``T_display − T_set`` never involves the reference."""
    charts = _charts(T08_OUTPUTS, T08_RAW)
    plot = _line_plot(_deviation_chart(charts))
    withdrawn = [a - b for a, b in zip(T08_RAW["t_display"], T08_RAW["t_set"])]
    drawn = [round(y, 9) for _x, y in plot.data[1]]
    assert drawn != pytest.approx(withdrawn), "T_display − T_set was plotted again"
    assert max(abs(y) for y in drawn) != pytest.approx(max(abs(y) for y in withdrawn))


def test_t08_the_old_reference_series_is_gone() -> None:
    """No series may be labelled against the set point; the reference is the baseline."""
    charts = _charts(T08_OUTPUTS, T08_RAW)
    names = _legend_names(_deviation_chart(charts))
    assert all("T_ref" in name for name in names), names
    assert not any("− T_set" in name or "- T_set" in name for name in names), names


def test_t08_deviation_is_not_drawn_without_a_corrected_reference() -> None:
    """The formula needs a corrected reference; the raw reading is not a substitute."""
    raw = {k: v for k, v in T08_RAW.items() if k != "ref_offset"}
    charts = _charts(T08_OUTPUTS, raw)
    assert not any("Deviation" in text for chart in charts for text in _strings(chart))


# ── A3: each deviation series keeps its own limit ────────────────────────────

def _limit_metrics(error_set: float, error_display: float) -> list[dict]:
    return [
        {"metric_key": "error_set", "value": "0.04", "unit": "°C", "status": "PASS",
         "min_value": None, "max_value": str(error_set), "limit_text": f"≤ {error_set:g}"},
        {"metric_key": "error_display", "value": "0.18", "unit": "°C", "status": "PASS",
         "min_value": None, "max_value": str(error_display), "limit_text": f"≤ {error_display:g}"},
    ]


def test_t08_different_limits_are_not_collapsed_to_one() -> None:
    """MANUFACTURER_SPEC sets error_set to 0.8 °C; error_display stays at 2.0 °C.

    Picking the first metric's limit for both series would draw 0.8 °C for the display
    deviation as well and show a conforming 1.5 °C reading as a failure.
    """
    charts = _charts(T08_OUTPUTS, T08_RAW, _limit_metrics(0.8, 2.0))
    deviation = _deviation_chart(charts)
    printed = _printed_limit_texts(deviation)
    assert 0.8 in [round(v, 6) for v in printed]
    assert 2.0 in [round(v, 6) for v in printed]
    # both bounds of each band are drawn: ±0.8 and ±2.0
    assert len(_dashed_y_values(deviation)) == 4


def test_t08_each_series_label_states_its_own_limit() -> None:
    charts = _charts(T08_OUTPUTS, T08_RAW, _limit_metrics(0.8, 2.0))
    names = _legend_names(_deviation_chart(charts))
    assert any("T_set" in name and "0.8" in name for name in names), names
    assert any("T_display" in name and "2" in name and "0.8" not in name for name in names), names


def test_t08_equal_limits_are_still_one_band() -> None:
    """The shipped authority set applies 2.0 °C to both: the figure must not double it."""
    charts = _charts(T08_OUTPUTS, T08_RAW, _limit_metrics(2.0, 2.0))
    deviation = _deviation_chart(charts)
    assert len(_dashed_y_values(deviation)) == 2
    subtitle = _strings(deviation)[1]
    assert "both series" in subtitle


def test_t08_a_missing_metric_draws_no_band_for_it() -> None:
    """An absent evaluation is not a zero limit, and not the other metric's limit."""
    metrics = [_limit_metrics(0.8, 2.0)[0]]
    charts = _charts(T08_OUTPUTS, T08_RAW, metrics)
    deviation = _deviation_chart(charts)
    names = _legend_names(deviation)
    assert any("no limit on record" in name for name in names), names
    assert len(_dashed_y_values(deviation)) == 2


# ── A4: a missing offset is not a zero offset ────────────────────────────────

def test_t08_missing_ref_offset_is_not_replaced_by_zero() -> None:
    raw = {k: v for k, v in T08_RAW.items() if k != "ref_offset"}
    charts = _charts(T08_OUTPUTS, raw)
    reference = [y for _x, y in _line_plot(charts[0]).data[2]]
    assert reference == pytest.approx(T08_RAW["t_ref_raw"]), "raw readings were shifted"
    assert reference != pytest.approx([r + 0.02 for r in T08_RAW["t_ref_raw"]])


def test_t08_uncorrected_readings_are_not_labelled_corrected() -> None:
    raw = {k: v for k, v in T08_RAW.items() if k != "ref_offset"}
    charts = _charts(T08_OUTPUTS, raw)
    names = _legend_names(charts[0])
    assert any("uncorrected" in name for name in names), names
    assert not any("corrected" in name and "uncorrected" not in name for name in names), names
    subtitle = _strings(charts[0])[1]
    assert "ref_offset missing" in subtitle


@pytest.mark.parametrize("blank", ["", None, "n/a"])
def test_a_non_numeric_offset_is_treated_as_missing(blank) -> None:
    raw = dict(T08_RAW, ref_offset=blank)
    charts = _charts(T08_OUTPUTS, raw)
    names = _legend_names(charts[0])
    assert any("uncorrected" in name for name in names), names
    assert not any("Deviation" in text for chart in charts for text in _strings(chart))


def test_a_valid_zero_offset_is_a_correction_not_missing_data() -> None:
    """``ref_offset = 0`` states "no correction applies" and must be labelled corrected."""
    raw = dict(T08_RAW, ref_offset=0)
    charts = _charts(T08_OUTPUTS, raw)
    names = _legend_names(charts[0])
    assert any("corrected" in name and "uncorrected" not in name for name in names), names
    assert "ref_offset missing" not in _strings(charts[0])[1]
    assert len(charts) == 2, "a zero offset still supports the deviation figure"


def test_zero_offset_and_missing_offset_are_distinguishable() -> None:
    """The two produce different figures — that is the whole of finding A4."""
    zero = _charts(T08_OUTPUTS, dict(T08_RAW, ref_offset=0))
    missing = _charts(T08_OUTPUTS, {k: v for k, v in T08_RAW.items() if k != "ref_offset"})
    assert len(zero) != len(missing)
    assert _strings(zero[0])[1] != _strings(missing[0])[1]


# ── A5: incomplete data is never described as complete ───────────────────────

def test_t08_short_series_is_labelled_incomplete() -> None:
    raw = dict(T08_RAW, t_display=[25.1, 39.9, 50.2])
    charts = _charts(T08_OUTPUTS, raw)
    title = _strings(charts[0])[0]
    subtitle = _strings(charts[0])[1]
    assert "incomplete" in title.lower()
    assert "t_display 3/4" in subtitle
    assert "4 programmed points" not in subtitle


def test_t08_short_series_is_not_padded_to_four_points() -> None:
    """No interpolated or zero-filled point may appear to complete the series."""
    raw = dict(T08_RAW, t_display=[25.1, 39.9, 50.2])
    charts = _charts(T08_OUTPUTS, raw)
    lengths = [len(series) for series in _line_plot(charts[0]).data]
    assert lengths == [4, 3, 4], lengths


def test_t08_five_readings_against_four_programmed_points_is_flagged() -> None:
    raw = dict(T08_RAW, t_ref_raw=[24.98, 40.03, 49.97, 60.02, 60.5])
    charts = _charts(T08_OUTPUTS, raw)
    subtitle = _strings(charts[0])[1]
    assert "Incomplete" in subtitle
    assert "4 programmed points recorded 5" in subtitle


def test_t08_complete_series_still_claims_four_points() -> None:
    charts = _charts(T08_OUTPUTS, T08_RAW)
    subtitle = _strings(charts[0])[1]
    assert "4 programmed points" in subtitle
    assert "Incomplete" not in subtitle


def test_series_lengths_come_from_the_protocol_not_a_literal() -> None:
    from app.services.test_certificate_charts import _declared_series_lengths

    spec = lookup_test_spec("T08")
    declared = {f.key: f.length for f in spec.fields if f.length is not None}
    assert _declared_series_lengths("T08") == declared
    # T07 records single readings, so it declares nothing to be incomplete against
    assert _declared_series_lengths("T07") == {}


# ── T07: the single-reading figure must not regress ──────────────────────────

T07_RAW = {"t_set": 4.0, "t_ref_raw": 4.2, "ref_offset": -0.1}
T07_METRICS = [{"metric_key": "error_abs", "value": "0.1", "unit": "°C", "status": "PASS",
                "min_value": None, "max_value": "3.0", "limit_text": "≤ 3.0"}]


def test_t07_single_reading_is_a_bar_not_a_line() -> None:
    charts = _charts({}, T07_RAW, T07_METRICS, code="T07")
    assert len(charts) == 1
    dates = _bar_chart(charts[0])
    assert list(dates.categoryAxis.categoryNames) == ["set", "corrected reference"]
    values = [list(series) for series in dates.data]
    assert values == [[4.0, pytest.approx(4.1)]]


def test_t07_uses_the_corrected_reference() -> None:
    charts = _charts({}, T07_RAW, T07_METRICS, code="T07")
    values = list(_bar_chart(charts[0]).data[0])
    assert values[1] == pytest.approx(T07_RAW["t_ref_raw"] + T07_RAW["ref_offset"])


def test_t07_has_no_display_category() -> None:
    """T07 records no display channel; an empty bar would read as a measured zero."""
    charts = _charts({}, T07_RAW, T07_METRICS, code="T07")
    names = list(_bar_chart(charts[0]).categoryAxis.categoryNames)
    assert "display" not in names


def test_t07_without_offset_is_labelled_uncorrected() -> None:
    charts = _charts({}, {"t_set": 4.0, "t_ref_raw": 4.2}, T07_METRICS, code="T07")
    assert list(_bar_chart(charts[0]).categoryAxis.categoryNames) == ["set", "raw reference (no offset)"]
    assert "no calibration offset is on record" in _strings(charts[0])[1]


def test_t07_does_not_claim_programmed_points() -> None:
    charts = _charts({}, T07_RAW, T07_METRICS, code="T07")
    assert not any("programmed points" in text for text in _strings(charts[0]))
