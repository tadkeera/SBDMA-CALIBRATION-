"""Per-test calibration certificate.

The run-level certificate attests a whole calibration campaign. The laboratory also has
to hand a customer a document for **one** measurement — an oven temperature check, a
wavelength accuracy verification — without the other nineteen tests in the annex. This
module renders that document: the same official letterhead, the instrument and reference
standard identification, the raw readings the analyst entered, the computed results with
the limit that was applied, the verdict, the date and the two electronic signatures (Analysis, then the Calibration
Manager who approved it).

It reuses the letterhead and typography of ``report_service`` deliberately rather than
re-implementing them: a second copy of the header would drift, and the header is the one
part of the page a regulator recognises instantly.

The payload is assembled by ``ExportService`` from stored rows only — nothing here is
taken from the client, so the document cannot be printed from an unsaved screen.
"""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.services.report_service import (
    BRAND,
    FONT_AR_STRONG,
    FONT_BODY,
    FONT_STRONG,
    _header_table,
    _letterhead,
    _styles,
    ar,
)
from app.services.certificate_charts import chart_pages, drawing_flowable
from app.services.test_certificate_charts import build_test_charts, chart_note

PASS_COLOR = colors.HexColor("#16794f")
FAIL_COLOR = colors.HexColor("#a2302a")
REVIEW_COLOR = colors.HexColor("#9a6a12")
MUTED = colors.HexColor("#5b6773")
LINE = colors.HexColor("#dfe5ea")


def _verdict_color(status: str):  # noqa: ANN202
    return {"PASS": PASS_COLOR, "FAIL": FAIL_COLOR}.get(status, REVIEW_COLOR)


def _kv_table(st: dict[str, ParagraphStyle], rows: list[tuple[str, str]], widths=(42 * mm, None)) -> Table:
    data = [
        [Paragraph(f"<b>{key}</b>", st["cell"]), Paragraph(value or "—", st["cell"])]
        for key, value in rows
    ]
    table = Table(data, colWidths=list(widths))
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, LINE),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f2f5f8")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2.0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.0),
            ]
        )
    )
    return table


APPROVED_COLOR = PASS_COLOR
PENDING_COLOR = REVIEW_COLOR


def _status_color(text: str):  # noqa: ANN202
    """Green for a signature that exists, amber for one that is still pending."""
    lowered = str(text).lower()
    if lowered.startswith(("approved", "executed", "pass", "recorded")):
        return APPROVED_COLOR
    if lowered.startswith(("pending", "under")):
        return PENDING_COLOR
    return _verdict_color(str(text).upper())


def _grid_table(
    st: dict[str, ParagraphStyle],
    header: list[str],
    rows: list[list[str]],
    widths: list[float] | None = None,
    *,
    verdict_col: int | None = None,
    status_col: int | None = None,
    nowrap_col: int | None = None,
) -> Table:
    data = [[Paragraph(f"<b>{h}</b>", st["cellb"]) for h in header]]
    style = [
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f5")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.9),
    ]
    for index, row in enumerate(rows, start=1):
        cells = [Paragraph(str(cell), st["cell"]) for cell in row]
        if status_col is not None and len(row) > status_col:
            tone = _status_color(str(row[status_col]))
            cells[status_col] = Paragraph(
                f'<font color="{tone.hexval().replace("0x", "#")}"><b>{row[status_col]}</b></font>',
                st["cell"],
            )
        if nowrap_col is not None and len(row) > nowrap_col:
            # A timestamp is one value, not two fields. Left to wrap, "2026-11-29 09:46:28
            # UTC+3" breaks after the seconds and prints the zone on a second line, which a
            # reader skims as a separate column — so the cell is given paper it cannot
            # exceed instead of a width it is trusted to respect.
            cells[nowrap_col] = Paragraph(
                str(row[nowrap_col]),
                ParagraphStyle("nowrap", parent=st["cell"], wordWrap=None),
            )
        if verdict_col is not None and len(row) > verdict_col:
            colour = _verdict_color(str(row[verdict_col]))
            cells[verdict_col] = Paragraph(
                f'<font color="{colour.hexval().replace("0x", "#")}"><b>{row[verdict_col]}</b></font>',
                st["cell"],
            )
        data.append(cells)
        if index % 2 == 0:
            style.append(("BACKGROUND", (0, index), (-1, index), colors.HexColor("#fafbfc")))
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(style))
    return table


def build_test_certificate_pdf(payload: dict[str, Any]) -> bytes:
    """Render one test's certificate. ``payload`` comes from stored rows only."""
    st = _styles()
    test = payload["test"]
    run = payload["run"]
    instrument = payload["instrument"]

    # An Arabic line set inside an English paragraph has no natural break point and
    # ReportLab's logical-order renderer overlaps the two scripts. The closing line
    # therefore gets its own right-aligned Arabic run instead of being appended to
    # the document id.
    ar_style = ParagraphStyle("cert_ar", parent=st["lh_ar"], fontName=FONT_AR_STRONG, fontSize=7.2, leading=11)
    st["h2"].spaceBefore = 4

    draft = str(payload.get("stage", "OFFICIAL")).upper() == "PROVISIONAL"

    def on_page(canvas, doc):  # noqa: ANN001
        canvas.saveState()
        if draft:
            # A draft must be recognisable from across the room and in a photocopy: the
            # watermark runs diagonally behind the content on every page, and the footer
            # repeats it in words. The official document never carries either.
            canvas.saveState()
            canvas.setFillColor(colors.Color(0.72, 0.36, 0.10, alpha=0.16))
            canvas.setFont(FONT_STRONG, 54)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(34)
            canvas.drawCentredString(0, 18 * mm, "DRAFT")
            canvas.setFont(FONT_STRONG, 15)
            canvas.drawCentredString(0, 2 * mm, ar("مسودة غير صالحة كشهادة"))
            canvas.restoreState()
        canvas.setFont(FONT_BODY, 7)
        canvas.setFillColor(colors.HexColor("#8a949e"))
        canvas.drawString(14 * mm, 9 * mm, payload["document_id"])
        footer = f"Page {doc.page} of {payload['page_total']}  ·  {payload['generated_at']}"
        if draft:
            footer = "DRAFT — NOT A CERTIFICATE  ·  " + footer
        canvas.drawRightString(A4[0] - 14 * mm, 9 * mm, footer)
        canvas.setStrokeColor(LINE)
        canvas.line(14 * mm, 12 * mm, A4[0] - 14 * mm, 12 * mm)
        canvas.restoreState()

    def render_story() -> list[Any]:
        status = test["status"]
        colour = _verdict_color(status)
        story: list[Any] = []

        story.extend(_letterhead(st, payload.get("branding")))
        story.append(Spacer(1, 2.5 * mm))
        story.append(
            _header_table(
                st,
                payload["subtitle"],
                title_en=("Test Calibration Certificate — DRAFT" if draft else "Test Calibration Certificate"),
                title_ar="شهادة معايرة اختبار",
            )
        )
        story.append(Spacer(1, 2.2 * mm))

        # ── verdict banner ─────────────────────────────────────────────────
        banner = Table(
            [
                [
                    Paragraph(
                        f'<font color="white" size=10><b>{test["code"]}</b></font>',
                        ParagraphStyle("tcode", parent=st["cellb"], alignment=TA_CENTER, fontSize=13),
                    ),
                    Paragraph(
                        f'<font color="white" size=9><b>{test["name_en"]}</b></font>',
                        ParagraphStyle("tname", parent=st["cellb"], textColor=colors.white, fontSize=10),
                    ),
                    Paragraph(
                        f'<font color="white" size=12><b>{status}</b></font>',
                        ParagraphStyle("tstatus", parent=st["cellb"], alignment=TA_CENTER),
                    ),
                ]
            ],
            colWidths=[20 * mm, None, 34 * mm],
        )
        banner.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), BRAND),
                    ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#1d2a36")),
                    ("BACKGROUND", (2, 0), (2, 0), colour),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.6),
                    ("LEFTPADDING", (1, 0), (1, 0), 5),
                ]
            )
        )
        story.append(banner)
        story.append(Spacer(1, 2.2 * mm))

        # ── identification ────────────────────────────────────────────────
        story.append(Paragraph("1 · Identification", st["h2"]))
        story.append(
            _kv_table(
                st,
                [
                    ("Test", f"{test['code']} — {test['name_en']}"),
                    ("Module / standard", f"{test['module']} · {test['standard_ref']}"),
                    (
                        "Instrument",
                        f"{instrument['manufacturer']} {instrument['model']} · asset {instrument['asset_code']} · "
                        f"S/N {instrument['serial_number']}",
                    ),
                    ("Calibration run", f"{run['execution_code']} · {run['run_type']} · revision {run['revision']}"),
                    ("Reference standard", payload["reference"]["label"]),
                    ("Protocol", f"{payload['protocol']['code']} v{payload['protocol']['version']}"),
                    ("Limit source applied", run["limit_source_policy"]),
                ],
            )
        )
        story.append(Spacer(1, 1.4 * mm))

        # ── readings ──────────────────────────────────────────────────────
        if payload["readings"]:
            story.append(Paragraph("2 · Recorded readings", st["h2"]))
            story.append(
                KeepTogether(
                    _grid_table(
                        st,
                        ["Field", "Value", "Unit"],
                        payload["readings"],
                        widths=[None, 60 * mm, 28 * mm],
                    )
                )
            )
            story.append(Spacer(1, 1.4 * mm))

        # ── results ───────────────────────────────────────────────────────
        story.append(Paragraph("3 · Computed results and acceptance criteria", st["h2"]))
        story.append(
            _grid_table(
                st,
                ["Metric", "Result", "Limit applied", "Source", "Verdict", "Note"],
                payload["metrics"],
                # "Source" carries machine tokens such as AUTHORITY_LIMIT that must not
                # wrap mid-token: it is set wide enough for the longest one.
                widths=[34 * mm, 22 * mm, 36 * mm, 32 * mm, 16 * mm, None],
                verdict_col=4,
            )
        )
        if test.get("notes_ar"):
            story.append(Spacer(1, 1.5 * mm))
            story.append(Paragraph(f"Note: {test['notes_ar']}", st["note"]))
        story.append(Spacer(1, 1.8 * mm))

        # ── charts ────────────────────────────────────────────────────────
        # The figures go on their own page, after the page of values: the analyst reads
        # the table, the reviewer looks at the shape, and neither has to scroll past the
        # other. A test whose evidence is a sensor acknowledgement has no chart, and then
        # no chart page is printed at all.
        charts = build_test_charts(
            test=test,
            chart=str(payload.get("chart") or "none"),
            outputs=payload.get("outputs") or {},
            metrics=payload.get("metrics_structured") or [],
            raw=payload.get("raw_inputs") or {},
        )
        if charts:
            story.append(PageBreak())
        story.extend(
            chart_pages(
                st=st,
                charts=charts,
                title="4 · Charts of the recorded measurement",
                note=chart_note(bool(charts)),
            )
        )
        if charts:
            story.append(Spacer(1, 1.8 * mm))

        # ── conformity statement: removed in 2.5.1 ────────────────────────
        # The certificate used to print a paragraph under the charts restating what sections
        # 1, 3 and the verdict already say ("performed on the instrument identified in section
        # 1 … evaluated against the limits stated in section 3 … the verdict for test T01 is
        # PASS … ISO/IEC 17025:2017 §7.8"). The laboratory asked for it to go: on a signed
        # document a sentence that repeats four other parts of the same page reads as boilerplate
        # and invites a reader to skim the parts that matter. The record is unchanged — the
        # instrument, the protocol version, the applied limits and the verdict are all printed
        # and stored where they were; only the restatement is gone.

        # ── signatures ────────────────────────────────────────────────────
        # The closing block — the status line, the two signatures, the
        # fingerprint — is kept together: a signature table that breaks between the
        # analyst and the QA approver is exactly the thing an assessor queries. When
        # the block does not fit under section 3 it starts a second page as a whole.
        # The certificate must state, in words, whether the analyst and the calibration
        # manager have signed —
        # a PASS verdict is not an approval, and a sheet that only lists "Analyst" lets a
        # reader assume the review happened. Each row carries the state ("Approved" or
        # "Pending Review"), the name, the timestamp and a place for a wet signature.
        approval = payload.get("approval") or {}
        qa_state = approval.get("qa", {})
        analyst_state = approval.get("analyst", {})

        def stamp(entry: dict[str, Any]) -> str:
            """Aden time, spelt out.

            The payload carries an ISO-8601 instant with an explicit offset
            (``2026-11-29T18:56:07+03:00``). Printed raw, that is precision the reader has to
            decode; printed as ``… UTC`` it is simply the wrong clock for this laboratory. The
            instant is kept to the second and the zone is named, so a signature can be compared
            with a bench log without arithmetic.
            """
            at = entry.get("at")
            if not at:
                return "—"
            try:
                parsed = datetime.fromisoformat(str(at))
            except ValueError:
                return str(at)
            return parsed.strftime("%Y-%m-%d %H:%M:%S UTC+3")

        def line(entry: dict[str, Any], approved: bool) -> str:
            return "✔ electronically signed" if approved else "______________"

        # Release 2.5.0 — two signatures, and the two are the offices that make the record:
        # the analyst who entered the readings and the calibration manager who approved them.
        # The intermediate "lab supervisor" line was part of the seven-role model; a sheet
        # that still prints an empty supervisor box on an approved certificate invites the
        # reader to think a step is missing.
        sig_rows = [
            [
                "Analysis (analyst)",
                analyst_state.get("status", "Executed"),
                analyst_state.get("name", "—"),
                stamp(analyst_state),
                line(analyst_state, bool(analyst_state.get("at"))) if analyst_state.get("at") else "—",
            ],
            [
                "Calibration Manager",
                qa_state.get("status", "DRAFT — awaiting approval"),
                qa_state.get("name", "—"),
                stamp(qa_state),
                line(qa_state, bool(qa_state.get("at"))),
            ],
        ]
        closing: list[Any] = [
            Spacer(1, 1.6 * mm),
            Paragraph("5 · Approval status and electronic signatures", st["h2"]),
            _grid_table(
                st,
                ["Office", "Status", "Signed by", "Date and time", "Signature"],
                sig_rows,
                # The date column is wide enough for the *whole* stamp — "2026-11-29 09:45:45 UTC+3" —
                # because a signature time broken over two lines reads as two fields, and a
                # reader who mis-reads a signature time is reading a different record. The
                # signature column gives up the width it does not need ("✔ electronically
                # signed" wraps happily; a timestamp does not).
                widths=[24 * mm, 26 * mm, None, 52 * mm, 24 * mm],
                status_col=1,
                nowrap_col=3,
            ),
            Spacer(1, 2 * mm),
            Paragraph(
                f"Certificate fingerprint (SHA-256, run level): {run['certificate_hash'] or '—'}",
                st["note"],
            ),
            Paragraph(f"Document {payload['document_id']} · generated {payload['generated_at']}", st["note"]),
            Spacer(1, 1.6 * mm),
            Paragraph(ar("صادر إلكترونياً من منصة معايرة الهيئة"), ar_style),
        ]
        story.append(KeepTogether(closing))
        return story

    def _document(buffer: io.BytesIO) -> SimpleDocTemplate:
        return SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=14 * mm,
            rightMargin=14 * mm,
            topMargin=12 * mm,
            bottomMargin=16 * mm,
            title=f"{test['code']} — Test Calibration Certificate",
            author="SBDMA Laboratory Calibration & OQ Platform",
            subject=f"{run['execution_code']} / {test['code']}",
        )

    # The footer states "Page X of Y", so the total must be known before writing. The
    # page count comes from the build itself — counting "/Type /Page" in the bytes also
    # matches the "/Type /Pages" catalogue node and reports one page too many.
    buffer = io.BytesIO()
    doc = _document(buffer)
    doc.build(render_story(), onFirstPage=on_page, onLaterPages=on_page)
    payload["page_total"] = max(doc.page, 1)

    buffer = io.BytesIO()
    doc = _document(buffer)
    doc.build(render_story(), onFirstPage=on_page, onLaterPages=on_page)
    return buffer.getvalue()
