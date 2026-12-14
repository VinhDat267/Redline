"""NUL (0x00) characters must never reach the database.

PostgreSQL text columns reject NUL, so a NUL in any bound string parameter fails the
whole statement and the request returns 500. These tests cover the two ways text gets
in: parsed documents and API input.
"""

import dataclasses
from pathlib import Path

import fitz
from sqlalchemy import select, text

from app.models import Project
from app.services import document_pdf_parser


def _strings_with_nul(value, path: str = "draft") -> list[str]:
    """Return the paths of every string inside a parser draft that contains NUL."""
    if isinstance(value, str):
        return [path] if "\x00" in value else []
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        found: list[str] = []
        for field in dataclasses.fields(value):
            found.extend(_strings_with_nul(getattr(value, field.name), f"{path}.{field.name}"))
        return found
    if isinstance(value, dict):
        found = []
        for key, item in value.items():
            found.extend(_strings_with_nul(item, f"{path}[{key!r}]"))
        return found
    if isinstance(value, (list, tuple)):
        found = []
        for index, item in enumerate(value):
            found.extend(_strings_with_nul(item, f"{path}[{index}]"))
        return found
    return []


def _write_one_page_pdf(path: Path, lines: list[str] | None = None) -> None:
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    if lines is None:
        page.draw_rect(fitz.Rect(72, 72, 220, 220), color=(0, 0, 0), fill=(0, 0, 0))
    else:
        y = 72
        for line in lines:
            page.insert_text((72, y), line, fontsize=11)
            y += 18
    document.save(path)
    document.close()


def test_pdf_text_layer_nul_characters_are_removed(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "agreement.pdf"
    _write_one_page_pdf(file_path, ["placeholder text so the page has a text layer"])
    text_with_nul = (
        "1. Defini\x00tions\n"
        "Agreement\x00 means this software services agreement.\n"
        "(a) Confidential Information includes business terms.\n"
        "The receiving party must protect the information.\x00"
    )
    monkeypatch.setattr(fitz.Page, "get_text", lambda self, *args, **kwargs: text_with_nul)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.surfaces[0].blocks[0].normalized_content == "1. Definitions"
    assert _strings_with_nul(draft) == []


def test_pdf_ocr_nul_characters_are_removed(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "scan.pdf"
    _write_one_page_pdf(file_path)

    def fake_ocr(page, page_index, settings):
        return document_pdf_parser.OcrPageResult(
            text="1. Payment\x00 Terms\nInvoices are due\x00 within thirty days.",
            average_confidence=92.0,
            retained_token_count=12,
            low_confidence_token_ratio=0.05,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.surfaces[0].blocks[0].normalized_content == "1. Payment Terms"
    assert _strings_with_nul(draft) == []


def test_api_text_with_nul_is_stored_without_it(client, auth_headers, session_factory):
    response = client.post(
        "/api/v1/projects",
        json={"name": "Alpha\u0000 Project", "description": "Line\u0000 one"},
        headers=auth_headers,
    )

    assert response.status_code == 201
    created = response.json()["data"]
    assert created["name"] == "Alpha Project"
    assert created["description"] == "Line one"

    with session_factory() as session:
        stored = session.get(Project, created["id"])
        assert stored is not None
        assert stored.name == "Alpha Project"
        assert stored.description == "Line one"
        # A lookup whose parameter contains NUL must not fail either.
        found = session.scalars(select(Project).where(Project.name == "Alpha\x00 Project")).all()
        assert [project.id for project in found] == [created["id"]]


def test_bulk_insert_and_filter_parameters_drop_nul(session_factory):
    with session_factory() as session:
        session.execute(text("CREATE TEMPORARY TABLE nul_probe (value TEXT NOT NULL)"))
        # A list of parameter sets runs as executemany.
        session.execute(
            text("INSERT INTO nul_probe (value) VALUES (:value)"),
            [{"value": "first\x00 row"}, {"value": "second row"}],
        )

        values = session.scalars(text("SELECT value FROM nul_probe ORDER BY value")).all()
        assert values == ["first row", "second row"]

        matched = session.scalars(
            text("SELECT value FROM nul_probe WHERE value = :value"),
            {"value": "first\x00 row"},
        ).all()
        assert matched == ["first row"]
        session.rollback()
