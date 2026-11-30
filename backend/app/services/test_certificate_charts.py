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


def _declared_series_lengths(code: str) -> dict[str, int]:
    """How many readings the protocol says this test's series fields carry.

    Read from the blueprint rather than from a literal: the figure has to describe the
    chart the *protocol* defines, and a hard-coded four would go on claiming four after
    the protocol was changed. Only ``series``/``spectrum`` fields that declare a length
    appear; a single-reading test (T07) returns ``{}``, which is how the caller knows it
    has no length to check against. A blueprint that cannot be read returns ``{}`` too —
    the chart then simply makes no completeness claim, rather than inventing one.
    """
    try:
        from app.domain.protocol.blueprint import test_by_code
    except ImportError:  # pragma: no cover - the module is always present in this build
        return {}
    spec = test_by_code(code)
    if spec is None:
        return {}
    return {
        field.key: int(field.length)
        for field in spec.fields
        if field.length is not None
    }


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
        # A level is drawn only when *both* halves of its category exist. Presence was
        # previously tested with ``or``, so a stored ``actual_90`` with no ``dev_90`` — a
        # partially written row, or an engine run that failed one formula — put a 90 %
        # category on the figure whose deviation bar had no value behind it. That is the
        # same defect VAL-REP-01 raised for the 100 % category, at one level down: an
        # empty bar cannot be told from a measured zero. ``and`` is the rule; a level the
        # engine did not fully evaluate is reported in the subtitle instead of drawn.
        levels = [
            str(n) for n in (10, 50, 90)
            if outputs.get(f"actual_{n}") is not None and outputs.get(f"dev_{n}") is not None
        ]
        # levels that carry one half but not the other: named, never plotted
        partial = [
            str(n) for n in (10, 50, 90)
            if (outputs.get(f"actual_{n}") is not None) != (outputs.get(f"dev_{n}") is not None)
        ]
        if levels:
            actual = [_numeric(outputs.get(f"actual_{level}")) for level in levels]
            deviation = [_numeric(outputs.get(f"dev_{level}")) for level in levels]
            # 447 pt at 6.8 pt type; the old wording was 513 pt on a 499 pt drawing and
            # ran 14 pt off the page, which clipped the last words of every T04 chart.
            subtitle = (
                "Measured proportion and deviation at the three programmed steps the "
                "protocol evaluates (100 % is the reference, not a measurement)"
            )
            if len(levels) < 3 or partial:
                # An incomplete figure must say it is incomplete. Silence here would let a
                # two-category chart read as the whole test.
                drawn = ", ".join(f"{level} %" for level in levels)
                missing = ", ".join(f"{level} %" for level in partial)
                subtitle = (
                    f"Partial: {len(levels)} of 3 programmed steps available"
                    + (f" ({drawn})" if drawn else "")
                    + (f" · not plotted, one half of the category missing: {missing}" if missing else "")
                )
            charts.append(
                bar_chart(
                    title=f"{code} · Gradient proportioning accuracy",
                    subtitle=subtitle,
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
        # VAL-REP-02, as corrected after the independent audit of 2.5.4.
        #
        # ``t_set``, ``t_display`` and ``t_ref_raw`` are series of four points each — four
        # programmed oven temperatures. The old branch read them with ``_numeric``, which
        # returns None for a list, so all three collapsed and the test produced no figure.
        #
        # The reference is rebuilt only from what was stored: ``t_ref_corrected`` when the
        # engine kept it, otherwise ``t_ref_raw + ref_offset``, which is the protocol's own
        # definition. A missing or non-numeric ``ref_offset`` is *not* read as zero. A
        # valid 0 means "the calibration certificate states no correction"; a blank means
        # the correction is unknown. On a signed document those are different statements,
        # so the two are kept apart: with no offset on record the raw reading is drawn and
        # labelled *uncorrected*, and no deviation figure is produced at all, because the
        # protocol's error_set/error_display are defined against the corrected reference
        # and a chart computed against anything else would disagree with the table above it.
        t_set = _series_values(raw.get("t_set"))
        t_display = _series_values(raw.get("t_display"))
        t_ref_raw = _series_values(raw.get("t_ref_raw"))
        offset = _numeric(raw.get("ref_offset"))
        t_ref_stored = _series_values(raw.get("t_ref_corrected"))

        if t_ref_stored:
            t_ref = t_ref_stored
            basis = "corrected"
            basis_source = "stored t_ref_corrected"
        elif offset is not None:
            # rounded to 9 decimals only so the printed label reads "4.1", not
            # "4.1000000000000005": binary-float noise from the addition, not a
            # measurement; the stored value is unchanged
            t_ref = [None if value is None else round(value + offset, 9) for value in t_ref_raw]
            basis = "corrected"
            basis_source = f"t_ref_raw + ref_offset ({offset:g})"
        else:
            # not corrected, and not to be presented as if it were
            t_ref = list(t_ref_raw)
            basis = "uncorrected"
            basis_source = "ref_offset missing"

        ref_label = "corrected reference" if basis == "corrected" else "uncorrected raw reference"
        ref_short = "corrected" if basis == "corrected" else "uncorrected"

        # What the protocol says each series should contain. Read from the blueprint rather
        # than hard-coded so the figure follows the protocol if the protocol changes, and so
        # a test whose fields are single readings (T07) declares no expectation at all.
        declared = _declared_series_lengths(code)
        channels = {"t_set": t_set, "t_display": t_display, "t_ref": t_ref}
        expected = {
            "t_set": declared.get("t_set"),
            "t_display": declared.get("t_display"),
            "t_ref": declared.get("t_ref_raw"),
        }
        gaps: list[str] = []
        for name, values in channels.items():
            want = expected.get(name)
            if want:
                have = sum(1 for value in values if value is not None)
                if have != want:
                    gaps.append(f"{name} {have}/{want}")

        points = max((len(values) for values in channels.values()), default=0)
        declared_points = declared.get("t_set")
        if declared_points and points != declared_points:
            gaps.append(f"{declared_points} programmed points recorded {points}")

        # T07 shares this chart name but records single readings, not a four-point series.
        # One point per series is a bar comparison, not a line: a polyline needs two.
        if points == 1:
            # Only the channels this test actually recorded are drawn. T07 has no display
            # channel at all, and printing a category with no reading behind it is the same
            # defect VAL-REP-01 raised for T04 — an empty bar the reader cannot tell from a
            # measured zero.
            drawn = [
                ("set", t_set),
                ("display", t_display),
                ("corrected reference" if basis == "corrected" else "raw reference (no offset)",
                 t_ref),
            ]
            present = [
                (label, series[0]) for label, series in drawn
                if series and series[0] is not None
            ]
            if present:
                if basis == "corrected":
                    note = "Single reading per channel · the reference is corrected with its calibration certificate"
                else:
                    note = (
                        "Single reading per channel · no calibration offset is on record, "
                        "so the reference is the uncorrected raw reading"
                    )
                charts.append(
                    bar_chart(
                        title=f"{code} · Temperature: set, indicated and reference",
                        subtitle=note,
                        labels=[label for label, _value in present],
                        series=[("°C", [value for _label, value in present], BRAND)],
                        unit="°C",
                    )
                )
            return charts

        if points:
            xs = [
                t_set[index] if index < len(t_set) and t_set[index] is not None else float(index + 1)
                for index in range(points)
            ]

            def channel_pairs(values: list[float | None]) -> list[tuple[float, float]]:
                """Only the points that have a reading; nothing is interpolated or padded."""
                return [
                    (xs[index], value)
                    for index, value in enumerate(values[:points])
                    if value is not None
                ]

            # ── the absolute chart: three series against the programmed temperature ──
            absolute: list[tuple[str, list[tuple[float, float]], Any]] = [
                ("T set", channel_pairs(t_set), BRAND),
            ]
            if any(value is not None for value in t_display):
                absolute.append(("T display", channel_pairs(t_display), ACCENT))
            if any(value is not None for value in t_ref):
                absolute.append((f"T ref ({ref_short})", channel_pairs(t_ref), PALETTE[2]))

            claim = "programmed " if declared_points else ""
            if gaps:
                # An incomplete set of readings may not be described as a complete chart.
                title = f"{code} · Oven temperature — incomplete series"
                subtitle = (
                    "Incomplete: "
                    + ", ".join(gaps)
                    + " · only recorded points are drawn"
                    + ("" if basis == "corrected" else f" · {basis_source}")
                )
            else:
                title = f"{code} · Oven temperature across the {points} {claim}set points"
                subtitle = (
                    f"{points} {claim}points · set, indicated and {ref_label} (°C)"
                    + ("" if basis == "corrected" else f" · {basis_source}")
                )
            charts.append(
                line_chart(
                    title=title,
                    subtitle=subtitle,
                    series=absolute,
                    x_label="set point °C",
                    y_label="°C",
                )
            )

            # ── the deviation chart: point-wise, each series against its own limit ──
            #
            # The protocol defines
            #     error_set     = max(abs(t_set     - t_ref_corrected))
            #     error_display = max(abs(t_display - t_ref_corrected))
            # so the figure plots exactly those differences, point by point, against the
            # one reference both formulas use. It previously plotted ``t_display - t_set``
            # as the "error_display" series, which is a different quantity: it compares the
            # instrument with itself and never involves the reference thermometer, so the
            # drawn points could not reproduce the number printed in the table.
            #
            # The two metrics are matched to their own applied limits. They are equal in the
            # shipped authority set (2.0 °C each) but nothing in the protocol requires that,
            # and MANUFACTURER_SPEC already sets error_set to 0.8 °C — a single band taken
            # from whichever metric came first would draw the wrong acceptance line for the
            # other series and turn a failure into a pass, or the reverse.
            def limit_for(metric_key: str) -> float | None:
                for metric in metrics:
                    if str(metric.get("metric_key")) == metric_key:
                        _low, high = _limit_bounds(metric)
                        if high is not None:
                            return abs(high)
                return None

            limit_set = limit_for("error_set")
            limit_display = limit_for("error_display")

            if basis != "corrected":
                # No deviation figure without a corrected reference — see the note above.
                pass
            else:
                ref_name = "T_ref,corrected"
                deviations: list[tuple[str, list[tuple[float, float]], Any]] = []
                bands: list[float | None] = []
                for label, values, limit in (
                    (f"T_set − {ref_name}", t_set, limit_set),
                    (f"T_display − {ref_name}", t_display, limit_display),
                ):
                    pairs = []
                    for index in range(points):
                        a = values[index] if index < len(values) else None
                        b = t_ref[index] if index < len(t_ref) else None
                        pairs.append((xs[index], None if (a is None or b is None) else round(a - b, 9)))
                    if not any(y is not None for _x, y in pairs):
                        continue
                    # the limit this series is judged against, printed in the key so the
                    # association survives the figure being read out of context
                    suffix = f" · limit ≤ {limit:g} °C" if limit is not None else " · no limit on record"
                    deviations.append((label + suffix, pairs, PALETTE[len(deviations) + 1]))
                    if limit is not None:
                        bands.extend([limit, -limit])

                if deviations:
                    if limit_set is not None and limit_set == limit_display:
                        band_text = f"both series against the applied {limit_set:g} °C limit (dashed)"
                    else:
                        band_text = "each series against its own applied limit (dashed)"
                    # The subtitle stays inside the printed width: at 6.8 pt the drawing is
                    # 176 mm wide and the text above was 108 mm past the right edge.
                    charts.append(
                        line_chart(
                            title=f"{code} · Deviation from the corrected reference",
                            subtitle=f"Point-wise |T − {ref_name}| · {band_text}",
                            series=deviations,
                            limits=bands,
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
