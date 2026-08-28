"""
services/pdf_service.py — four-page clinical PDF, generated live from the
database for the requested date range.

Per Section 0.3 / 13: never templated with placeholder numbers during
development. If a PDF needs to be looked at while building the layout,
generate it from a real (even short) test session, not invented sample
statistics. This module has NOT been run against a real multi-session
account in the environment this scaffold was generated in — no live
check-in session was performed here (that requires the full hardware +
Ollama + Whisper stack running for real). Treat the page-layout code as
structurally complete but visually unverified until exercised against a
real account, per Section 19's Phase 5 deliverable.

Disclaimer text (Section 13) is reproduced from config.settings verbatim
— never hand-typed a second time anywhere in this module, so it can never
drift from the source of truth.
"""

import hashlib
from datetime import datetime
from typing import List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    PageBreak,
)
from reportlab.graphics.shapes import Drawing, String, Line, Circle
from reportlab.graphics.charts.lineplots import LinePlot
from reportlab.graphics.charts.legends import Legend

from config import settings

# NOTE: the 12 distortion types are the single source of truth in
# config.settings.CBT_DISTORTION_TYPES — imported directly below rather
# than redefined here.
DISTORTION_TYPES = list(settings.CBT_DISTORTION_TYPES)

styles = getSampleStyleSheet()
_title_style = ParagraphStyle("CRNTitle", parent=styles["Title"], fontSize=18, spaceAfter=12)
_h2 = ParagraphStyle("CRNH2", parent=styles["Heading2"], spaceBefore=10, spaceAfter=6)
_body = styles["BodyText"]
_footer_style = ParagraphStyle("CRNFooter", parent=styles["BodyText"], fontSize=8, textColor=colors.grey)


def _white_orange_gradient(value: float) -> colors.Color:
    """value in [0,1] -> white (#FFFFFF) to orange (#F5A623, the amber
    glow color already established in Section 7, reused here for visual
    consistency rather than inventing a new unspecified color)."""
    value = max(0.0, min(1.0, value))
    white = colors.HexColor("#FFFFFF")
    orange = colors.HexColor(settings.GLOW_COLOR_USER_SPEAKING)
    r = white.red + (orange.red - white.red) * value
    g = white.green + (orange.green - white.green) * value
    b = white.blue + (orange.blue - white.blue) * value
    return colors.Color(r, g, b)


def _trend_label(mean_delta2_r: Optional[float]) -> str:
    """
    # TODO(clarify): the source spec says Page 1's trend label is
    # "derived from mean delta2_R over the period" but does not give the
    # exact label strings or bucket boundaries. Using a conservative,
    # symmetric 3-bucket reading around 0.0 (the natural zero-point of a
    # second derivative) rather than inventing arbitrary thresholds —
    # flagging this choice per Section 17.
    """
    if mean_delta2_r is None:
        return "Insufficient data"
    if mean_delta2_r < 0:
        return "Declining trajectory"
    if mean_delta2_r > 0:
        return "Improving trajectory"
    return "Stable trajectory"


def _glove_enrollment_label(glove_enrolled: bool, any_session_glove_connected: bool) -> str:
    if glove_enrolled:
        return "Enrolled"
    if any_session_glove_connected:
        return "Partial"
    return "Not enrolled"


def generate_clinical_pdf(
    output_path: str,
    patient_name: str,
    report_from: datetime,
    report_to: datetime,
    sessions: List[dict],
    top_evidence_events: List[dict],
    suppression_events: List[dict],
    trajectory_points: List[dict],
    crisis_events_by_type: dict,
    glove_enrolled: bool,
) -> dict:
    """
    Builds and writes the 4-page PDF. All arguments are pre-fetched,
    already-real query results from the caller (routers/export.py) —
    this function does no DB access itself, keeping it independently
    testable against a fixture without a live DB.

    Returns {"content_hash": str} for the clinical_reports audit row.
    """
    doc = SimpleDocTemplate(output_path, pagesize=LETTER, topMargin=0.6 * inch, bottomMargin=0.6 * inch)
    story = []

    # ---------------- Page 1 — Executive summary ----------------
    story.append(Paragraph(f"CRN Clinical Summary — {patient_name}", _title_style))
    story.append(
        Paragraph(
            f"Report period: {report_from.date().isoformat()} to {report_to.date().isoformat()}",
            _body,
        )
    )
    story.append(Paragraph(f"Sessions in period: {len(sessions)}", _body))

    mean_delta2r = None
    delta2rs = [s.get("delta2_R") for s in sessions if s.get("delta2_R") is not None]
    if delta2rs:
        mean_delta2r = sum(delta2rs) / len(delta2rs)
    story.append(Paragraph(f"Trend: {_trend_label(mean_delta2r)}", _body))

    distortion_counts = {}
    for s in sessions:
        d = s.get("primary_distortion")
        if d:
            distortion_counts[d] = distortion_counts.get(d, 0) + 1
    top3 = sorted(distortion_counts.items(), key=lambda kv: kv[1], reverse=True)[:3]
    story.append(Paragraph("Top 3 distortion types: " + (", ".join(f"{k} ({v})" for k, v in top3) or "None recorded"), _body))

    story.append(Paragraph("Crisis flags by trigger type:", _h2))
    if crisis_events_by_type:
        rows = [["Trigger type", "Count"]] + [[k, str(v)] for k, v in crisis_events_by_type.items()]
        t = Table(rows, colWidths=[3 * inch, 1.5 * inch])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
        story.append(t)
    else:
        story.append(Paragraph("No crisis events in this period.", _body))

    engaged_sessions = len([s for s in sessions if s.get("ended_at")])
    engagement_rate = f"{(engaged_sessions / len(sessions) * 100):.0f}%" if sessions else "N/A"
    story.append(Paragraph(f"Engagement rate: {engagement_rate}", _body))

    baseline_count = len([s for s in sessions if s.get("is_baseline_period")])
    story.append(
        Paragraph(
            f"Baseline-period sessions: {baseline_count} of {len(sessions)} "
            "(early sessions using the population prior before an individual hidden-state history is established).",
            _body,
        )
    )

    any_glove = any(s.get("glove_connected") for s in sessions)
    story.append(Paragraph(f"Glove enrollment status: {_glove_enrollment_label(glove_enrolled, any_glove)}", _body))

    supp_indices = [s.get("avg_suppression_index") for s in sessions if s.get("avg_suppression_index") is not None]
    avg_supp = f"{(sum(supp_indices) / len(supp_indices)):.3f}" if supp_indices else "Not available"
    story.append(Paragraph(f"Average suppression index over period: {avg_supp}", _body))
    total_supp_events = sum(s.get("suppression_events_count", 0) for s in sessions)
    story.append(Paragraph(f"Total suppression events: {total_supp_events}", _body))

    story.append(PageBreak())

    # ---------------- Page 2 — Session heatmap ----------------
    story.append(Paragraph("Session Heatmap", _title_style))
    header = ["Session date"] + DISTORTION_TYPES + ["Suppression Index"]
    rows = [header]
    heat_colors = [[colors.white] * len(header) for _ in sessions]
    for i, s in enumerate(sessions):
        row = [s.get("started_at_date", "")]
        for dt in DISTORTION_TYPES:
            row.append("X" if s.get("primary_distortion") == dt else "")
        supp = s.get("avg_suppression_index")
        row.append(f"{supp:.2f}" if supp is not None else "N/A")
        rows.append(row)
        for j in range(1, len(header) - 1):
            heat_colors[i][j] = colors.HexColor("#FDECD8") if row[j] == "X" else colors.white
        supp_color = _white_orange_gradient((supp + 1.0) / 2.0) if supp is not None else colors.white
        heat_colors[i][-1] = supp_color

    if len(rows) > 1:
        t = Table(rows, repeatRows=1)
        style_cmds = [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("FONTSIZE", (0, 0), (-1, -1), 6)]
        for i in range(len(sessions)):
            for j in range(1, len(header)):
                style_cmds.append(("BACKGROUND", (j, i + 1), (j, i + 1), heat_colors[i][j]))
        t.setStyle(TableStyle(style_cmds))
        story.append(t)
    else:
        story.append(Paragraph("No sessions in this period.", _body))

    story.append(PageBreak())

    # ---------------- Page 3 — Evidence quotes & suppression events ----------------
    story.append(Paragraph("Evidence Quotes & Suppression Events", _title_style))
    story.append(Paragraph(f"Top {settings.PDF_HEATMAP_TOP_EVIDENCE_COUNT} severity-ranked confirmed distortion events:", _h2))
    if top_evidence_events:
        for ev in top_evidence_events[: settings.PDF_HEATMAP_TOP_EVIDENCE_COUNT]:
            story.append(
                Paragraph(
                    f"<b>{ev.get('session_date', '')}</b> — {ev.get('distortion_type', '')} "
                    f"(severity {ev.get('severity', 0):.2f}): \u201c{ev.get('evidence_quote', '')}\u201d",
                    _body,
                )
            )
    else:
        story.append(Paragraph("No confirmed distortion events in this period.", _body))

    story.append(Paragraph("Suppression events:", _h2))
    if suppression_events:
        rows = [["Date", "Suppression idx", "Clench", "HRV", "Fidget", "Concurrent transcript"]]
        for se in suppression_events:
            rows.append(
                [
                    se.get("session_date", ""),
                    f"{se.get('suppression_index', 0):.2f}",
                    f"{se.get('clench_score', 0):.2f}",
                    f"{se.get('hrv_tension', 0):.2f}",
                    f"{se.get('fidget_score', 0):.2f}",
                    se.get("concurrent_transcript") or "(no utterance in progress)",
                ]
            )
        t = Table(rows, repeatRows=1, colWidths=[1 * inch, 0.9 * inch, 0.6 * inch, 0.6 * inch, 0.6 * inch, 2.4 * inch])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("FONTSIZE", (0, 0), (-1, -1), 7)]))
        story.append(t)
    else:
        story.append(Paragraph("No suppression events in this period.", _body))

    story.append(Spacer(1, 0.3 * inch))
    story.append(Paragraph(settings.PDF_DISCLAIMER_SUPPRESSION, _footer_style))
    story.append(Paragraph(settings.PDF_DISCLAIMER_AI, _footer_style))

    story.append(PageBreak())

    # ---------------- Page 4 — Trajectory graph ----------------
    story.append(Paragraph("Resilience Trajectory", _title_style))
    if trajectory_points:
        drawing = Drawing(450, 250)
        lp = LinePlot()
        lp.x = 40
        lp.y = 30
        lp.height = 180
        lp.width = 380
        xs = list(range(len(trajectory_points)))
        ys = [p["resilience_score"] for p in trajectory_points]
        lp.data = [list(zip(xs, ys))]
        lp.lines[0].strokeColor = colors.HexColor(settings.GLOW_COLOR_AI_SPEAKING)
        lp.lines[0].strokeWidth = 2
        drawing.add(lp)

        # Crisis-event markers (red) and optional suppression-event dots (orange)
        for p in trajectory_points:
            if p.get("crisis_triggered"):
                idx = trajectory_points.index(p)
                px = lp.x + (idx / max(1, len(trajectory_points) - 1)) * lp.width
                py = lp.y + p["resilience_score"] * lp.height
                drawing.add(Circle(px, py, 4, fillColor=colors.red, strokeColor=colors.red))
            if p.get("suppression_event_at_tick"):
                idx = trajectory_points.index(p)
                px = lp.x + (idx / max(1, len(trajectory_points) - 1)) * lp.width
                py = lp.y + p["resilience_score"] * lp.height
                drawing.add(Circle(px, py, 3, fillColor=colors.HexColor(settings.GLOW_COLOR_USER_SPEAKING), strokeColor=None))

        story.append(drawing)
        story.append(Paragraph("Blue line: resilience_score over time. Red markers: crisis events. Orange dots: suppression events.", _footer_style))
    else:
        story.append(Paragraph("Insufficient session history to render a trajectory graph.", _body))

    story.append(Spacer(1, 0.3 * inch))
    story.append(Paragraph(settings.PDF_DISCLAIMER_SUPPRESSION, _footer_style))
    story.append(Paragraph(settings.PDF_DISCLAIMER_AI, _footer_style))

    doc.build(story)

    with open(output_path, "rb") as f:
        content_hash = hashlib.sha256(f.read()).hexdigest()

    return {"content_hash": content_hash}
