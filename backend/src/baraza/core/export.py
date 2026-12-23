"""Export validated minutes to Markdown, Word and PDF.

Every format shows the same content as the review page: summary, topics, decisions, actions with
their owner and deadline, open points. Missing owners and deadlines read "not specified": an
export never fills a gap. Only validated minutes are exported (see ``baraza.api.meetings``).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from typing import Literal
from xml.sax.saxutils import escape

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import ListFlowable, Paragraph, SimpleDocTemplate, Spacer

from baraza.core.minutes import Minutes

ExportFormat = Literal["md", "docx", "pdf"]

NOT_SPECIFIED = "not specified"

MEDIA_TYPES: dict[ExportFormat, str] = {
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


@dataclass(frozen=True)
class ExportHeader:
    title: str
    started_at: datetime
    validated_by: str | None
    validated_at: datetime | None


@dataclass(frozen=True)
class Section:
    heading: str
    items: list[str]


def _validation_line(header: ExportHeader) -> str:
    line = f"Meeting of {header.started_at:%Y-%m-%d}."
    if header.validated_at is not None:
        who = f" by {header.validated_by}" if header.validated_by else ""
        line += f" Minutes validated{who} on {header.validated_at:%Y-%m-%d}."
    return line


def sections(minutes: Minutes) -> Iterator[Section]:
    """The minutes as headings and bullet lines, shared by every format."""
    if minutes.topics:
        yield Section("Topics", [f"{t.title}: {t.summary}" for t in minutes.topics])
    yield Section("Decisions", [d.text for d in minutes.decisions] or [NOT_SPECIFIED])
    yield Section(
        "Actions",
        [
            f"{a.text} (owner: {a.owner or NOT_SPECIFIED}, due: {a.due_date or NOT_SPECIFIED})"
            for a in minutes.actions
        ]
        or [NOT_SPECIFIED],
    )
    yield Section("Open points", [p.text for p in minutes.open_points] or [NOT_SPECIFIED])


def to_markdown(header: ExportHeader, minutes: Minutes) -> bytes:
    lines = [f"# {header.title}", "", _validation_line(header), "", minutes.summary, ""]
    for section in sections(minutes):
        lines += [f"## {section.heading}", "", *(f"- {item}" for item in section.items), ""]
    return "\n".join(lines).encode("utf-8")


def to_docx(header: ExportHeader, minutes: Minutes) -> bytes:
    document = Document()
    document.core_properties.title = header.title
    document.add_heading(header.title, level=1)
    document.add_paragraph(_validation_line(header))
    document.add_paragraph(minutes.summary)
    for section in sections(minutes):
        document.add_heading(section.heading, level=2)
        for item in section.items:
            document.add_paragraph(item, style="List Bullet")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def to_pdf(header: ExportHeader, minutes: Minutes) -> bytes:
    styles = getSampleStyleSheet()

    # Transcript text is data, never markup: escape it before ReportLab parses it.
    def para(text: str, style: str = "BodyText") -> Paragraph:
        return Paragraph(escape(text), styles[style])

    story = [
        para(header.title, "Title"),
        para(_validation_line(header), "Italic"),
        Spacer(1, 0.3 * cm),
        para(minutes.summary),
    ]
    for section in sections(minutes):
        story += [
            para(section.heading, "Heading2"),
            ListFlowable(
                [para(item) for item in section.items],
                bulletType="bullet",
                start="•",
                leftIndent=12,
            ),
        ]
    buffer = BytesIO()
    SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title=header.title,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    ).build(story)
    return buffer.getvalue()


RENDERERS = {"md": to_markdown, "docx": to_docx, "pdf": to_pdf}


def render(fmt: ExportFormat, header: ExportHeader, minutes: Minutes) -> bytes:
    return RENDERERS[fmt](header, minutes)
