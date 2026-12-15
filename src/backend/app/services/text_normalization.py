from __future__ import annotations

import re
import unicodedata

_TOKEN_RE = re.compile(r"[^\W_]+")
_TOKEN_WITH_DOLLAR_RE = re.compile(r"(?:[^\W_]|\$)+")


def nfc(text: str | None) -> str:
    if not text:
        return ""
    return unicodedata.normalize("NFC", text)


def fold(text: str | None) -> str:
    if not text:
        return ""
    if text.isascii():
        return text.lower()
    normalized = unicodedata.normalize("NFC", text).casefold().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", normalized)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", stripped)


def tokenize(text: str | None, *, keep_dollar: bool = False) -> list[str]:
    normalized = nfc(text)
    if not normalized:
        return []
    pattern = _TOKEN_WITH_DOLLAR_RE if keep_dollar else _TOKEN_RE
    return [folded for token in pattern.findall(normalized) if (folded := fold(token))]
