"""Small text helpers shared by core and modules."""

from __future__ import annotations

import re
import unicodedata

_GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def slugify(text: str, max_length: int = 40, fallback: str = "x") -> str:
    """``"Anna Müller"`` -> ``"anna-mueller"`` (ASCII, lowercase, hyphens, German transliteration)."""
    text = text.translate(_GERMAN)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    text = text[:max_length].strip("-")
    return text or fallback


def normalize_key(text: str) -> str:
    """Normalisation for alias lookups: NFKC, casefold, collapsed whitespace, trimmed punctuation."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip(" .:;,*")
