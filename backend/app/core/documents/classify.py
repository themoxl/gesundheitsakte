"""Guess a document's kind from its text (local rules: no AI, no network, no diagnosis).

``guess_kind(text, title="", filename="") -> KindGuess | None`` scores cue words per kind (German, some English) in the
recognised text, the title and the original file name. It answers only when one kind is clearly ahead; otherwise
``None`` and the document keeps its kind. The cues it found come back with the guess, so the UI can say why
("erkannt an: Audiogramm, Hörtest").

Words that occur in many kinds stay out on purpose: "Untersuchung" heads the result table of every lab report and
appears in imaging reports, "Befund" is everywhere. Cues are written in normalised form (lower case, ä→ae, ö→oe,
ü→ue, ß→ss, µ→u); every cue must start at a word boundary, ``whole`` cues must also end at one (short tokens like
"ekg" or "ct").
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

MIN_SCORE = 3  # weakest guess that is acted on
MIN_LEAD = 2  # how far the best kind must be ahead of the runner-up
MAX_CHARS = 30_000  # the first pages say what a document is
MAX_CUES = 4  # cues returned for display

_TRANSLATE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "µ": "u", "μ": "u"})


@dataclass(frozen=True)
class KindGuess:
    kind: str
    cues: tuple[str, ...]  # display labels, strongest first
    score: int


@dataclass(frozen=True)
class _Cue:
    label: str
    regex: re.Pattern[str]
    weight: int
    group: str | None


def _cue(
    label: str, pattern: str | None = None, weight: int = 1, *, whole: bool = False, group: str | None = None
) -> _Cue:
    body = pattern if pattern is not None else re.escape(normalize(label))
    end = r"(?![a-z0-9])" if whole else ""
    return _Cue(label, re.compile(rf"(?<![a-z0-9])(?:{body}){end}"), weight, group)


def normalize(text: str) -> str:
    """Lower case, umlauts spelled out, words hyphenated across lines joined, whitespace collapsed."""
    folded = text.casefold().translate(_TRANSLATE)  # casefold turns ß into ss
    folded = re.sub(r"([a-z])-\s*\n\s*([a-z])", r"\1\2", folded)
    return re.sub(r"\s+", " ", folded)


# A group adds at most its cap, however many of its cues match (many analytes do not outweigh a salutation).
GROUP_CAP = {"analyte": 4, "unit": 1, "vaccine": 2, "money": 2}

CUES: dict[str, list[_Cue]] = {
    "lab_report": [
        _cue("Laborbefund", weight=3),
        _cue("Kumulativbefund", weight=3),
        _cue("Laboratoriumsmedizin", weight=3),
        _cue("Referenzbereich", weight=3),
        _cue("Normbereich", weight=2),
        _cue("Referenzwert", weight=2),
        _cue("Probenentnahme", r"proben(?:ent)?nahme|probeneingang|abnahmezeit", 2),
        _cue("Blutbild", r"(?:differential|klein|gross)?blutbild", 2),
        *(
            _cue(label, pattern, whole=whole, group="analyte")
            for label, pattern, whole in [
                ("Leukozyten", "leukozyten", False),
                ("Erythrozyten", "erythrozyten", False),
                ("Thrombozyten", "thrombozyten", False),
                ("Hämoglobin", "haemoglobin|hamoglobin", False),
                ("Hämatokrit", "haematokrit|hamatokrit", False),
                ("Kreatinin", "kreatinin|creatinin", False),
                ("Harnstoff", "harnstoff", False),
                ("Harnsäure", "harnsaeure", False),
                ("Glukose", "glukose|glucose", False),
                ("HbA1c", "hba1c", True),
                ("Cholesterin", "cholesterin", False),
                ("Triglyceride", "triglycerid", False),
                ("TSH", "tsh", True),
                ("CRP", "crp", True),
                ("Ferritin", "ferritin", False),
                ("Kalium", "kalium", True),
                ("Natrium", "natrium", True),
                ("GOT/GPT", "got|gpt|asat|alat", True),
                ("Gamma-GT", "gamma-?gt|ggt", True),
                ("Bilirubin", "bilirubin", False),
                ("eGFR", "e?gfr", True),
                ("Vitamin B12", r"vitamin b ?12", True),
                ("INR", "inr", True),
            ]
        ),
        _cue("mg/dl", r"mg/dl|mmol/l|umol/l|g/dl|tsd/ul|mio/ul|u/l", group="unit"),
    ],
    "letter": [
        _cue("Sehr geehrte Kollegin/Kollege", r"(?:sehr geehrte[rs]?|liebe[rs]?) (?:frau |herr )?(?:dr\.? )?kolleg", 4),
        _cue("Arztbrief", weight=3),
        _cue("Entlassungsbericht", r"entlass(?:ungs)?(?:bericht|brief)", 3),
        _cue("Epikrise", weight=3),
        _cue("Konsiliarbericht", weight=3),
        _cue("Arztbericht", weight=2),
        _cue("Diagnosen", r"diagnosen?:", 1),
        _cue("Anamnese", weight=1),
        _cue("Procedere", r"procedere|prozedere", 1),
        _cue("Therapieempfehlung", r"therapie(?:empfehlung|vorschlag)", 1),
        _cue("Mit freundlichen Grüßen", r"mit (?:freundlichen|kollegialen) gruessen", 1),
        _cue("Befundbericht", weight=1),
    ],
    "imaging_report": [
        _cue("MRT", "mrt|mri", 3, whole=True),
        _cue("Magnetresonanztomographie", r"magnetresonanz|kernspin", 3),
        _cue("Computertomographie", r"computertomogra(?:ph|f)ie", 3),
        _cue("CT", "ct", 2, whole=True),
        _cue("Röntgen", "roentgen|rontgen", 3),
        _cue("Mammographie", r"mammogra(?:ph|f)ie", 3),
        _cue("Szintigraphie", r"szintigra(?:ph|f)ie", 3),
        _cue("Radiologischer Befund", r"radiologische[rn]? befund", 3),
        _cue("Radiologie", "radiolog", 2),
        _cue("Sonographie", r"sonogra(?:ph|f)ie", 2),
        _cue("Ultraschall", "ultraschall", 2),
        _cue("Kontrastmittel", weight=1),
        _cue("Sequenzen", weight=1),
        _cue("Tesla", "tesla", 1, whole=True),
        _cue("in zwei Ebenen", r"in (?:zwei|2) ebenen", 1),
    ],
    "examination_report": [
        _cue("Hörtest", r"hoertest|ohrentest|hoerpruefung|hoerscreening", 3),
        _cue("Audiogramm", r"(?:ton)?audiogramm|audiometrie", 3),
        _cue("Tympanometrie", r"tympanogramm|tympanometrie", 3),
        _cue("Luftleitung/Knochenleitung", r"luftleitung|knochenleitung", 2),
        _cue("dB HL", r"db ?hl", 2, whole=True),
        _cue("Sehtest", r"sehtest|sehpruefung", 3),
        _cue("Visus", "visus|sehschaerfe", 2),
        _cue("Gesichtsfeld", r"gesichtsfeld|perimetrie", 2),
        _cue("Augeninnendruck", r"augeninnendruck|tonometrie", 2),
        _cue("Lungenfunktion", r"lungenfunktion|spirometrie|bodyplethysmogra(?:ph|f)ie", 3),
        _cue("FEV1", r"fev ?1|vitalkapazitaet|tiffeneau", 2, whole=True),
        _cue("EKG", r"(?:belastungs-?|langzeit-?|ruhe-?)?ekg|elektrokardiogramm", 3, whole=True),
        _cue("Ergometrie", r"(?:fahrrad)?ergometrie", 3),
        _cue("Langzeit-Blutdruck", r"langzeit-?blutdruck|24-?h-?blutdruck|abdm", 3),
        _cue("Schlaflabor", r"schlaflabor|polysomnogra(?:ph|f)ie|polygra(?:ph|f)ie", 3),
        _cue("EEG", "eeg|emg|nlg", 3, whole=True),
        _cue("Nervenleitgeschwindigkeit", weight=3),
        _cue("Allergietest", r"allergietest|pricktest|prick-test|epikutantest", 3),
        _cue("Hautkrebs-Screening", r"hautkrebs-?screening|dermatoskopie", 3),
        _cue("Endoskopie", r"gastroskopie|koloskopie|endoskopie|darmspiegelung|magenspiegelung", 3),
        _cue("Untersuchungsbefund", weight=2),
        _cue("Vorsorgeuntersuchung", r"vorsorgeuntersuchung|check-?up|gesundheitsuntersuchung", 2),
        _cue("Funktionsdiagnostik", "funktions(?:diagnostik|pruefung|test)", 2),
    ],
    "vaccination_record": [
        _cue("Impfpass", r"impfpass|impfausweis|impfbuch", 4),
        _cue("Impfbescheinigung", r"impf(?:bescheinigung|zertifikat|nachweis)", 3),
        _cue("Impfstoff", weight=2),
        _cue("Impfung gegen", r"impfung(?:en)? gegen", 2),
        _cue("Chargen-Nr.", r"chargen|ch\.-?b\.", 1),
        *(
            _cue(label, group="vaccine")
            for label in ("Tetanus", "Diphtherie", "Pertussis", "Masern", "FSME", "Poliomyelitis")
        ),
    ],
    "prescription": [
        _cue("Kassenrezept", r"kassenrezept|privatrezept|e-rezept|arzneiverordnungsblatt", 3),
        _cue("Muster 16", r"muster 16", 3, whole=True),
        _cue("Rezept", "rezept", 2, whole=True),
        _cue("aut idem", "aut idem", 2),
        _cue("Rp.", r"rp\.", 2),
        _cue("Gebühr frei", r"gebuehr (?:frei|pfl)", 2),
        _cue("Verordnung", weight=1),
    ],
    "medication_plan": [
        _cue("Medikationsplan", weight=4),
        _cue("Dauermedikation", weight=2),
        _cue("Bedarfsmedikation", weight=2),
        _cue("Wirkstoff", weight=1),
        _cue("morgens mittags abends", r"mor-?\s?(?:gens)? mit-?\s?(?:tags)? abends", 1),
    ],
    "allergy_pass": [
        _cue("Allergiepass", r"allergie-?pass|allergieausweis|anaphylaxie-?pass", 4),
        _cue("Allergene", weight=1),
        _cue("Unverträglichkeit", r"unvertraeglichkeit", 1),
    ],
    "sick_note": [
        _cue("Arbeitsunfähigkeitsbescheinigung", r"arbeitsunfaehigkeitsbescheinigung|au-bescheinigung", 4),
        _cue("arbeitsunfähig seit", r"(?:voraussichtlich )?arbeitsunfaehig (?:seit|bis)", 3),
        _cue("Krankschreibung", weight=3),
        _cue("Erstbescheinigung", r"erstbescheinigung|folgebescheinigung", 2),
    ],
    "invoice": [
        _cue("Rechnungsnummer", r"rechnungs-?(?:nummer|nr)", 3),
        _cue("Rechnungsbetrag", weight=3),
        _cue("Liquidation", r"(?:privat)?liquidation", 3),
        _cue("GOÄ", "goae|goa|goz", 3, whole=True),
        _cue("Rechnung", "rechnung", 2, whole=True),
        _cue("Gesamtbetrag", r"gesamtbetrag|endbetrag", 2),
        _cue("IBAN", "iban|zahlbar|mwst|mehrwertsteuer", 1, whole=True, group="money"),
        _cue("Betrag", r"betrag|honorar", 1, whole=True, group="money"),
    ],
}


def _score(text: str, cues: Iterable[_Cue]) -> tuple[int, list[_Cue]]:
    hits = [cue for cue in cues if cue.regex.search(text)]
    total, used = 0, dict.fromkeys(GROUP_CAP, 0)
    for cue in hits:
        if cue.group is None:
            total += cue.weight
        else:
            add = min(cue.weight, GROUP_CAP[cue.group] - used[cue.group])
            used[cue.group] += add
            total += add
    return total, sorted(hits, key=lambda c: -c.weight)


def guess_kind(text: str, title: str = "", filename: str = "") -> KindGuess | None:
    """Best kind for this text, or ``None`` when nothing is clearly ahead (then nothing changes)."""
    stem = re.sub(r"\.[a-z0-9]{2,5}$", "", filename.casefold())
    combined = normalize(f"{title}\n{re.sub(r'[_]+', ' ', stem)}\n{text[:MAX_CHARS]}")
    scored = sorted(((*_score(combined, cues), kind) for kind, cues in CUES.items()), key=lambda s: -s[0])
    (best, hits, kind), runner_up = scored[0], scored[1][0]
    if best < MIN_SCORE or best - runner_up < MIN_LEAD:
        return None
    labels = list(dict.fromkeys(cue.label for cue in hits))
    return KindGuess(kind=kind, cues=tuple(labels[:MAX_CUES]), score=best)
