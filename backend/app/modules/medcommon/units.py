"""Dose and stock units.

``BMP_DOSE_UNITS``: code table "Dosiereinheit" of the Bundeseinheitlicher Medikationsplan (KBV, Anlage 3,
attribute ``du``). ``normalize_unit`` maps common German spellings to a comparison key so that a schedule in
"Stück" and a stock in "Tabletten" can be compared for the "Reichweite". Unknown units compare by their
case-folded text.
"""

from __future__ import annotations

import re

BMP_DOSE_UNITS: dict[str, str] = {
    "#": "Messlöffel",
    "0": "Messbecher",
    "1": "Stück",
    "2": "Pkg.",
    "3": "Flasche",
    "4": "Beutel",
    "5": "Hub",
    "6": "Tropfen",
    "7": "Teelöffel",
    "8": "Esslöffel",
    "9": "E",
    "a": "Tasse",
    "b": "Applikatorfüllung",
    "c": "Augenbadewanne",
    "d": "Dosierbriefchen",
    "e": "Dosierpipette",
    "f": "Dosierspritze",
    "g": "Einzeldosis",
    "h": "Glas",
    "i": "Likörglas",
    "j": "Messkappe",
    "k": "Messschale",
    "l": "Mio E",
    "m": "Mio IE",
    "n": "Pipettenteilstrich",
    "o": "Sprühstoß",
    "p": "IE",
    "q": "cm",
    "r": "l",
    "s": "ml",
    "t": "g",
    "u": "kg",
    "v": "mg",
}

# IFA dosage form codes that appear in BMP attribute ``f`` (selection; unknown codes are shown as is)
IFA_FORMS: dict[str, str] = {
    "TAB": "Tabletten",
    "FTA": "Filmtabletten",
    "KAP": "Kapseln",
    "HKP": "Hartkapseln",
    "WKA": "Weichkapseln",
    "BTA": "Brausetabletten",
    "RET": "Retardtabletten",
    "TRO": "Tropfen",
    "SAF": "Saft",
    "SAL": "Salbe",
    "CRE": "Creme",
    "GEL": "Gel",
    "PFL": "Pflaster",
    "SUP": "Zäpfchen",
    "SPR": "Spray",
}

_ALIASES: dict[str, tuple[str, ...]] = {
    "piece": (
        "stück",
        "stk",
        "stk.",
        "st",
        "st.",
        "tablette",
        "tabletten",
        "tabl",
        "tabl.",
        "tbl",
        "tbl.",
        "tab",
        "kapsel",
        "kapseln",
        "kps",
        "kap",
        "dragee",
        "dragees",
        "filmtablette",
        "filmtabletten",
        "brausetablette",
        "brausetabletten",
        "zäpfchen",
        "suppositorium",
        "suppositorien",
        "lutschtablette",
        "lutschtabletten",
        "retardtablette",
        "retardtabletten",
        "weichkapsel",
        "weichkapseln",
        "hartkapsel",
        "hartkapseln",
        "pcs",
        "piece",
        "pieces",
        "tablet",
        "tablets",
        "capsule",
        "capsules",
    ),
    "ml": ("ml", "milliliter", "millilitre"),
    "g": ("g", "gramm", "gram"),
    "mg": ("mg", "milligramm", "milligram"),
    "drop": ("tropfen", "trpf", "trpf.", "gtt", "drop", "drops"),
    "puff": ("hub", "hübe", "sprühstoß", "sprühstöße", "puff", "puffs", "spray"),
    "sachet": ("beutel", "sachet", "sachets"),
    "ie": ("ie", "i.e.", "iu", "i.u."),
    "spoon": ("messlöffel",),
}
_LOOKUP = {alias: key for key, aliases in _ALIASES.items() for alias in aliases}


def bmp_unit_text(code: str | None) -> str | None:
    return BMP_DOSE_UNITS.get(code) if code else None


def normalize_unit(text: str | None) -> str | None:
    """``"Tabletten"`` -> ``"piece"``; ``"ml"`` -> ``"ml"``; unknown -> case-folded text; empty -> ``None``."""
    if not text:
        return None
    value = re.sub(r"\s+", " ", text.strip().casefold())
    if not value:
        return None
    return _LOOKUP.get(value, value)
