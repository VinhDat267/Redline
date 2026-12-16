from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest

from app.core.config import settings
from app.services import document_pdf_parser


def _write_text_pdf(path: Path, pages: list[str]) -> None:
    document = fitz.open()
    for page_text in pages:
        page = document.new_page(width=612, height=792)
        y = 72
        for line in page_text.splitlines():
            page.insert_text((72, y), line, fontsize=11)
            y += 18
    document.save(path)
    document.close()


def _write_pdf_with_blank_then_text(path: Path) -> None:
    document = fitz.open()
    document.new_page(width=612, height=792)
    page = document.new_page(width=612, height=792)
    y = 72
    for line in [
        "1. Definitions",
        "Agreement means this services agreement.",
        "(a) Confidential Information includes business terms.",
        "The receiving party must protect it.",
    ]:
        page.insert_text((72, y), line, fontsize=11)
        y += 18
    document.save(path)
    document.close()


def _write_blank_pdf(path: Path) -> None:
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.draw_rect(fitz.Rect(72, 72, 220, 220), color=(0, 0, 0), fill=(0, 0, 0))
    document.save(path)
    document.close()


def _diagnostic_codes(draft) -> set[str]:
    return {diagnostic.code for diagnostic in draft.quality_report.diagnostics}


def test_text_layer_pdf_becomes_page_surface_with_legal_blocks(tmp_path: Path):
    file_path = tmp_path / "agreement.pdf"
    _write_text_pdf(
        file_path,
        [
            "\n".join(
                [
                    "1. Definitions",
                    "Agreement means this software services agreement.",
                    "(a) Confidential Information includes business terms.",
                    "The receiving party must protect the information.",
                ]
            )
        ],
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "pass"
    assert draft.pdf_summary is not None
    assert draft.pdf_summary.page_count == 1
    assert draft.pdf_summary.extraction_modes_by_page == {1: "text_layer"}
    assert [surface.surface_type for surface in draft.surfaces] == ["page"]
    assert draft.surfaces[0].surface_key == "pdf-page-1"
    assert [block.block_type for block in draft.surfaces[0].blocks] == [
        "heading",
        "paragraph",
        "list_item",
        "paragraph",
    ]
    assert draft.surfaces[0].blocks[0].heading_level == 1
    assert draft.surfaces[0].blocks[1].section_title == "1. Definitions"


def test_blank_pdf_pages_are_ignored_without_failing_truth_policy(tmp_path: Path):
    file_path = tmp_path / "agreement-with-blank-page.pdf"
    _write_pdf_with_blank_then_text(file_path)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "pass"
    assert draft.pdf_summary.extraction_modes_by_page == {
        1: "ignored_blank",
        2: "text_layer",
    }
    assert [surface.surface_key for surface in draft.surfaces] == ["pdf-page-2"]


def test_ocr_fallback_can_be_parser_truth_with_warnings(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "scan.pdf"
    _write_blank_pdf(file_path)

    def fake_ocr(page, page_index, settings):
        return document_pdf_parser.OcrPageResult(
            text="1. Payment Terms\nInvoices are due within thirty days.",
            average_confidence=92.0,
            retained_token_count=12,
            low_confidence_token_ratio=0.05,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "warn"
    assert draft.pdf_summary is not None
    assert draft.pdf_summary.extraction_modes_by_page == {1: "ocr"}
    assert draft.pdf_summary.average_ocr_confidence == 92.0
    assert draft.warnings == ["PDF OCR fallback used on page 1"]
    assert _diagnostic_codes(draft) == {"pdf_ocr_used"}
    assert draft.surfaces[0].blocks[0].normalized_content == "1. Payment Terms"


def test_low_confidence_ocr_fails_truth_policy(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "low-confidence-scan.pdf"
    _write_blank_pdf(file_path)

    def fake_ocr(page, page_index, settings):
        return document_pdf_parser.OcrPageResult(
            text="1. Indemnity\nThe supplier shall indemnify the customer.",
            average_confidence=54.0,
            retained_token_count=7,
            low_confidence_token_ratio=0.55,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "fail"
    assert draft.surfaces == []
    assert "pdf_ocr_quality_failed" in _diagnostic_codes(draft)


def test_material_table_like_pdf_text_fails_truth_policy(tmp_path: Path):
    file_path = tmp_path / "commercial-table.pdf"
    _write_text_pdf(
        file_path,
        [
            "\n".join(
                [
                    "Statement of Work",
                    "Milestone        Price        Due Date",
                    "Phase 1          $1000        2026-05-01",
                    "Phase 2          $1500        2026-06-01",
                ]
            )
        ],
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "warn"
    assert len(draft.surfaces) == 1
    assert "pdf_material_table_unstructured" in _diagnostic_codes(draft)


def _write_encrypted_pdf(path: Path) -> None:
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "This is secret text.", fontsize=11)
    document.save(
        path,
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="user",
    )
    document.close()


def test_encrypted_pdf_fails_fast(tmp_path: Path):
    file_path = tmp_path / "encrypted.pdf"
    _write_encrypted_pdf(file_path)

    with pytest.raises(ValueError, match="PDF is password-protected"):
        document_pdf_parser.build_pdf_document_draft(file_path)


def test_short_ocr_signature_page_passes_with_high_confidence(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "signature-page.pdf"
    _write_blank_pdf(file_path)

    # Giả lập trang chữ ký quét có 6 token (dưới ngưỡng 12) nhưng độ tự tin 92.0 (>= 85.0)
    def fake_ocr(page, page_index, settings):
        return document_pdf_parser.OcrPageResult(
            text="Signed: John Doe Date: 2026-05-21",
            average_confidence=92.0,
            retained_token_count=6,
            low_confidence_token_ratio=0.0,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    # Không bị báo lỗi fail, mà chuyển thành warn (vì dùng OCR và có cảnh báo)
    assert draft.quality_report.policy_result == "warn"
    assert len(draft.surfaces) == 1
    assert draft.pdf_summary.ocr_page_count == 1
    assert "pdf_ocr_used" in _diagnostic_codes(draft)
    assert "pdf_ocr_quality_failed" not in _diagnostic_codes(draft)


def test_ligature_normalization_in_parsing():
    # Kiểm tra trực tiếp hàm _clean_pdf_text để bỏ qua giới hạn font chữ của PyMuPDF
    raw_text = "The ﬁnancial ﬂow of this agreement is stable."
    cleaned = document_pdf_parser._clean_pdf_text(raw_text)
    assert "financial flow" in cleaned

    # Kiểm tra trực tiếp hàm normalize_content của document_parser
    from app.services.document_parser import normalize_content
    assert normalize_content("The ﬁnancial ﬂow") == "The financial flow"


def test_hyphenation_normalization_in_parsing(tmp_path: Path):
    file_path = tmp_path / "hyphenation.pdf"
    # Từ "represen-tative" bị ngắt dòng bằng gạch nối
    _write_text_pdf(
        file_path,
        [
            "We need a represen-\ntative to sign this."
        ]
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "pass"
    assert len(draft.surfaces) == 1
    block = draft.surfaces[0].blocks[0]
    # Dấu gạch nối và xuống dòng phải được ghép lại thành "representative"
    assert "representative" in block.normalized_content


@pytest.mark.parametrize("width, height", [(float("inf"), 792), (612, float("nan"))])
def test_pdf_parser_rejects_non_finite_mediabox_dimensions(width, height):
    page = SimpleNamespace(rect=SimpleNamespace(width=width, height=height))

    with pytest.raises(ValueError, match="invalid page dimensions"):
        document_pdf_parser._ensure_pixmap_within_bounds(page, 0, 1.0, settings)


def test_pdf_parser_caps_max_pages_and_huge_mediabox(monkeypatch, tmp_path: Path):
    # 1. Max pages cap
    multi_page_path = tmp_path / "too-many-pages.pdf"
    _write_text_pdf(
        multi_page_path,
        [
            "1. Definitions\nAgreement means this services agreement on page one.",
            "2. Services\nSupplier delivers the agreed software services on page two.",
            "3. Payment\nCustomer pays undisputed invoices within thirty days.",
        ],
    )
    monkeypatch.setattr(settings, "pdf_max_pages", 2)
    with pytest.raises(ValueError, match="maximum"):
        document_pdf_parser.build_pdf_document_draft(multi_page_path, parser_settings=settings)
    monkeypatch.undo()

    # 2. Huge MediaBox pixmap pixel cap (must reject without allocating huge pixmap)
    huge_path = tmp_path / "huge-mediabox.pdf"
    huge_doc = fitz.open()
    huge_page = huge_doc.new_page(width=14400, height=14400)
    huge_page.draw_rect(fitz.Rect(72, 72, 220, 220), color=(0, 0, 0), fill=(0, 0, 0))
    huge_doc.save(huge_path)
    huge_doc.close()

    pixmap_called = False
    orig_get_pixmap = fitz.Page.get_pixmap

    def guarded_get_pixmap(self, *args, **kwargs):
        nonlocal pixmap_called
        pixmap_called = True
        return orig_get_pixmap(self, *args, **kwargs)

    monkeypatch.setattr(fitz.Page, "get_pixmap", guarded_get_pixmap)
    with pytest.raises(ValueError, match="pixmap|MediaBox|pixel|dimension"):
        document_pdf_parser.build_pdf_document_draft(huge_path, parser_settings=settings)
    assert pixmap_called is False
    monkeypatch.undo()

    # 3. Max OCR pages cap + OCR timeout forwarded to pytesseract
    ocr_pages_path = tmp_path / "two-scan-pages.pdf"
    scan_doc = fitz.open()
    for _ in range(2):
        p = scan_doc.new_page(width=612, height=792)
        p.draw_rect(fitz.Rect(72, 72, 300, 300), color=(0, 0, 0), fill=(0, 0, 0))
    scan_doc.save(ocr_pages_path)
    scan_doc.close()

    seen_timeouts: list[object] = []

    def fake_image_to_data(image, **kwargs):
        seen_timeouts.append(kwargs.get("timeout"))
        return {
            "text": ["Agreement", "means", "this", "contract", "and", "terms", "apply", "here", "for", "all", "parties", "signed"],
            "conf": ["95"] * 12,
        }

    monkeypatch.setattr(document_pdf_parser.pytesseract, "image_to_data", fake_image_to_data)
    monkeypatch.setattr(settings, "pdf_max_ocr_pages", 1)
    with pytest.raises(ValueError, match="OCR"):
        document_pdf_parser.build_pdf_document_draft(ocr_pages_path, parser_settings=settings)
    assert seen_timeouts == [settings.pdf_ocr_page_timeout_seconds]
    monkeypatch.undo()

    # 4. Encrypted PDF closes handle inside try...finally
    encrypted_path = tmp_path / "encrypted-close.pdf"
    _write_encrypted_pdf(encrypted_path)
    closed_flags: list[bool] = []
    orig_open = fitz.open

    def spy_open(*args, **kwargs):
        doc = orig_open(*args, **kwargs)
        orig_close = doc.close

        def wrapped_close():
            closed_flags.append(True)
            return orig_close()

        monkeypatch.setattr(doc, "close", wrapped_close)
        return doc

    monkeypatch.setattr(document_pdf_parser.fitz, "open", spy_open)
    with pytest.raises(ValueError, match="password-protected"):
        document_pdf_parser.build_pdf_document_draft(encrypted_path, parser_settings=settings)
    assert closed_flags == [True]


def test_ocr_grouping_preserves_paragraphs_lines_hyphenation_and_block_structure(
    monkeypatch,
    tmp_path: Path,
):
    file_path = tmp_path / "ocr-grouped-structure.pdf"
    _write_blank_pdf(file_path)

    # Simulate realistic pytesseract.image_to_data output including layout rows (conf=-1)
    ocr_rows = [
        # Layout row (ignored because empty / conf=-1)
        (1, 1, 0, "", -1),
        # Block 1, Par 1, Line 1: Heading
        (1, 1, 1, "1.", 96),
        (1, 1, 1, "Payment", 95),
        (1, 1, 1, "Terms", 94),
        # Block 2, Par 1, Line 1 & 2: Paragraph with hyphenated line break
        (2, 1, 1, "We", 93),
        (2, 1, 1, "need", 95),
        (2, 1, 1, "a", 97),
        (2, 1, 1, "represen-", 91),
        (2, 1, 2, "tative", 92),
        (2, 1, 2, "to", 96),
        (2, 1, 2, "approve", 95),
        (2, 1, 2, "invoices.", 94),
        # Block 2, Par 2, Line 1: List item
        (2, 2, 1, "(a)", 95),
        (2, 2, 1, "Invoices", 94),
        (2, 2, 1, "are", 96),
        (2, 2, 1, "due", 95),
        (2, 2, 1, "within", 95),
        (2, 2, 1, "thirty", 93),
        (2, 2, 1, "days.", 95),
        # Block 3, Par 1, Line 1: Separate paragraph
        (3, 1, 1, "Late", 94),
        (3, 1, 1, "payments", 92),
        (3, 1, 1, "accrue", 93),
        (3, 1, 1, "interest.", 95),
    ]
    ocr_dict = {
        "block_num": [row[0] for row in ocr_rows],
        "par_num": [row[1] for row in ocr_rows],
        "line_num": [row[2] for row in ocr_rows],
        "text": [row[3] for row in ocr_rows],
        "conf": [str(row[4]) for row in ocr_rows],
    }

    monkeypatch.setattr(
        document_pdf_parser.pytesseract,
        "image_to_data",
        lambda image, **kwargs: ocr_dict,
    )

    doc = fitz.open(file_path)
    try:
        ocr_result = document_pdf_parser.run_ocr_for_page(doc[0], 0, settings)
    finally:
        doc.close()

    assert ocr_result.text == (
        "1. Payment Terms\n\n"
        "We need a represen-\ntative to approve invoices.\n\n"
        "(a) Invoices are due within thirty days.\n\n"
        "Late payments accrue interest."
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)
    assert draft.quality_report.policy_result == "warn"
    assert len(draft.surfaces) == 1
    blocks = draft.surfaces[0].blocks
    assert [block.block_type for block in blocks] == [
        "heading",
        "paragraph",
        "list_item",
        "paragraph",
    ]
    assert [block.normalized_content for block in blocks] == [
        "1. Payment Terms",
        "We need a representative to approve invoices.",
        "(a) Invoices are due within thirty days.",
        "Late payments accrue interest.",
    ]
    assert all(block.section_title == "1. Payment Terms" for block in blocks)


def test_run_ocr_for_page_falls_back_when_grouping_keys_incomplete(
    monkeypatch,
    tmp_path: Path,
):
    file_path = tmp_path / "ocr-incomplete-grouping.pdf"
    _write_blank_pdf(file_path)

    monkeypatch.setattr(
        document_pdf_parser.pytesseract,
        "image_to_data",
        lambda image, **kwargs: {
            "block_num": [1, 1],
            "par_num": [1, 1],
            "line_num": [1],  # shorter than text
            "text": ["First", "Second", "Third"],
            "conf": ["95", "96", "94"],
        },
    )

    doc = fitz.open(file_path)
    try:
        ocr_result = document_pdf_parser.run_ocr_for_page(doc[0], 0, settings)
    finally:
        doc.close()

    assert ocr_result.text == "First Second Third"


def test_pdf_parser_truncates_section_title_to_255_chars(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "long-heading.pdf"
    long_heading = "1. " + " ".join(f"SectionTerm{i}" for i in range(30))
    assert len(long_heading) > 300
    document = fitz.open()
    page = document.new_page(width=3000, height=792)
    page.insert_text((72, 72), long_heading, fontsize=11)
    page.insert_text((72, 90), "Agreement obligations apply to all parties.", fontsize=11)
    document.save(file_path)
    document.close()

    monkeypatch.setattr(
        document_pdf_parser,
        "_extract_heading_level",
        lambda normalized: 1 if normalized.startswith("1. ") else None,
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert len(draft.surfaces) == 1
    blocks = draft.surfaces[0].blocks
    assert blocks[0].block_type == "heading"
    assert len(blocks[0].normalized_content) > 255
    assert blocks[0].section_title == blocks[0].normalized_content[:255]
    assert blocks[1].section_title == blocks[0].normalized_content[:255]


def test_run_ocr_for_page_passes_tessdata_dir_via_config_without_mutating_os_environ(
    monkeypatch,
    tmp_path: Path,
):
    import os
    from app.core.config import Settings

    file_path = tmp_path / "tessdata-config.pdf"
    _write_blank_pdf(file_path)

    captured_kwargs: dict[str, object] = {}

    def fake_image_to_data(image, **kwargs):
        captured_kwargs.update(kwargs)
        return {"text": ["Agreement"], "conf": ["95"]}

    monkeypatch.setattr(document_pdf_parser.pytesseract, "image_to_data", fake_image_to_data)
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)

    custom_settings = Settings(_env_file=None, tessdata_prefix="/opt/custom tessdata/share")
    doc = fitz.open(file_path)
    try:
        document_pdf_parser.run_ocr_for_page(doc[0], 0, custom_settings)
    finally:
        doc.close()

    assert "TESSDATA_PREFIX" not in os.environ
    config_arg = str(captured_kwargs.get("config") or "")
    assert "--tessdata-dir" in config_arg
    assert "/opt/custom tessdata/share" in config_arg


def test_build_tesseract_config_survives_pytesseract_shlex_split_for_paths_with_spaces(tmp_path: Path):
    import shlex
    import sys
    from app.core.config import Settings

    tessdata_dir = tmp_path / "custom tessdata dir"
    tessdata_dir.mkdir()
    custom_settings = Settings(_env_file=None, tessdata_prefix=str(tessdata_dir))

    config_arg = document_pdf_parser._build_tesseract_config(custom_settings)
    tokens = shlex.split(config_arg, posix=(sys.platform != "win32"))

    assert len(tokens) == 2
    assert tokens[0] == "--tessdata-dir"
    assert not tokens[1].startswith('"') and not tokens[1].endswith('"')
    assert Path(tokens[1]).resolve() == tessdata_dir.resolve()


def test_encrypted_pdf_closes_document_even_if_page_count_raises(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "encrypted-guard.pdf"
    _write_encrypted_pdf(file_path)

    closed = False

    class FakeEncryptedDoc:
        is_encrypted = True

        @property
        def page_count(self):
            raise RuntimeError("page_count unavailable on encrypted document")

        def close(self):
            nonlocal closed
            closed = True

    monkeypatch.setattr(document_pdf_parser.fitz, "open", lambda _path: FakeEncryptedDoc())

    with pytest.raises(ValueError, match="password-protected"):
        document_pdf_parser.build_pdf_document_draft(file_path)

    assert closed is True


def test_pdf_parser_recognizes_vietnamese_legal_headings_and_normalizes_nfc(monkeypatch, tmp_path: Path):
    import unicodedata

    file_path = tmp_path / "vietnamese-legal-headings.pdf"
    _write_blank_pdf(file_path)

    long_dieu_line = (
        "Điều 9. "
        + "Bên bán chịu trách nhiệm bồi thường toàn bộ thiệt hại thực tế phát sinh cho bên mua "
        + "trong trường hợp vi phạm nghĩa vụ giao hàng."
    )
    assert len(long_dieu_line) > 120

    raw_nfc_lines = [
        "Điều 1. Định nghĩa",
        "Điều 2: Phạm vi",
        "ĐIỀU 5 PHẠT VI PHẠM",
        "Khoản 3.1 Thanh toán",
        "Phụ lục A Bảng giá",
        "Chương II Quy định chung",
        "Mục 2. Nghĩa vụ của các bên",
        "Điều kiện thanh toán",
        long_dieu_line,
    ]
    nfd_text = "\n\n".join(unicodedata.normalize("NFD", line) for line in raw_nfc_lines)

    def fake_ocr(page, page_index, parser_settings):
        return document_pdf_parser.OcrPageResult(
            text=nfd_text,
            average_confidence=95.0,
            retained_token_count=40,
            low_confidence_token_ratio=0.0,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "warn"
    blocks = draft.surfaces[0].blocks
    assert all(unicodedata.is_normalized("NFC", block.normalized_content) for block in blocks)
    assert [(block.normalized_content, block.block_type, block.heading_level) for block in blocks] == [
        ("Điều 1. Định nghĩa", "heading", 1),
        ("Điều 2: Phạm vi", "heading", 1),
        ("ĐIỀU 5 PHẠT VI PHẠM", "heading", 1),
        ("Khoản 3.1 Thanh toán", "heading", 1),
        ("Phụ lục A Bảng giá", "heading", 1),
        ("Chương II Quy định chung", "heading", 1),
        ("Mục 2. Nghĩa vụ của các bên", "heading", 1),
        ("Điều kiện thanh toán", "paragraph", None),
        (long_dieu_line, "paragraph", None),
    ]


def test_realistic_contract_text_layer_with_natural_word_repetition_passes_without_ocr(
    monkeypatch,
    tmp_path: Path,
):
    file_path = tmp_path / "realistic-contract.pdf"
    # Real legal prose easily has >45% token repetition due to function words and legal terms.
    contract_page = "\n".join(
        [
            "1. Obligations of the Parties",
            "The Supplier shall provide the Services to the Customer in accordance with the terms of this Agreement.",
            "The Customer shall pay the Supplier the fees for the Services in accordance with the payment schedule of this Agreement.",
            "Each Party shall comply with the applicable laws and the obligations of the Party under this Agreement.",
            "The Supplier and the Customer agree that the terms of this Agreement govern the delivery of the Services.",
            "No Party shall assign the rights or the obligations of the Party under this Agreement without the written consent of the other Party.",
        ]
    )
    _write_text_pdf(file_path, [contract_page])

    ocr_called = False

    def fail_if_ocr_called(*args, **kwargs):
        nonlocal ocr_called
        ocr_called = True
        raise AssertionError("OCR should not be invoked for a clean born-digital contract page")

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fail_if_ocr_called)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert ocr_called is False
    assert draft.quality_report.policy_result == "pass"
    assert draft.pdf_summary.extraction_modes_by_page == {1: "text_layer"}
    assert len(draft.surfaces) == 1


def test_short_born_digital_cover_and_signature_pages_pass_without_ocr(
    monkeypatch,
    tmp_path: Path,
):
    file_path = tmp_path / "cover-and-signature.pdf"
    _write_text_pdf(
        file_path,
        [
            "MASTER SERVICES AGREEMENT",
            "1. Scope\nThe Supplier provides cloud hosting services to the Customer under this agreement.",
            "Signed: Jane Doe",
        ],
    )

    monkeypatch.setattr(
        document_pdf_parser,
        "run_ocr_for_page",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("OCR must not run on digital short pages")),
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "pass"
    assert draft.pdf_summary.extraction_modes_by_page == {
        1: "text_layer",
        2: "text_layer",
        3: "text_layer",
    }


def test_garbled_repeated_token_text_layer_routes_to_ocr(monkeypatch, tmp_path: Path):
    file_path = tmp_path / "garbled-font.pdf"
    _write_text_pdf(file_path, [" ".join(["cid"] * 30)])

    ocr_called = False

    def fake_ocr(page, page_index, parser_settings):
        nonlocal ocr_called
        ocr_called = True
        return document_pdf_parser.OcrPageResult(
            text="1. Recovered Heading\nClean OCR text recovered after broken font mapping.",
            average_confidence=88.0,
            retained_token_count=12,
            low_confidence_token_ratio=0.08,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert ocr_called is True
    assert draft.quality_report.policy_result == "warn"
    assert draft.pdf_summary.extraction_modes_by_page == {1: "ocr"}


def test_moderate_confidence_real_world_ocr_scan_passes_with_warning(
    monkeypatch,
    tmp_path: Path,
):
    file_path = tmp_path / "real-world-scan.pdf"
    _write_blank_pdf(file_path)

    def fake_ocr(page, page_index, parser_settings):
        return document_pdf_parser.OcrPageResult(
            text="1. Payment Terms\nCustomer shall pay undisputed invoices within thirty calendar days from receipt.",
            average_confidence=72.0,
            retained_token_count=15,
            low_confidence_token_ratio=0.32,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "warn"
    assert len(draft.surfaces) == 1
    assert "pdf_ocr_used" in _diagnostic_codes(draft)


def test_multipage_pdf_with_unreadable_page_fails_and_names_failing_page(
    monkeypatch,
    tmp_path: Path,
):
    file_path = tmp_path / "contract-with-illegible-stamp-page.pdf"
    document = fitz.open()
    for page_text in [
        "1. Definitions\nAgreement means this commercial services agreement between the parties.",
        "2. Fees\nCustomer pays monthly subscription charges according to the fee schedule.",
    ]:
        page = document.new_page(width=612, height=792)
        y = 72
        for line in page_text.splitlines():
            page.insert_text((72, y), line, fontsize=11)
            y += 18
    stamp_page = document.new_page(width=612, height=792)
    stamp_page.draw_rect(fitz.Rect(72, 72, 260, 260), color=(0, 0, 0), fill=(0, 0, 0))
    document.save(file_path)
    document.close()

    def fake_ocr(page, page_index, parser_settings):
        return document_pdf_parser.OcrPageResult(
            text="illegible smudge",
            average_confidence=32.0,
            retained_token_count=2,
            low_confidence_token_ratio=1.0,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "fail"
    assert draft.surfaces == []
    assert draft.pdf_summary.failed_page_count == 1
    assert draft.pdf_summary.extraction_modes_by_page == {
        1: "text_layer",
        2: "text_layer",
        3: "failed",
    }
    assert draft.quality_report.failure_message is not None
    assert "page 3" in draft.quality_report.failure_message.lower()


def test_cross_page_clause_continuation_stitches_paragraphs_and_hyphenation(tmp_path: Path):
    file_path = tmp_path / "cross-page-clause.pdf"
    _write_text_pdf(
        file_path,
        [
            "\n".join(
                [
                    "1. Payment Terms",
                    "The Customer shall pay all undisputed invoic-",
                ]
            ),
            "\n".join(
                [
                    "es within thirty calendar days of receipt.",
                    "",
                    "2. Confidentiality",
                    "Each party shall protect confidential information.",
                ]
            ),
        ],
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "pass"
    assert [surface.surface_key for surface in draft.surfaces] == ["pdf-page-1", "pdf-page-2"]
    page1_texts = [block.normalized_content for block in draft.surfaces[0].blocks]
    page2_texts = [block.normalized_content for block in draft.surfaces[1].blocks]
    assert page1_texts == [
        "1. Payment Terms",
        "The Customer shall pay all undisputed invoices within thirty calendar days of receipt.",
    ]
    assert page2_texts == [
        "2. Confidentiality",
        "Each party shall protect confidential information.",
    ]


def test_cross_page_completed_sentence_and_page_number_are_not_stitched(tmp_path: Path):
    file_path = tmp_path / "distinct-page-paragraphs.pdf"
    _write_text_pdf(
        file_path,
        [
            "\n".join(
                [
                    "1. Term",
                    "This Agreement commences on the Effective Date and remains in force for one year.",
                ]
            ),
            "\n".join(
                [
                    "Page 2",
                    "",
                    "Either party may renew this Agreement by written notice.",
                ]
            ),
        ],
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "pass"
    page1_texts = [block.normalized_content for block in draft.surfaces[0].blocks]
    page2_texts = [block.normalized_content for block in draft.surfaces[1].blocks]
    assert page1_texts == [
        "1. Term",
        "This Agreement commences on the Effective Date and remains in force for one year.",
    ]
    assert "Either party may renew this Agreement by written notice." in page2_texts


def test_cross_page_stitching_ignores_header_and_footer_page_numbers(tmp_path: Path):
    file_path = tmp_path / "cross-page-with-page-numbers.pdf"
    _write_text_pdf(
        file_path,
        [
            "\n".join(
                [
                    "1. Payment Terms",
                    "The Customer shall pay all undisputed invoices within",
                    "Page 1 of 2",
                ]
            ),
            "\n".join(
                [
                    "Trang 2 / 2",
                    "30 days of invoice receipt.",
                    "",
                    "2. Liability",
                    "Section 4 of this Agreement governs indirect damages.",
                ]
            ),
        ],
    )

    draft = document_pdf_parser.build_pdf_document_draft(file_path)

    assert draft.quality_report.policy_result == "pass"
    page1_blocks = draft.surfaces[0].blocks
    page2_blocks = draft.surfaces[1].blocks
    assert [b.normalized_content for b in page1_blocks] == [
        "1. Payment Terms",
        "The Customer shall pay all undisputed invoices within 30 days of invoice receipt.",
    ]
    assert [b.normalized_content for b in page2_blocks] == [
        "2. Liability",
        "Section 4 of this Agreement governs indirect damages.",
    ]
    assert page2_blocks[1].block_type == "paragraph"
    assert page2_blocks[1].section_title == "2. Liability"


def test_cross_page_list_item_vietnamese_marker_and_unnumbered_titles():
    pages = [
        document_pdf_parser._PageText(
            page_number=1,
            text="\n".join(
                [
                    "1. Obligations",
                    "(a) Vendor shall maintain audit records for",
                    "Effective Date: January 15, 2026",
                ]
            ),
            extraction_mode="text_layer",
        ),
        document_pdf_parser._PageText(
            page_number=2,
            text="\n".join(
                [
                    "2. Additional Terms",
                    "(b) Bên B phải bảo mật dữ liệu khách hàng trong",
                    "Page 2 of 3",
                ]
            ),
            extraction_mode="text_layer",
        ),
        document_pdf_parser._PageText(
            page_number=3,
            text="\n".join(
                [
                    "Trang 3 / 3",
                    "30 ngày kể từ ngày chấm dứt hợp đồng.",
                    "đ) Bên B không được tiết lộ cho bên thứ ba.",
                    "Điều 5 của Hợp đồng này có hiệu lực từ ngày ký.",
                    "CONFIDENTIALITY",
                ]
            ),
            extraction_mode="text_layer",
        ),
        document_pdf_parser._PageText(
            page_number=4,
            text="\n".join(
                [
                    "Each party shall treat pricing terms as strictly confidential.",
                    "",
                    "500.000 VND per transaction applies to late settlement.",
                ]
            ),
            extraction_mode="text_layer",
        ),
    ]

    surfaces, _ = document_pdf_parser._build_page_surfaces(pages)
    all_blocks = [block for surface in surfaces for block in surface.blocks]
    by_text = {block.normalized_content: block for block in all_blocks}

    # Effective Date metadata line on page 1 must NOT stitch with page 2.
    assert "Effective Date: January 15, 2026" in by_text
    # List item (b) on page 2 stitches across footer/header page numbers with numeric continuation on page 3.
    stitched_item = "(b) Bên B phải bảo mật dữ liệu khách hàng trong 30 ngày kể từ ngày chấm dứt hợp đồng."
    assert stitched_item in by_text
    assert by_text[stitched_item].block_type == "list_item"
    # Vietnamese đ) list marker is classified as list_item.
    assert "đ) Bên B không được tiết lộ cho bên thứ ba." in by_text
    assert by_text["đ) Bên B không được tiết lộ cho bên thứ ba."].block_type == "list_item"
    # Cross-reference sentence ending with period is paragraph, not heading.
    assert by_text["Điều 5 của Hợp đồng này có hiệu lực từ ngày ký."].block_type == "paragraph"
    # Standalone ALL-CAPS title is kept separate and not stitched onto next paragraph.
    assert "CONFIDENTIALITY" in by_text
    assert "Each party shall treat pricing terms as strictly confidential." in by_text
    # Thousand-grouped currency line is paragraph, not heading.
    assert by_text["500.000 VND per transaction applies to late settlement."].block_type == "paragraph"


def test_bare_numbers_in_body_are_kept_while_edge_and_explicit_page_numbers_are_dropped():
    # 1. Table numbers in the body of the page stay intact (not dropped, not block breaks),
    #    while a footer "3" on the last line and a Vietnamese "Trang 2/5" footer are dropped.
    table_pages = [
        document_pdf_parser._PageText(
            page_number=1,
            text="\n".join(
                [
                    "Pricing Schedule",
                    "Unit price",
                    "500",
                    "Quantity",
                    "12",
                    "Currency: USD",
                    "3",
                ]
            ),
            extraction_mode="text_layer",
        ),
        document_pdf_parser._PageText(
            page_number=2,
            text="\n".join(
                [
                    "Payment must be settled in full.",
                    "Trang 2/5",
                ]
            ),
            extraction_mode="text_layer",
        ),
    ]
    surfaces, canonical = document_pdf_parser._build_page_surfaces(table_pages)
    assert "500" in canonical
    assert "12" in canonical
    assert "Unit price 500 Quantity 12" in canonical
    assert not any(block.normalized_content == "3" for s in surfaces for block in s.blocks)
    assert "Trang 2/5" not in canonical

    # 2. Cross-page stitching still merges a sentence across a bare footer page number "12".
    stitch_pages = [
        document_pdf_parser._PageText(
            page_number=12,
            text="\n".join(
                [
                    "1. Delivery",
                    "Supplier shall deliver the completed work within",
                    "12",
                ]
            ),
            extraction_mode="text_layer",
        ),
        document_pdf_parser._PageText(
            page_number=13,
            text="\n".join(
                [
                    "13",
                    "fifteen business days after milestone approval.",
                ]
            ),
            extraction_mode="text_layer",
        ),
    ]
    stitch_surfaces, _ = document_pdf_parser._build_page_surfaces(stitch_pages)
    assert [b.normalized_content for b in stitch_surfaces[0].blocks] == [
        "1. Delivery",
        "Supplier shall deliver the completed work within fifteen business days after milestone approval.",
    ]


def test_all_caps_wrapped_paragraphs_stay_one_block_while_standalone_caps_titles_split():
    warranty_page = document_pdf_parser._PageText(
        page_number=1,
        text="\n".join(
            [
                "EXCEPT AS EXPRESSLY PROVIDED HEREIN, NEITHER PARTY MAKES ANY",
                "WARRANTIES, EXPRESS OR IMPLIED, INCLUDING",
                "MERCHANTABILITY.",
            ]
        ),
        extraction_mode="text_layer",
    )
    surfaces_w, _ = document_pdf_parser._build_page_surfaces([warranty_page])
    assert [b.normalized_content for b in surfaces_w[0].blocks] == [
        "EXCEPT AS EXPRESSLY PROVIDED HEREIN, NEITHER PARTY MAKES ANY WARRANTIES, EXPRESS OR IMPLIED, INCLUDING MERCHANTABILITY."
    ]

    definitions_page = document_pdf_parser._PageText(
        page_number=1,
        text="\n".join(
            [
                "This agreement takes effect upon signature by both parties.",
                "DEFINITIONS",
                "Confidential Information means any non-public business data.",
            ]
        ),
        extraction_mode="text_layer",
    )
    surfaces_d, _ = document_pdf_parser._build_page_surfaces([definitions_page])
    assert [b.normalized_content for b in surfaces_d[0].blocks] == [
        "This agreement takes effect upon signature by both parties.",
        "DEFINITIONS",
        "Confidential Information means any non-public business data.",
    ]

    vn_page = document_pdf_parser._PageText(
        page_number=1,
        text="\n".join(
            [
                "ĐIỀU KHOẢN CHUNG",
                "Các bên cam kết thực hiện đúng toàn bộ nghĩa vụ trong hợp đồng này.",
            ]
        ),
        extraction_mode="text_layer",
    )
    surfaces_vn, _ = document_pdf_parser._build_page_surfaces([vn_page])
    assert [b.normalized_content for b in surfaces_vn[0].blocks] == [
        "ĐIỀU KHOẢN CHUNG",
        "Các bên cam kết thực hiện đúng toàn bộ nghĩa vụ trong hợp đồng này.",
    ]


def test_scanned_page_stored_as_image_strips_triggers_ocr_while_small_logo_page_stays_reliable(
    monkeypatch,
    tmp_path: Path,
):
    from io import BytesIO
    from PIL import Image

    def _png_bytes() -> bytes:
        buf = BytesIO()
        Image.new("RGB", (40, 20), color=(20, 20, 20)).save(buf, format="PNG")
        return buf.getvalue()

    img_bytes = _png_bytes()

    # 8 image strips of 12% page height each (96% total >= 25%) + Bates footer -> OCR runs.
    striped_path = tmp_path / "striped-scan.pdf"
    striped_doc = fitz.open()
    striped_page = striped_doc.new_page(width=612, height=792)
    strip_height = 792 * 0.12
    for idx in range(8):
        striped_page.insert_image(
            fitz.Rect(0, idx * strip_height, 612, (idx + 1) * strip_height),
            stream=img_bytes,
        )
    striped_page.insert_text((72, 775), "CONFIDENTIAL - ACME 000123", fontsize=9)
    striped_doc.save(striped_path)
    striped_doc.close()

    ocr_pages: list[int] = []

    def fake_ocr(page, page_index, parser_settings):
        ocr_pages.append(page_index + 1)
        return document_pdf_parser.OcrPageResult(
            text="1. Master Agreement\nVendor shall deliver all scanned milestones in accordance with this contract.",
            average_confidence=91.0,
            retained_token_count=14,
            low_confidence_token_ratio=0.05,
            languages="eng+vie",
            dpi=200,
        )

    monkeypatch.setattr(document_pdf_parser, "run_ocr_for_page", fake_ocr)
    striped_draft = document_pdf_parser.build_pdf_document_draft(striped_path)
    assert ocr_pages == [1]
    assert striped_draft.pdf_summary.extraction_modes_by_page == {1: "ocr"}

    # Normal text page with a small logo (~4% of page area) stays reliable without OCR.
    logo_path = tmp_path / "text-with-logo.pdf"
    logo_doc = fitz.open()
    logo_page = logo_doc.new_page(width=612, height=792)
    logo_page.insert_image(fitz.Rect(20, 20, 140, 180), stream=img_bytes)
    logo_page.insert_text((72, 220), "1. Services", fontsize=11)
    logo_page.insert_text((72, 240), "Vendor delivers software consulting services under this contract.", fontsize=11)
    logo_doc.save(logo_path)
    logo_doc.close()

    ocr_pages.clear()
    logo_draft = document_pdf_parser.build_pdf_document_draft(logo_path)
    assert ocr_pages == []
    assert logo_draft.quality_report.policy_result == "pass"
    assert logo_draft.pdf_summary.extraction_modes_by_page == {1: "text_layer"}




