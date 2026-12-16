from __future__ import annotations

import math
import re
import shlex
import sys
from collections import Counter
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from statistics import mean

import fitz
import pytesseract
from PIL import Image

from app.core.config import Settings, settings
from app.services.document_parser import (
    _SECTION_TITLE_MAX_LENGTH,
    ParsedBlockDraft,
    ParsedDocumentDraft,
    ParsedSurfaceDraft,
    build_block_key,
    normalize_content,
)
from app.services.review_export import sanitize_xml_text
from app.services.text_normalization import nfc


_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
_NUMBERED_HEADING_RE = re.compile(r"^(?P<number>\d+(?:\.\d+){0,5})(?P<dot>\.)?\s+(?P<rest>\S.*)$")
_THOUSAND_GROUP_NUMBER_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+(?:\s|$)")
_LIST_ITEM_RE = re.compile(r"^(?:\([A-Za-zĐđ0-9]+\)|[A-Za-zĐđ0-9]+[.)]|[-*+])\s+\S")
_EXPLICIT_PAGE_NUMBER_LINE_RE = re.compile(
    r"^(?:(?:page|trang)\s+\d+(?:\s*(?:of|/|trên)\s*\d+)?|-\s*\d+\s*-)$",
    re.IGNORECASE,
)
_BARE_PAGE_NUMBER_LINE_RE = re.compile(r"^\d{1,4}$")
_SENTENCE_END_RE = re.compile(r"""[.!?:;…]["')\]]*$""")
_HYPHEN_WORD_END_RE = re.compile(r"\w-$")
_WORD_START_RE = re.compile(r"^\w")
_LEGAL_HEADING_SEPARATOR_RE = re.compile(
    r"^(?:article|section|clause|điều|khoản|mục|chương|phụ\s+lục)\s+\S+\s*[:.—–-]",
    re.IGNORECASE,
)
_METADATA_LABEL_RE = re.compile(r"^[^:.]{2,35}:\s+\S")
_LEGAL_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:article|section|clause)\s+\d+"
    r"|(?:điều|khoản|mục|chương)\s+(?:\d+(?:\.\d+){0,5}|[ivxlcdm]+)\b[.:)]?(?:\s+\S|$)"
    r"|phụ\s+lục\s+(?:\d+(?:\.\d+){0,5}|[ivxlcdm]+|[a-z])\b[.:)]?(?:\s+\S|$)"
    r")",
    re.IGNORECASE,
)
_MATERIAL_TABLE_KEYWORDS = {
    "amount",
    "credit",
    "due",
    "fee",
    "milestone",
    "payment",
    "price",
    "pricing",
    "service",
    "sla",
}
_MONEY_OR_DATE_RE = re.compile(
    r"(?:[$]\s?\d|\b(?:EUR|GBP|USD|VND)\s?\d|\d{4}-\d{2}-\d{2}|\d+\s?%)",
    re.IGNORECASE,
)

_LIGATURES_MAP = {
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬀ": "ff",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "ft",
    "ﬆ": "st",
}


def _clean_pdf_text(text: str) -> str:
    if not text:
        return text
    text = nfc(sanitize_xml_text(text))
    for lig, rep in _LIGATURES_MAP.items():
        text = text.replace(lig, rep)
    # Ghép từ gạch nối xuống dòng (ví dụ: "represen-\ntative" -> "representative")
    text = re.sub(r"(\w+)-\s*\r?\n\s*(\w+)", r"\1\2", text)
    return text


class _PdfResourceLimitError(ValueError):
    """Raised when a PDF exceeds parser safety/resource limits."""


def _ensure_pixmap_within_bounds(
    page,
    page_index: int,
    zoom: float,
    parser_settings: Settings,
) -> None:
    rect = page.rect
    if (
        not math.isfinite(rect.width)
        or not math.isfinite(rect.height)
        or rect.width <= 0
        or rect.height <= 0
    ):
        raise _PdfResourceLimitError(
            f"PDF page {page_index + 1} has invalid page dimensions."
        )
    estimated_width = math.ceil(rect.width * zoom)
    estimated_height = math.ceil(rect.height * zoom)
    estimated_pixels = estimated_width * estimated_height
    if estimated_pixels > parser_settings.pdf_max_pixmap_pixels:
        raise _PdfResourceLimitError(
            f"PDF page {page_index + 1} pixmap exceeds maximum allowed pixels ({parser_settings.pdf_max_pixmap_pixels})."
        )


@dataclass(slots=True)
class ParserDiagnostic:
    code: str
    severity: str
    message: str
    count: int = 1
    samples: list[str] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "count": self.count,
            "samples": self.samples,
            "metadata": self.metadata,
        }


@dataclass(slots=True)
class ParserCoverage:
    policy_result: str
    canonical_text_length: int
    secondary_text_length: int
    expected_token_count: int
    retained_token_count: int
    low_confidence_token_ratio: float | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "policy_result": self.policy_result,
            "canonical_text_length": self.canonical_text_length,
            "secondary_text_length": self.secondary_text_length,
            "expected_token_count": self.expected_token_count,
            "retained_token_count": self.retained_token_count,
            "low_confidence_token_ratio": self.low_confidence_token_ratio,
        }


@dataclass(slots=True)
class PdfSummary:
    page_count: int
    text_layer_page_count: int
    ocr_page_count: int
    failed_page_count: int
    table_like_page_count: int
    extraction_modes_by_page: dict[int, str]
    ocr_languages: str
    average_ocr_confidence: float | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "page_count": self.page_count,
            "text_layer_page_count": self.text_layer_page_count,
            "ocr_page_count": self.ocr_page_count,
            "failed_page_count": self.failed_page_count,
            "table_like_page_count": self.table_like_page_count,
            "extraction_modes_by_page": {
                str(page_number): mode
                for page_number, mode in self.extraction_modes_by_page.items()
            },
            "ocr_languages": self.ocr_languages,
            "average_ocr_confidence": self.average_ocr_confidence,
        }


@dataclass(slots=True)
class ParserQualityReport:
    policy_result: str
    coverage: ParserCoverage
    diagnostics: list[ParserDiagnostic] = field(default_factory=list)
    failure_message: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "policy_result": self.policy_result,
            "coverage": self.coverage.to_dict(),
            "diagnostics": [diagnostic.to_dict() for diagnostic in self.diagnostics],
            "failure_message": self.failure_message,
        }


@dataclass(slots=True)
class OcrPageResult:
    text: str
    average_confidence: float
    retained_token_count: int
    low_confidence_token_ratio: float
    languages: str
    dpi: int


@dataclass(slots=True)
class _PageText:
    page_number: int
    text: str
    extraction_mode: str
    ocr_result: OcrPageResult | None = None


def build_pdf_document_draft(
    file_path: Path,
    *,
    parser_settings: Settings = settings,
) -> ParsedDocumentDraft:
    try:
        pdf_document = fitz.open(file_path)
    except Exception as exc:  # pragma: no cover - library-specific failure surface
        raise ValueError("Unable to open .pdf file") from exc

    diagnostics: list[ParserDiagnostic] = []
    warnings: list[str] = []
    pages: list[_PageText] = []
    extraction_modes_by_page: dict[int, str] = {}
    ocr_attempted_pages = 0

    page_count = 0
    try:
        if pdf_document.is_encrypted:
            raise ValueError("PDF is password-protected and cannot be parsed.")
        page_count = pdf_document.page_count
        if page_count > parser_settings.pdf_max_pages:
            raise _PdfResourceLimitError(
                f"PDF exceeds maximum supported page count ({parser_settings.pdf_max_pages} pages)."
            )

        for page_index, page in enumerate(pdf_document):
            page_number = page_index + 1
            _ensure_pixmap_within_bounds(page, page_index, 1.0, parser_settings)
            native_text = page.get_text("text") or ""
            has_large_image = _has_large_raster_image(page)
            if _text_layer_is_reliable(
                native_text,
                parser_settings,
                has_large_raster_image=has_large_image,
            ):
                pages.append(
                    _PageText(
                        page_number=page_number,
                        text=_clean_pdf_text(native_text),
                        extraction_mode="text_layer",
                    )
                )
                extraction_modes_by_page[page_number] = "text_layer"
                continue

            if _page_ink_ratio(page, parser_settings) <= parser_settings.pdf_blank_page_max_ink_ratio:
                extraction_modes_by_page[page_number] = "ignored_blank"
                continue

            if not parser_settings.pdf_ocr_enabled:
                diagnostics.append(
                    ParserDiagnostic(
                        code="pdf_text_layer_unreliable",
                        severity="error",
                        message="PDF page has no reliable text layer and OCR is disabled.",
                        samples=[normalize_content(native_text)[:160]],
                        metadata={
                            "page": page_number,
                            "extraction_mode": "text_layer",
                        },
                    )
                )
                extraction_modes_by_page[page_number] = "failed"
                continue

            ocr_attempted_pages += 1
            if ocr_attempted_pages > parser_settings.pdf_max_ocr_pages:
                raise _PdfResourceLimitError(
                    f"PDF exceeds maximum OCR page limit ({parser_settings.pdf_max_ocr_pages} pages)."
                )

            try:
                ocr_result = run_ocr_for_page(page, page_index, parser_settings)
            except _PdfResourceLimitError:
                raise
            except Exception as exc:  # pragma: no cover - depends on local Tesseract
                diagnostics.append(
                    ParserDiagnostic(
                        code="pdf_ocr_runtime_failed",
                        severity="error",
                        message="PDF OCR fallback failed before producing trusted text.",
                        samples=[str(exc)],
                        metadata={
                            "page": page_number,
                            "extraction_mode": "ocr",
                            "languages": parser_settings.pdf_ocr_languages,
                        },
                    )
                )
                extraction_modes_by_page[page_number] = "failed"
                continue

            ocr_failure = _ocr_quality_failure(ocr_result, parser_settings)
            if ocr_failure is not None:
                diagnostics.append(
                    ParserDiagnostic(
                        code="pdf_ocr_quality_failed",
                        severity="error",
                        message=ocr_failure,
                        samples=[normalize_content(ocr_result.text)[:160]],
                        metadata={
                            "page": page_number,
                            "confidence": ocr_result.average_confidence,
                            "retained_token_count": ocr_result.retained_token_count,
                            "low_confidence_token_ratio": ocr_result.low_confidence_token_ratio,
                            "extraction_mode": "ocr",
                            "languages": ocr_result.languages,
                            "dpi": ocr_result.dpi,
                        },
                    )
                )
                extraction_modes_by_page[page_number] = "failed"
                continue

            pages.append(
                _PageText(
                    page_number=page_number,
                    text=_clean_pdf_text(ocr_result.text),
                    extraction_mode="ocr",
                    ocr_result=ocr_result,
                )
            )
            extraction_modes_by_page[page_number] = "ocr"
            warnings.append(f"PDF OCR fallback used on page {page_number}")
            diagnostics.append(
                ParserDiagnostic(
                    code="pdf_ocr_used",
                    severity="warning",
                    message="PDF page used local OCR fallback as parser truth.",
                    samples=[normalize_content(ocr_result.text)[:160]],
                    metadata={
                        "page": page_number,
                        "confidence": ocr_result.average_confidence,
                        "retained_token_count": ocr_result.retained_token_count,
                        "low_confidence_token_ratio": ocr_result.low_confidence_token_ratio,
                        "extraction_mode": "ocr",
                        "languages": ocr_result.languages,
                        "dpi": ocr_result.dpi,
                    },
                )
            )
    finally:
        pdf_document.close()

    table_like_pages = [page.page_number for page in pages if _has_material_table_like_text(page.text)]
    if table_like_pages:
        diagnostics.append(
            ParserDiagnostic(
                code="pdf_material_table_unstructured",
                severity="warning",
                message="PDF contains material table-like text that is flattened as plain text.",
                count=len(table_like_pages),
                samples=[f"page {page_number}" for page_number in table_like_pages[:5]],
                metadata={
                    "pages": table_like_pages,
                    "impact_policy": "warn",
                    "extraction_mode": "text_or_ocr",
                },
            )
        )

    surfaces, canonical_text = _build_page_surfaces(pages)
    ocr_confidences = [
        page.ocr_result.average_confidence
        for page in pages
        if page.ocr_result is not None
    ]
    secondary_text = "\n".join(page.text for page in pages)
    total_tokens = _count_tokens(secondary_text)
    retained_tokens = sum(
        page.ocr_result.retained_token_count if page.ocr_result is not None else _count_tokens(page.text)
        for page in pages
    )
    max_low_confidence_ratio = max(
        (
            page.ocr_result.low_confidence_token_ratio
            for page in pages
            if page.ocr_result is not None
        ),
        default=None,
    )

    failed_page_count = sum(1 for mode in extraction_modes_by_page.values() if mode == "failed")

    has_errors = any(diagnostic.severity == "error" for diagnostic in diagnostics)
    if not surfaces and not has_errors:
        diagnostics.append(
            ParserDiagnostic(
                code="pdf_no_extractable_truth",
                severity="error",
                message="PDF parser produced no valid page text blocks.",
                metadata={"impact_policy": "fail"},
            )
        )
        has_errors = True

    has_warnings = any(d.severity == "warning" for d in diagnostics) or bool(warnings)
    policy_result = "fail" if has_errors else "warn" if has_warnings else "pass"
    if policy_result == "fail":
        surfaces = []

    pdf_summary = PdfSummary(
        page_count=page_count,
        text_layer_page_count=sum(1 for page in pages if page.extraction_mode == "text_layer"),
        ocr_page_count=sum(1 for page in pages if page.extraction_mode == "ocr"),
        failed_page_count=failed_page_count,
        table_like_page_count=len(table_like_pages),
        extraction_modes_by_page=extraction_modes_by_page,
        ocr_languages=parser_settings.pdf_ocr_languages,
        average_ocr_confidence=round(mean(ocr_confidences), 2) if ocr_confidences else None,
    )
    failure_message: str | None = None
    if policy_result == "fail":
        error_details = [
            (
                f"page {d.metadata['page']}: {d.message}"
                if d.metadata.get("page") is not None
                else d.message
            )
            for d in diagnostics
            if d.severity == "error"
        ]
        detail_suffix = "; ".join(error_details[:3])
        failure_message = (
            f"PDF parser quality policy failed ({detail_suffix})"
            if detail_suffix
            else "PDF parser quality policy failed"
        )
    quality_report = ParserQualityReport(
        policy_result=policy_result,
        coverage=ParserCoverage(
            policy_result=policy_result,
            canonical_text_length=len(canonical_text),
            secondary_text_length=len(secondary_text),
            expected_token_count=total_tokens,
            retained_token_count=retained_tokens,
            low_confidence_token_ratio=max_low_confidence_ratio,
        ),
        diagnostics=diagnostics,
        failure_message=failure_message,
    )

    return ParsedDocumentDraft(
        surfaces=surfaces,
        warnings=warnings,
        quality_report=quality_report,
        pdf_summary=pdf_summary,
    )


def _windows_short_path(path_str: str) -> str:
    if sys.platform != "win32":
        return path_str
    try:
        import ctypes

        length = ctypes.windll.kernel32.GetShortPathNameW(path_str, None, 0)
        if length <= 0:
            return path_str
        buffer = ctypes.create_unicode_buffer(length)
        written = ctypes.windll.kernel32.GetShortPathNameW(path_str, buffer, length)
        if 0 < written < length and buffer.value:
            return buffer.value
    except Exception:
        pass
    return path_str


def _build_tesseract_config(parser_settings: Settings) -> str:
    tessdata_prefix = (parser_settings.tessdata_prefix or "").strip()
    if not tessdata_prefix:
        return ""
    if sys.platform == "win32":
        resolved_prefix = _windows_short_path(tessdata_prefix)
        if any(ch.isspace() for ch in resolved_prefix):
            escaped = resolved_prefix.replace('"', '\\"')
            return f'--tessdata-dir "{escaped}"'
        return f"--tessdata-dir {resolved_prefix}"
    return f"--tessdata-dir {shlex.quote(tessdata_prefix)}"


def run_ocr_for_page(
    page,
    page_index: int,
    parser_settings: Settings,
) -> OcrPageResult:
    if parser_settings.tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = parser_settings.tesseract_cmd
    tesseract_config = _build_tesseract_config(parser_settings)

    dpi = parser_settings.pdf_ocr_dpi
    zoom = dpi / 72
    _ensure_pixmap_within_bounds(page, page_index, zoom, parser_settings)
    pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    with Image.open(BytesIO(pixmap.tobytes("png"))) as image:
        data = pytesseract.image_to_data(
            image,
            lang=parser_settings.pdf_ocr_languages,
            config=tesseract_config,
            output_type=pytesseract.Output.DICT,
            timeout=parser_settings.pdf_ocr_page_timeout_seconds,
        )

    raw_texts = data.get("text", [])
    raw_confs = data.get("conf", [])
    block_nums = data.get("block_num")
    par_nums = data.get("par_num")
    line_nums = data.get("line_num")
    has_grouping = (
        isinstance(raw_texts, (list, tuple))
        and isinstance(block_nums, (list, tuple))
        and isinstance(par_nums, (list, tuple))
        and isinstance(line_nums, (list, tuple))
        and len(block_nums) >= len(raw_texts)
        and len(par_nums) >= len(raw_texts)
        and len(line_nums) >= len(raw_texts)
    )

    words: list[str] = []
    paragraphs: dict[tuple[object, object], dict[object, list[str]]] = {}
    confidences: list[float] = []
    low_confidence_count = 0
    for index, (text, confidence_raw) in enumerate(zip(raw_texts, raw_confs, strict=False)):
        normalized_word = normalize_content(str(text))
        if not normalized_word:
            continue
        try:
            confidence = float(confidence_raw)
        except (TypeError, ValueError):
            continue
        if confidence < 0:
            continue
        words.append(normalized_word)
        confidences.append(confidence)
        if confidence < parser_settings.pdf_ocr_min_confidence:
            low_confidence_count += 1
        if has_grouping:
            paragraph_lines = paragraphs.setdefault((block_nums[index], par_nums[index]), {})
            paragraph_lines.setdefault(line_nums[index], []).append(normalized_word)

    grouped_text = (
        "\n\n".join(
            "\n".join(" ".join(line_words) for line_words in paragraph_lines.values())
            for paragraph_lines in paragraphs.values()
        )
        if has_grouping
        else " ".join(words)
    )

    average_confidence = round(mean(confidences), 2) if confidences else 0.0
    retained_token_count = len(words)
    low_confidence_token_ratio = (
        low_confidence_count / retained_token_count
        if retained_token_count
        else 1.0
    )
    return OcrPageResult(
        text=grouped_text,
        average_confidence=average_confidence,
        retained_token_count=retained_token_count,
        low_confidence_token_ratio=round(low_confidence_token_ratio, 4),
        languages=parser_settings.pdf_ocr_languages,
        dpi=dpi,
    )


def _has_large_raster_image(page) -> bool:
    rect = getattr(page, "rect", None)
    if rect is None:
        return False
    page_x0 = float(getattr(rect, "x0", 0.0))
    page_y0 = float(getattr(rect, "y0", 0.0))
    page_x1 = float(getattr(rect, "x1", page_x0 + float(rect.width)))
    page_y1 = float(getattr(rect, "y1", page_y0 + float(rect.height)))
    page_area = max(0.0, (page_x1 - page_x0) * (page_y1 - page_y0))
    if page_area <= 0:
        return False
    get_image_info = getattr(page, "get_image_info", None)
    if callable(get_image_info):
        try:
            images = get_image_info(xrefs=False)
        except Exception:
            images = []
        total_image_area = 0.0
        for info in images:
            bbox = info.get("bbox") if isinstance(info, dict) else None
            if bbox and len(bbox) == 4:
                clipped_x0 = max(page_x0, min(page_x1, float(bbox[0])))
                clipped_y0 = max(page_y0, min(page_y1, float(bbox[1])))
                clipped_x1 = max(page_x0, min(page_x1, float(bbox[2])))
                clipped_y1 = max(page_y0, min(page_y1, float(bbox[3])))
                img_area = max(0.0, (clipped_x1 - clipped_x0) * (clipped_y1 - clipped_y0))
                total_image_area = min(page_area, total_image_area + img_area)
                if total_image_area / page_area >= 0.25:
                    return True
        return False
    return False


def _text_layer_is_reliable(
    text: str,
    parser_settings: Settings,
    *,
    has_large_raster_image: bool = False,
) -> bool:
    normalized = normalize_content(text)
    if not normalized:
        return False

    tokens = _tokens(normalized)
    if not tokens:
        return False

    if has_large_raster_image:
        if len(normalized) < parser_settings.pdf_text_min_chars_per_page:
            return False
        if len(tokens) < parser_settings.pdf_text_min_tokens_per_page:
            return False

    non_space = [character for character in normalized if not character.isspace()]
    if not non_space:
        return False
    printable_ratio = sum(1 for character in non_space if character.isprintable()) / len(non_space)
    if printable_ratio < parser_settings.pdf_text_min_printable_ratio:
        return False

    replacement_ratio = sum(1 for character in non_space if character == "\ufffd") / len(non_space)
    if replacement_ratio > 0.05:
        return False

    token_counts = Counter(token.lower() for token in tokens)
    if len(tokens) >= 12:
        top_token_share = token_counts.most_common(1)[0][1] / len(tokens)
        if top_token_share > 0.35:
            return False

    duplicate_ratio = sum(count - 1 for count in token_counts.values()) / len(tokens)
    return duplicate_ratio <= parser_settings.pdf_text_max_duplicate_token_ratio


def _page_ink_ratio(page, parser_settings: Settings) -> float:
    zoom = max(parser_settings.pdf_ocr_dpi / 72 / 8, 0.25)
    page_index = getattr(page, "number", 0)
    _ensure_pixmap_within_bounds(page, page_index, zoom, parser_settings)
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(zoom, zoom),
        colorspace=fitz.csGRAY,
        alpha=False,
    )
    total_pixels = pixmap.width * pixmap.height
    if not pixmap.samples or total_pixels <= 0:
        return 0.0
    image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
    histogram = image.histogram()
    dark_pixels = sum(histogram[:245])
    return dark_pixels / total_pixels


def _ocr_quality_failure(
    ocr_result: OcrPageResult,
    parser_settings: Settings,
) -> str | None:
    if ocr_result.average_confidence < parser_settings.pdf_ocr_min_confidence:
        return (
            f"OCR average confidence ({ocr_result.average_confidence:.1f}) is below "
            f"the configured parser truth threshold ({parser_settings.pdf_ocr_min_confidence:.1f})."
        )
    if ocr_result.retained_token_count < parser_settings.pdf_ocr_min_retained_tokens:
        short_page_min_confidence = max(parser_settings.pdf_ocr_min_confidence, 70.0)
        if ocr_result.retained_token_count < 1 or ocr_result.average_confidence < short_page_min_confidence:
            return (
                f"OCR retained too few tokens ({ocr_result.retained_token_count}) "
                "for reliable parser truth."
            )
    if (
        ocr_result.low_confidence_token_ratio
        > parser_settings.pdf_ocr_max_low_confidence_token_ratio
    ):
        return (
            f"OCR has too many low-confidence tokens ({ocr_result.low_confidence_token_ratio:.2%}) "
            f"above threshold ({parser_settings.pdf_ocr_max_low_confidence_token_ratio:.2%})."
        )
    return None


def _looks_like_page_number_line(normalized_text: str) -> bool:
    return bool(_EXPLICIT_PAGE_NUMBER_LINE_RE.match(normalized_text.strip()))


def _looks_like_bare_page_number_line(normalized_text: str) -> bool:
    return bool(_BARE_PAGE_NUMBER_LINE_RE.match(normalized_text.strip()))


def _is_all_caps_line(normalized_text: str) -> bool:
    stripped = normalized_text.strip()
    if not stripped:
        return False
    letters = [ch for ch in stripped if ch.isalpha()]
    return len(letters) >= 2 and all(ch.isupper() for ch in letters)


def _looks_like_all_caps_title(normalized_text: str) -> bool:
    stripped = normalized_text.strip()
    if not stripped or len(stripped) > 80 or _SENTENCE_END_RE.search(stripped):
        return False
    if _HYPHEN_WORD_END_RE.search(stripped):
        return False
    return _is_all_caps_line(stripped)


def _looks_like_standalone_title_or_metadata(normalized_text: str) -> bool:
    stripped = normalized_text.strip()
    if _looks_like_all_caps_title(stripped):
        return True
    if len(stripped) <= 90 and _METADATA_LABEL_RE.match(stripped) and not stripped.endswith((",", "-")):
        return True
    return False


def _should_stitch_cross_page(previous_block: ParsedBlockDraft, next_normalized: str, next_block_type: str) -> bool:
    if previous_block.block_type not in {"paragraph", "list_item"} or next_block_type != "paragraph":
        return False
    if _looks_like_page_number_line(previous_block.normalized_content) or _looks_like_page_number_line(next_normalized):
        return False
    if _looks_like_standalone_title_or_metadata(previous_block.normalized_content):
        return False
    if _looks_like_all_caps_title(next_normalized):
        return False
    prev_text = previous_block.normalized_content.rstrip()
    if not prev_text:
        return False
    if _HYPHEN_WORD_END_RE.search(prev_text) and _WORD_START_RE.search(next_normalized):
        return True
    return not _SENTENCE_END_RE.search(prev_text)


def _join_cross_page_text(previous_text: str, next_text: str) -> str:
    prev_stripped = previous_text.rstrip()
    next_stripped = next_text.lstrip()
    if _HYPHEN_WORD_END_RE.search(prev_stripped) and _WORD_START_RE.search(next_stripped):
        return f"{prev_stripped[:-1]}{next_stripped}"
    return f"{prev_stripped} {next_stripped}"


def _build_page_surfaces(pages: list[_PageText]) -> tuple[list[ParsedSurfaceDraft], str]:
    surfaces: list[ParsedSurfaceDraft] = []
    canonical_parts: list[str] = []
    next_order_index = 0
    current_section_title: str | None = None
    last_page_block: ParsedBlockDraft | None = None

    for page in pages:
        blocks: list[ParsedBlockDraft] = []
        raw_blocks = _split_text_blocks(page.text)
        seen_content_block_on_page = False

        for raw_block in raw_blocks:
            normalized = normalize_content(raw_block)
            if not normalized or _looks_like_page_number_line(normalized):
                continue

            block_type, heading_level = _classify_pdf_block(normalized)
            if (
                not seen_content_block_on_page
                and last_page_block is not None
                and _should_stitch_cross_page(last_page_block, normalized, block_type)
            ):
                merged_raw = _join_cross_page_text(last_page_block.raw_content, raw_block)
                merged_normalized = normalize_content(
                    _join_cross_page_text(last_page_block.normalized_content, normalized)
                )
                last_page_block.raw_content = merged_raw
                last_page_block.normalized_content = merged_normalized
                last_page_block.block_key = build_block_key(
                    last_page_block.order_index,
                    last_page_block.block_type,
                    merged_normalized,
                )
                if canonical_parts:
                    canonical_parts[-1] = merged_normalized
                seen_content_block_on_page = True
                continue

            seen_content_block_on_page = True
            section_title = current_section_title
            if block_type == "heading":
                section_title = normalized[:_SECTION_TITLE_MAX_LENGTH]
                current_section_title = section_title

            block_draft = ParsedBlockDraft(
                block_key=build_block_key(next_order_index, block_type, normalized),
                block_type=block_type,
                section_title=section_title,
                heading_level=heading_level,
                order_index=next_order_index,
                surface_order_index=len(blocks),
                raw_content=raw_block,
                normalized_content=normalized,
            )
            blocks.append(block_draft)
            canonical_parts.append(normalized)
            next_order_index += 1
            last_page_block = block_draft

        if not blocks:
            continue

        surfaces.append(
            ParsedSurfaceDraft(
                surface_type="page",
                surface_key=f"pdf-page-{page.page_number}",
                logical_order_index=len(surfaces),
                section_ref=f"page-{page.page_number}",
                notes=f"PDF extraction mode: {page.extraction_mode}",
                blocks=blocks,
                tables=[],
            )
        )

    return surfaces, "\n".join(canonical_parts)


def _split_text_blocks(text: str) -> list[str]:
    normalized_lines = [normalize_content(line) for line in text.splitlines()]
    non_empty_indices = [idx for idx, line in enumerate(normalized_lines) if line]
    first_non_empty = non_empty_indices[0] if non_empty_indices else None
    last_non_empty = non_empty_indices[-1] if non_empty_indices else None

    effective_lines: list[str] = []
    for idx, normalized_line in enumerate(normalized_lines):
        if not normalized_line:
            effective_lines.append("")
            continue
        is_explicit_page_num = _looks_like_page_number_line(normalized_line)
        is_edge_bare_page_num = (
            (idx == first_non_empty or idx == last_non_empty)
            and _looks_like_bare_page_number_line(normalized_line)
        )
        if is_explicit_page_num or is_edge_bare_page_num:
            effective_lines.append("")
        else:
            effective_lines.append(normalized_line)

    blocks: list[str] = []
    paragraph_lines: list[str] = []
    line_count = len(effective_lines)
    for idx, normalized_line in enumerate(effective_lines):
        if not normalized_line:
            if paragraph_lines:
                blocks.append(" ".join(paragraph_lines))
                paragraph_lines = []
            continue

        is_numbered_or_legal_heading = _extract_heading_level(normalized_line) is not None
        is_standalone_caps_title = False
        if not is_numbered_or_legal_heading and _looks_like_all_caps_title(normalized_line):
            prev_line = effective_lines[idx - 1] if idx > 0 else ""
            prev_is_boundary = idx == 0 or not prev_line or bool(_SENTENCE_END_RE.search(prev_line))
            next_non_empty = ""
            for lookahead in range(idx + 1, line_count):
                if effective_lines[lookahead]:
                    next_non_empty = effective_lines[lookahead]
                    break
            next_is_all_caps = _is_all_caps_line(next_non_empty) if next_non_empty else False
            is_standalone_caps_title = prev_is_boundary and not next_is_all_caps

        is_list = bool(_LIST_ITEM_RE.match(normalized_line))

        if is_numbered_or_legal_heading or is_standalone_caps_title or is_list:
            if paragraph_lines:
                blocks.append(" ".join(paragraph_lines))
                paragraph_lines = []
            blocks.append(normalized_line)
        else:
            paragraph_lines.append(normalized_line)

    if paragraph_lines:
        blocks.append(" ".join(paragraph_lines))
    return blocks


def _classify_pdf_block(normalized_content: str) -> tuple[str, int | None]:
    heading_level = _extract_heading_level(normalized_content)
    if heading_level is not None:
        return "heading", heading_level
    if _LIST_ITEM_RE.match(normalized_content):
        return "list_item", None
    return "paragraph", None


def _extract_heading_level(normalized_content: str) -> int | None:
    if len(normalized_content) > 120:
        return None
    if _THOUSAND_GROUP_NUMBER_RE.match(normalized_content):
        return None
    match = _NUMBERED_HEADING_RE.match(normalized_content)
    if match is not None:
        number = match.group("number")
        has_dot = match.group("dot") is not None
        rest = match.group("rest")
        segments = [segment for segment in number.split(".") if segment]
        if len(segments) == 1 and not has_dot:
            if _SENTENCE_END_RE.search(normalized_content) or not rest[0].isupper():
                return None
        return min(max(len(segments), 1), 6)
    if _LEGAL_HEADING_RE.match(normalized_content):
        if (
            normalized_content.rstrip().endswith(".")
            and not _LEGAL_HEADING_SEPARATOR_RE.match(normalized_content)
        ):
            return None
        return 1
    return None


def _has_material_table_like_text(text: str) -> bool:
    lines = [normalize_content(line).lower() for line in text.splitlines() if normalize_content(line)]
    if len(lines) < 2:
        return False

    keyword_hits = sum(
        1
        for keyword in _MATERIAL_TABLE_KEYWORDS
        if any(keyword in line for line in lines)
    )
    value_hits = sum(1 for line in lines if _MONEY_OR_DATE_RE.search(line))
    column_like_lines = sum(
        1
        for line in lines
        if len(_tokens(line)) >= 3 and ("  " in line or "\t" in line)
    )
    compact_column_lines = sum(
        1
        for line in lines
        if len(_tokens(line)) >= 4 and _MONEY_OR_DATE_RE.search(line)
    )
    return keyword_hits >= 2 and value_hits >= 1 and (column_like_lines >= 1 or compact_column_lines >= 1)


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text)


def _count_tokens(text: str) -> int:
    return len(_tokens(text))
