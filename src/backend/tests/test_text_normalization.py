import re
import unicodedata

import pytest

from app.services.text_normalization import fold, nfc, tokenize


def test_nfc_composes_decomposed_vietnamese_and_handles_empty_values():
    composed = "Điều khoản phạt chậm thanh toán"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    assert nfc(decomposed) == composed
    assert nfc(composed) == composed
    assert nfc("") == ""
    assert nfc(None) == ""


def test_fold_strips_vietnamese_diacritics_maps_d_stroke_and_handles_all_caps():
    assert fold("Điều khoản Phạt") == "dieu khoan phat"
    assert fold("ĐIỀU 5 PHẠT VI PHẠM") == "dieu 5 phat vi pham"
    assert fold("Đơn giá (VNĐ)") == "don gia (vnd)"
    assert fold("đồng ý và ĐỒNG Ý") == "dong y va dong y"
    assert fold(unicodedata.normalize("NFD", "Số tiền thanh toán")) == "so tien thanh toan"
    assert fold("") == ""
    assert fold(None) == ""


def test_tokenize_handles_vietnamese_nfc_and_nfd_identically():
    sentence = "Điều 5: Phạt chậm thanh toán (VNĐ) — 100%"
    nfd_sentence = unicodedata.normalize("NFD", sentence)
    expected = ["dieu", "5", "phat", "cham", "thanh", "toan", "vnd", "100"]

    assert tokenize(sentence) == expected
    assert tokenize(nfd_sentence) == expected
    assert tokenize("") == []
    assert tokenize(None) == []


@pytest.mark.parametrize(
    "sample",
    [
        "The liability cap is limited to $5,000 and $500,000.",
        "foo_bar baz_123 _leading_ trailing_",
        "Section 2.1: API v2/v3 (2026-05-01) — 99.9% SLA!",
        "$$$ $100 USD_RATE 42 0xFF a_b_c",
        "   ---   ",
        "",
    ],
)
def test_tokenize_matches_legacy_ascii_regexes_exactly(sample: str):
    legacy_chat_re = re.compile(r"[A-Za-z0-9]+")
    legacy_rag_re = re.compile(r"[A-Za-z0-9$]+")

    assert tokenize(sample) == [token.lower() for token in legacy_chat_re.findall(sample)]
    assert tokenize(sample, keep_dollar=True) == [
        token.lower() for token in legacy_rag_re.findall(sample)
    ]


def test_tokenize_ascii_character_parity_across_full_ascii_range():
    all_ascii = "".join(chr(code) for code in range(128))
    legacy_chat_re = re.compile(r"[A-Za-z0-9]+")
    legacy_rag_re = re.compile(r"[A-Za-z0-9$]+")

    assert tokenize(all_ascii) == [token.lower() for token in legacy_chat_re.findall(all_ascii)]
    assert tokenize(all_ascii, keep_dollar=True) == [
        token.lower() for token in legacy_rag_re.findall(all_ascii)
    ]
