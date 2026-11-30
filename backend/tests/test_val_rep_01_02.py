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
T08_OUTPUTS = {"error_set": 0.04, "error_display": 0.18, "fluctuation": 0.15}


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
