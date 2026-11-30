"""Which charts a given test's certificate carries, and from what.

``certificate_charts`` knows how to draw; this module knows *what* to draw for each of
the twenty tests, using only what was stored with the result:

* ``raw_inputs_jsonb`` — the readings exactly as entered (scalars, or lists for the
  series tests);
* ``calculated_outputs_jsonb`` — every formula the engine evaluated (means, SDs, %RSD,
  slopes, deviations);
* ``metric_evaluations_jsonb`` — each metric with the limit that was applied and the
  verdict, including the printed limit text.

Nothing else is consulted, so the figures on a certificate cannot show a number that is
not also on its table. A test with no numeric content (a leak-sensor check, a
"pressure limiter PASS" acknowledgement) produces no chart at all rather than a
decorative empty frame, and the caller prints the value tables alone.
"""

from __future__ import annotations

from typing import Any

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle

from app.services.certificate_charts import (
    ACCENT,
    BRAND,
    FAIL_COLOR,
    PASS_COLOR,
    bar_chart,
    gauge,
    line_chart,
)

#: Colour per series index, in the order used across the application.
PALETTE = [BRAND, ACCENT, colors.HexColor("#1d4ed8"), colors.HexColor("#6b7280")]


def _numeric(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _series_values(raw: Any) -> list[float | None]:
    if isinstance(raw, list):
        return [_numeric(item) for item in raw]
    single = _numeric(raw)
    return [single] if single is not None else []


def _limit_bounds(metric: dict[str, Any]) -> tuple[float | None, float | None]:
    """The applied limit as numbers, from the structured fields the engine stored."""
    low = _numeric(metric.get("min_value"))
    high = _numeric(metric.get("max_value"))
    if low is not None or high is not None:
        return low, high
    # older rows carry only the printed form ("≤ 2.0 %"); read the first number out of it
    text = str(metric.get("limit_text") or "")
    import re

    numbers = [float(match) for match in re.findall(r"-?\d+(?:\.\d+)?", text)]
    if not numbers:
        return None, None
    if "…" in text or "between" in text.lower():
        return (numbers[0], numbers[1]) if len(numbers) > 1 else (None, numbers[0])
    if "≥" in text:
        return numbers[0], None
    return None, numbers[0]


def build_test_charts(
    *,
    test: dict[str, Any],
    chart: str,
    outputs: dict[str, Any],
    metrics: list[dict[str, Any]],
    raw: dict[str, Any],
    lang: str = "en",
) -> list[Any]:
    """Return the drawings this test's certificate should carry, in reading order."""
    charts: list[Any] = []
    code = str(test.get("code", ""))
    name = test.get("name_en", code)

    if chart == "flow":
        # three set points × ten replicates: the accuracy curve and the control chart.
        nominals = [1.0, 1.5, 2.0]
        keys = ["p1000", "p1500", "p2000"]
        accuracies = [_numeric(outputs.get(f"acc_{key}")) for key in keys]
        rsds = [_numeric(outputs.get(f"rsd_{key}")) for key in keys]
        accuracy_limit = None
        for metric in metrics:
            if str(metric.get("metric_key")) == "max_abs_error" and accuracy_limit is None:
                _low, accuracy_limit = _limit_bounds(metric)
        band = abs(accuracy_limit or 2.0)
        charts.append(
            bar_chart(
                title=f"{code} · Accuracy and %RSD by set point",
                subtitle=f"Nominal flow 1.000 / 1.500 / 2.000 mL/min · accepted ±{band:g} % accuracy, %RSD ≤ 1.0 %",
                labels=[f"{nominal:g} mL/min" for nominal in nominals],
                series=[
                    ("%accuracy", accuracies, BRAND),
                    ("%RSD", rsds, ACCENT),
                ],
                limits=[band, -band],
                unit="%",
            )
        )
        # One series per set point, each on its own nominal, so the acceptance band of a
        # set point is a flat segment the reader can follow instead of one global band
        # that fits none of them. The x axis continues across the three rows: reading 11
        # is the first replicate of 1.500 mL/min, which is how the bench numbered them.
        points_series: list[tuple[str, list[tuple[float, float]], Any]] = []
        bands: list[float | None] = []
        cursor = 0
        for position, (nominal, key) in enumerate(zip(nominals, ("flow_p1000", "flow_p1500", "flow_p2000"))):
            values = _series_values(raw.get(key))
            if not values:
                continue
            points_series.append(
                (
                    f"{nominal:g} mL/min",
                    [(float(cursor + index + 1), float(value)) for index, value in enumerate(values) if value is not None],
                    PALETTE[position % len(PALETTE)],
                )
            )
            bands.append(nominal * (1 + band / 100))
            bands.append(nominal * (1 - band / 100))
            cursor += len(values)
        if points_series:
            total = cursor
            charts.append(
                line_chart(
                    title=f"{code} · Replicate control chart",
                    subtitle=(
                        f"{total} readings in run order · each set point plotted on its own nominal "
                        "with its acceptance band (dashed)"
                    ),
                    series=points_series,
                    limits=bands,
                    x_label="reading #",
                    y_label="mL/min",
                )
            )
        return charts

    if chart == "gradient":
        # VAL-REP-01. The protocol computes a deviation at 10, 50 and 90 % only: the
        # formulas are ``actual_N = (h_N - h_0) / (h_100 - h_0)`` and ``dev_N`` for
        # N ∈ {10, 50, 90}. 100 % is the normalisation point of that ratio, not an
        # independent measurement — it is 100 by construction and its deviation is 0 by
        # construction. Listing it here made the certificate print a fourth category
        # whose two series had no values behind them, so the figure disagreed with the
        # calculation it was supposed to show. The steps are read from the stored outputs
        # rather than hard-coded, so the figure cannot drift from the engine again: a
        # level appears only when the engine actually evaluated it.
        levels = [
            str(n) for n in (10, 50, 90)
            if f"actual_{n}" in outputs or f"dev_{n}" in outputs
        ]
        if levels:
            actual = [_numeric(outputs.get(f"actual_{level}")) for level in levels]
            deviation = [_numeric(outputs.get(f"dev_{level}")) for level in levels]
            charts.append(
                bar_chart(
                    title=f"{code} · Gradient proportioning accuracy",
                    subtitle=(
                        "Measured proportion and deviation at the three programmed steps "
                        "the protocol evaluates (100 % is the normalisation reference, "
                        "not a measurement)"
                    ),
                    labels=[f"{level} %" for level in levels],
                    series=[("measured %", actual, BRAND), ("deviation %", deviation, ACCENT)],
                    unit="%",
                )
            )
        return charts

    if chart == "linearity":
        xs = _series_values(raw.get("concs")) or _series_values(raw.get("volumes"))
        ys = _series_values(raw.get("heights")) or _series_values(raw.get("linearity_areas"))
        xs = [value for value in xs if value is not None]
        ys = [value for value in ys if value is not None]
        if len(xs) >= 2 and len(ys) >= 2:
            slope = _numeric(outputs.get("slope")) or _numeric(outputs.get("ols_slope"))
            intercept = _numeric(outputs.get("intercept")) or _numeric(outputs.get("ols_intercept"))
            title = f"{code} · Linearity"
            subtitle = "Measured response against the injected level"
            if slope is not None:
                subtitle += f" · fitted y = {slope:.6g}x {'+' if (intercept or 0) >= 0 else '−'} {abs(intercept or 0):.4g}"
            series: list[tuple[str, list[tuple[float, float]], Any]] = [
                ("measured", list(zip(xs, ys)), BRAND),
            ]
            if slope is not None:
                fitted = [slope * x + (intercept or 0.0) for x in xs]
                series.append(("OLS fit", list(zip(xs, fitted)), ACCENT))
            charts.append(
                line_chart(
                    title=title,
                    subtitle=subtitle,
                    series=series,
                    x_label="level",
                    y_label="response",
                )
            )
        return charts

    if chart == "repeatability":
        rts = _series_values(raw.get("rt_values"))
        areas = _series_values(raw.get("areas"))
        baseline = _series_values(raw.get("baseline"))

        def numbered(values: list[float | None]) -> list[tuple[float, float]]:
            return [
                (float(index + 1), float(value))
                for index, value in enumerate(values)
                if value is not None
            ]

        if rts:
            charts.append(
                line_chart(
                    title=f"{code} · Retention time by injection",
                    subtitle="Each point is one injection; a drift here is a pump or column problem",
                    series=[("RT (min)", numbered(rts), BRAND)],
                    x_label="injection",
                    y_label="min",
                )
            )
        if areas:
            charts.append(
                line_chart(
                    title=f"{code} · Peak area by injection",
                    subtitle="Repeatability of the detector response",
                    series=[("area", numbered(areas), ACCENT)],
                    x_label="injection",
                    y_label="area",
                )
            )
        if baseline:
            mean = sum(value for value in baseline if value is not None) / max(
                1, len([value for value in baseline if value is not None])
            )
            spread = _numeric(outputs.get("baseline_sd")) or _numeric(outputs.get("sd_baseline"))
            charts.append(
                line_chart(
                    title=f"{code} · Baseline over 30-second segments",
                    subtitle="Noise and drift of the UV baseline · mean and ±2 SD if recorded",
                    series=[("mAU", numbered(baseline), BRAND)],
                    limits=[mean, mean + 2 * spread, mean - 2 * spread] if spread else [mean],
                    x_label="segment",
                    y_label="mAU",
                )
            )
        return charts

    if chart == "spectrum":
        pairs = [
            ("peak 205 nm", _numeric(outputs.get("peak_205"))),
            ("valley 245 nm", _numeric(outputs.get("valley_245"))),
            ("peak 273 nm", _numeric(outputs.get("peak_273"))),
        ]
        present = [(label, value) for label, value in pairs if value is not None]
        if present:
            charts.append(
                bar_chart(
                    title=f"{code} · Spectrum landmarks",
                    subtitle="Detected maxima and minimum of the caffeine scan",
                    labels=[label for label, _value in present],
                    series=[("AU", [value for _label, value in present], BRAND)],
                    unit="AU",
                )
            )
        return charts

    if chart == "temperature":
        # VAL-REP-02. ``t_set``, ``t_display`` and ``t_ref_raw`` are series of four
        # points each — four programmed oven temperatures. The old branch read them with
        # ``_numeric``, which returns None for a list, so all three values collapsed and
        # the test produced no figure at all. It also looked for ``t_ref_corrected`` in
        # the calculated outputs, but that key is an element-wise series the engine keeps
        # in ``raw_inputs``, so even a scalar reading would have missed it.
        #
        # The corrected reference is rebuilt here exactly as the protocol defines it,
        # ``t_ref_corrected = t_ref_raw + ref_offset``, from the same two stored inputs the
        # engine used. Recomputing an addition is not re-deriving a measurement: no
        # acceptance decision depends on it, and the stored outputs remain the authority
        # for ``error_set`` and ``error_display``, which are printed in the table.
        t_set = _series_values(raw.get("t_set"))
        t_display = _series_values(raw.get("t_display"))
        t_ref_raw = _series_values(raw.get("t_ref_raw"))
        offset = _numeric(raw.get("ref_offset")) or 0.0
        # Prefer an element-wise corrected series if one was stored, and fall back to the
        # protocol's own definition only when it was not.
        t_ref = _series_values(raw.get("t_ref_corrected"))
        if not t_ref:
            t_ref = [None if value is None else value + offset for value in t_ref_raw]

        points = max(len(t_set), len(t_display), len(t_ref))

        def pad(series: list[float | None]) -> list[float | None]:
            return series + [None] * (points - len(series))

        # T07 shares this chart name but records single readings, not a four-point
        # series. One point per series is a bar comparison, not a line: a polyline needs
        # two. Branching on the number of points keeps both tests on a figure that
        # actually exists rather than crashing the certificate for one of them.
        if points == 1:
            # Only the channels this test actually recorded are drawn. T07 has no display
            # channel at all, and printing a category with no reading behind it is the
            # same defect VAL-REP-01 raised for T04 — an empty bar the reader cannot tell
            # from a zero.
            channels = [
                ("set", t_set), ("display", t_display), ("corrected reference", t_ref),
            ]
            present = [(label, series[0]) for label, series in channels if series and series[0] is not None]
            if present:
                charts.append(
                    bar_chart(
                        title=f"{code} · Temperature: set, indicated and reference",
                        subtitle=(
                            "Single reading per channel · the reference is corrected with "
                            "its calibration certificate"
                        ),
                        labels=[label for label, _value in present],
                        series=[("°C", [value for _label, value in present], BRAND)],
                        unit="°C",
                    )
                )
            return charts

        if points:
            t_set, t_display, t_ref = pad(t_set), pad(t_display), pad(t_ref)
            # The x axis is the *programmed* temperature, which is what the technician
            # actually set; the three series are plotted against it so a reader can see,
            # at each step, how far the display and the reference sat from the set point.
            xs = [value if value is not None else float(index + 1)
                  for index, value in enumerate(t_set)]
            charts.append(
                line_chart(
                    title=f"{code} · Oven temperature across the four set points",
                    subtitle=(
                        f"{points} programmed points · set, indicated and "
                        "certificate-corrected reference (°C)"
                    ),
                    series=[
                        ("T set", list(zip(xs, t_set)), BRAND),
                        ("T display", list(zip(xs, t_display)), ACCENT),
                        ("T ref (corrected)", list(zip(xs, t_ref)), PALETTE[2]),
                    ],
                    x_label="set point °C",
                    y_label="°C",
                )
            )
            # The absolute chart above is the honest picture of the measurement, and on a
            # conforming oven the three series are a few tenths of a degree apart — so they
            # draw as one line and the reader cannot see what was judged. The limits this
            # test applies are on the *differences* (error_set, error_display), so those are
            # plotted separately against the accepted band. Same stored points, no
            # recomputation beyond the two subtractions the protocol itself defines.
            error_series = []
            for label, other in (("T display − T set", t_display), ("T ref − T set", t_ref)):
                pairs = [
                    (x, None if (a is None or b is None) else a - b)
                    for x, a, b in zip(xs, other, t_set)
                ]
                if any(y is not None for _x, y in pairs):
                    error_series.append((label, pairs, PALETTE[len(error_series) + 1]))
            if error_series:
                # The stored limit may be structured (max_value) or only printed
                # ("≤ 2 °C"), depending on the row's age; ``_limit_bounds`` reads both,
                # which is the same path the gauges already rely on.
                limit_values = [
                    bound for m in metrics
                    if str(m.get("metric_key")) in ("error_set", "error_display")
                    for bound in [_limit_bounds(m)[1]]
                    if bound is not None
                ]
                band = [limit_values[0], -limit_values[0]] if limit_values else None
                charts.append(
                    line_chart(
                        title=f"{code} · Deviation from the set point",
                        subtitle=(
                            "Each reading minus the programmed temperature · the dashed "
                            "line is the applied acceptance limit"
                        ),
                        series=error_series,
                        limits=band,
                        x_label="set point °C",
                        y_label="°C",
                    )
                )
        return charts

    # Everything else is judged on one number per metric: draw each metric against its
    # own accepted band, one gauge per metric, so a reader sees how close to the edge the
    # measurement sits rather than only whether it passed.
    for metric in metrics:
        value = _numeric(metric.get("value"))
        if value is None:
            continue
        low, high = _limit_bounds(metric)
        if low is None and high is None:
            continue
        key = str(metric.get("metric_key", ""))
        unit = str(metric.get("unit") or "")
        status = str(metric.get("status") or "")
        charts.append(
            gauge(
                title=f"{code} · {key}",
                subtitle=f"{status} · applied limit {metric.get('limit_text') or '—'}",
                measured=value,
                # a nominal is printed only when the acceptance is a two-sided band; a
                # "≤" limit has no centre to sit in
                nominal=(low + high) / 2 if low is not None and high is not None else None,
                lower=low,
                upper=high,
                unit=unit,
            )
        )

    # A "share of the applied limit" summary makes the metrics comparable even when they
    # carry different units (nm, mV, MPa, mAU), which is the same idea the screen uses.
    shares = []
    labels = []
    for metric in metrics:
        value = _numeric(metric.get("value"))
        low, high = _limit_bounds(metric)
        # Only an *upper* bound can be read as "how much of the limit was used". A ≥ limit
        # (lamp energy, for instance) is inverted: 1850 mV against a floor of 800 mV would
        # plot at 231 % and read as a failure when it is the most conforming value on the
        # sheet. Those metrics are shown as rulers above instead.
        bound = high if high not in (None, 0) else None
        if value is None or not bound:
            continue
        labels.append(str(metric.get("metric_key")))
        shares.append(round(abs(value) / abs(bound) * 100, 2))
    if len(labels) >= 2:
        charts.append(
            bar_chart(
                title=f"{code} · Each metric as a share of its applied limit",
                subtitle="100 % is the acceptance limit; anything above it is a failure",
                labels=labels,
                series=[("% of limit", shares, BRAND)],
                limits=[100.0],
                unit="%",
            )
        )
    return charts


def chart_note(has_charts: bool) -> str:  # noqa: ARG001 - signature kept for callers
    """No explanatory note is printed under the charts.

    Release 2.5.1 removed it at the laboratory's request. The text explained where the
    figures come from and that the dashed lines are the applied limit — useful to the person
    building the certificate, noise on a signed document that already states its limits in
    section 3. The function stays so that a caller reads as a sentence (the chart page is
    asked for its note, and the answer is "there is none") rather than the caller learning
    the shape of the renderer.
    """
    return ""
