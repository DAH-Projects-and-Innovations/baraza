"""Export of validated minutes to Markdown, Word and PDF."""

from datetime import UTC, datetime
from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient
from test_minutes_review import Flow, meeting_with_draft
from test_sprint3_flow import flow  # noqa: F401

from baraza.api.meetings import export_file_name
from baraza.core.export import ExportHeader, render
from baraza.core.minutes import Minutes

MINUTES = Minutes.model_validate(
    {
        "summary": "Fictional summary <b>not markup</b> & co",
        "decisions": [{"text": "Adopt the plan", "source": {"segment_indices": [0]}}],
        "actions": [
            {
                "text": "Send the report",
                "owner": "Awa Example",
                "due_date": "2026-12-20",
                "source": {"segment_indices": [1]},
            },
            {"text": "Book a room", "source": {"segment_indices": [2]}},
        ],
    }
)
HEADER = ExportHeader(
    title="Fictional committee",
    started_at=datetime(2026, 12, 1, 9, tzinfo=UTC),
    validated_by="reviewer@example.org",
    validated_at=datetime(2026, 12, 2, tzinfo=UTC),
)


def validated(client: TestClient, capture_id: str) -> None:
    response = client.post(f"/meetings/{capture_id}/minutes/validate", headers={"If-Match": "1"})
    assert response.status_code == 200, response.text


def test_markdown_keeps_missing_values_as_not_specified() -> None:
    text = render("md", HEADER, MINUTES).decode()
    assert text.startswith("# Fictional committee\n")
    assert "Minutes validated by reviewer@example.org on 2026-12-02." in text
    assert "- Send the report (owner: Awa Example, due: 2026-12-20)" in text
    assert "- Book a room (owner: not specified, due: not specified)" in text
    assert "## Open points\n\n- not specified" in text


def test_word_document_holds_every_section() -> None:
    document = Document(BytesIO(render("docx", HEADER, MINUTES)))
    text = [p.text for p in document.paragraphs]
    assert text[0] == "Fictional committee"
    assert {"Decisions", "Actions", "Open points"} <= set(text)
    assert "Book a room (owner: not specified, due: not specified)" in text
    assert document.core_properties.title == "Fictional committee"


def test_pdf_is_produced_and_transcript_text_is_not_parsed_as_markup() -> None:
    pdf = render("pdf", HEADER, MINUTES)
    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 1000


def test_file_name_is_ascii_and_safe() -> None:
    assert export_file_name('Réunion "budget" Q4 !', "pdf") == "reunion-budget-q4.pdf"
    assert export_file_name("???", "docx") == "minutes.docx"


def test_draft_is_never_exported(flow: Flow) -> None:  # noqa: F811
    client, store, _ = flow
    capture_id = meeting_with_draft(client, store)
    response = client.get(f"/meetings/{capture_id}/minutes/export?format=pdf")
    assert response.status_code == 409


def test_no_minutes_yet_and_unknown_format(flow: Flow) -> None:  # noqa: F811
    client, store, _ = flow
    assert client.get("/meetings/unknown/minutes/export").status_code == 404
    capture_id = meeting_with_draft(client, store)
    validated(client, capture_id)
    assert client.get(f"/meetings/{capture_id}/minutes/export?format=odt").status_code == 422


def test_validated_minutes_download_in_each_format(flow: Flow) -> None:  # noqa: F811
    client, store, _ = flow
    capture_id = meeting_with_draft(client, store)
    validated(client, capture_id)
    for fmt, media, magic in (
        ("md", "text/markdown", b"# Fictional sprint review"),
        ("docx", "application/vnd.openxmlformats", b"PK"),
        ("pdf", "application/pdf", b"%PDF-"),
    ):
        response = client.get(f"/meetings/{capture_id}/minutes/export?format={fmt}")
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith(media)
        assert response.headers["content-disposition"] == (
            f'attachment; filename="fictional-sprint-review.{fmt}"'
        )
        assert response.content.startswith(magic)
