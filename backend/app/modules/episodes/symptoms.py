"""Small symptom catalog for quick entry. Plain labels only - no severity rules, no medical meaning.

Kept inside the module during the parallel phase (could move to ``catalog/episodes/`` later).
"""

from __future__ import annotations

SYMPTOMS: dict[str, dict[str, str]] = {
    "fever": {"de": "Fieber", "en": "Fever"},
    "chills": {"de": "Schüttelfrost", "en": "Chills"},
    "cough": {"de": "Husten", "en": "Cough"},
    "sore_throat": {"de": "Halsschmerzen", "en": "Sore throat"},
    "runny_nose": {"de": "Schnupfen", "en": "Runny nose"},
    "headache": {"de": "Kopfschmerzen", "en": "Headache"},
    "earache": {"de": "Ohrenschmerzen", "en": "Earache"},
    "aches": {"de": "Gliederschmerzen", "en": "Body aches"},
    "fatigue": {"de": "Müdigkeit", "en": "Fatigue"},
    "appetite_loss": {"de": "Appetitlosigkeit", "en": "Loss of appetite"},
    "nausea": {"de": "Übelkeit", "en": "Nausea"},
    "vomiting": {"de": "Erbrechen", "en": "Vomiting"},
    "diarrhea": {"de": "Durchfall", "en": "Diarrhoea"},
    "rash": {"de": "Ausschlag", "en": "Rash"},
    "other": {"de": "Sonstiges", "en": "Other"},
}


def symptom_label(slug: str, label: str | None = None, lang: str = "de") -> str:
    """Display text: the free-text label if given, else the catalog name (falls back to the slug)."""
    if label:
        return label
    names = SYMPTOMS.get(slug)
    if names is None:
        return slug
    return names.get(lang) or names["de"]
