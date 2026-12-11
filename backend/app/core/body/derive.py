"""Conservative anatomy suggestions from existing, structured source fields."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from .catalog import AREA_BY_ID, REGION_BY_ID, Assignment, Side


def _area(area_id: str, side: Side | None = None, system: str | None = None) -> Assignment:
    area = AREA_BY_ID[area_id]
    return Assignment(area.id, side if area.sided else None, system or area.system)


def _with_side(assignment: Assignment, side: Side | None) -> Assignment:
    sided = assignment.area is not None and AREA_BY_ID[assignment.area].sided
    return replace(assignment, side=side if sided else None)


_ICD_CODE = re.compile(r"([A-Z])\s?([0-9]{2})(?:\.?[0-9]{1,2})?[+*!†‡]?(?:\s*([GVAZRLB](?:\s*[GVAZRLB])*))?")
_ICD_SIDES: dict[str, Side] = {"L": "left", "R": "right", "B": "bilateral"}
_MUSCULOSKELETAL = "musculoskeletal"

# Only selected families are mapped; the first matching range wins. A family with broad or varying anatomy is
# assigned to its system alone, an injury block that spans several areas to its whole region.
_ICD_FAMILIES = {
    "A": ((0, 9, Assignment(None, system="digestive")),),  # infectious intestinal diseases
    # Malignant neoplasms are classified by site (C00-C96).
    "C": (
        (0, 8, _area("mouth_teeth")),
        (9, 14, _area("throat_larynx")),
        (16, 16, _area("stomach")),
        (17, 21, _area("bowel")),
        (22, 22, _area("liver")),
        (23, 24, _area("gallbladder")),
        (25, 25, _area("pancreas")),
        (15, 26, Assignment(None, system="digestive")),
        (30, 30, _area("head_neck")),
        (31, 31, _area("nose_sinuses")),
        (32, 32, _area("throat_larynx")),
        (33, 34, _area("lungs")),
        (37, 38, _area("chest")),
        (40, 41, Assignment(None, system=_MUSCULOSKELETAL)),
        (43, 44, Assignment(None, system="skin")),
        (50, 50, _area("breast")),
        (51, 63, _area("reproductive_organs")),
        (64, 66, _area("kidney")),
        (67, 67, _area("bladder")),
        (68, 68, Assignment(None, system="urinary")),
        (69, 69, _area("eye")),
        (70, 71, _area("brain")),
        (72, 72, Assignment(None, system="nervous")),
        (73, 73, _area("thyroid")),
        (74, 75, Assignment(None, system="endocrine")),
        (81, 96, Assignment(None, system="blood")),
    ),
    "D": ((50, 77, Assignment(None, system="blood")), (80, 89, Assignment(None, system="immune"))),
    "E": ((0, 7, _area("thyroid")), (0, 90, Assignment(None, system="endocrine"))),
    "F": ((0, 99, Assignment(None, system="mental")),),
    "G": ((0, 99, Assignment(None, system="nervous")),),
    "H": ((0, 59, _area("eye")), (60, 95, _area("ear"))),
    "I": (
        (20, 25, _area("heart")),
        (30, 52, _area("heart")),
        (60, 69, _area("brain", system="cardiovascular")),  # stroke and other cerebrovascular diseases
        (0, 99, Assignment(None, system="cardiovascular")),
    ),
    "J": ((30, 34, _area("nose_sinuses")), (0, 99, Assignment(None, system="respiratory"))),
    "K": (
        (0, 14, _area("mouth_teeth")),
        (70, 77, _area("liver")),
        (80, 83, _area("gallbladder")),
        (85, 86, _area("pancreas")),
        (0, 93, Assignment(None, system="digestive")),
    ),
    "L": ((0, 99, Assignment(None, system="skin")),),
    "M": (
        (16, 16, _area("hip")),
        (17, 17, _area("knee")),
        (18, 18, _area("hand", system=_MUSCULOSKELETAL)),
        (22, 23, _area("knee")),
        (50, 50, _area("cervical_spine")),
        (40, 54, _area("back_spine", system=_MUSCULOSKELETAL)),
        (75, 75, _area("shoulder")),
        (0, 99, Assignment(None, system=_MUSCULOSKELETAL)),
    ),
    "N": (
        (0, 12, _area("kidney")),
        (14, 19, _area("kidney")),
        (30, 33, _area("bladder")),
        (0, 39, Assignment(None, system="urinary")),
        (40, 51, _area("reproductive_organs")),
        (60, 64, _area("breast")),
        (70, 98, _area("reproductive_organs")),
    ),
    "O": ((0, 99, Assignment(None, system="pregnancy")),),
    # Symptoms: only the blocks that name one system or area.
    "R": (
        (0, 1, _area("heart")),
        (5, 6, Assignment(None, system="respiratory")),
        (10, 10, _area("abdomen", system="digestive")),
        (11, 19, Assignment(None, system="digestive")),
        (20, 23, Assignment(None, system="skin")),
        (30, 39, Assignment(None, system="urinary")),
        (51, 51, _area("head")),
    ),
    "T": ((78, 78, Assignment(None, system="immune")),),  # allergy, not elsewhere classified
    "U": ((7, 7, Assignment(None, system="respiratory")),),  # COVID-19
    "Z": ((32, 39, Assignment(None, system="pregnancy")),),  # supervision of pregnancy, delivery, postpartum care
    # Injuries are classified by body region (S00-S99).
    "S": (
        (5, 5, _area("eye")),
        (6, 6, _area("brain")),
        (0, 9, _area("head")),
        (10, 19, _area("neck")),
        (20, 29, _area("chest")),
        (30, 39, _area("abdomen_pelvis")),
        (43, 43, _area("shoulder")),
        (53, 53, _area("elbow")),
        (40, 69, _area("upper_limb")),
        (73, 73, _area("hip")),
        (83, 83, _area("knee")),
        (92, 92, _area("foot")),
        (70, 99, _area("lower_limb")),
    ),
}


def _derive_icd10_code(printed_code: str) -> tuple[Assignment, ...]:
    match = _ICD_CODE.fullmatch(printed_code.strip().upper())
    if match is None:
        return ()
    chapter, digits, qualifiers = match.groups()
    category = int(digits)
    for lower, upper, assignment in _ICD_FAMILIES.get(chapter, ()):
        if lower <= category <= upper:
            sides: set[Side] = {_ICD_SIDES[letter] for letter in qualifiers or "" if letter in _ICD_SIDES}
            return (_with_side(assignment, next(iter(sides)) if len(sides) == 1 else None),)
    return ()


def derive_icd10(printed_code: str | None) -> tuple[Assignment, ...]:
    """Use printed ICD-10(-GM) codes, separated by comma or semicolon, with their explicit laterality qualifiers."""
    codes = re.split(r"[,;]", printed_code or "")
    return tuple(dict.fromkeys(part for code in codes for part in _derive_icd10_code(code)))


def _fold(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))


_DICOM_AREA_CODES = {
    "head_neck": "headneck",
    "head": "head skull face",
    "brain": "brain",
    "eye": "eye orbit orbits",
    "ear": "ear ears temporalbone iac",
    "nose_sinuses": "nose sinus sinuses paranasalsinus",
    "mouth_teeth": "jaw mandible maxilla mouth teeth",
    "throat_larynx": "throat larynx pharynx",
    "neck": "neck",
    "thyroid": "thyroid",
    "chest": "chest thorax",
    "heart": "heart cardiac",
    "lungs": "lung lungs",
    "breast": "breast",
    "ribs": "rib ribs",
    "abdomen_pelvis": "abdomenpelvis abdominopelvis",
    "abdomen": "abdomen",
    "pelvis": "pelvis",
    "stomach": "stomach",
    "bowel": "bowel colon",
    "liver": "liver",
    "gallbladder": "gallbladder bileduct",
    "pancreas": "pancreas",
    "spleen": "spleen",
    "kidney": "kidney kidneys",
    "bladder": "bladder",
    "reproductive_organs": "prostate uterus testis",
    "back_spine": "back spine",
    "cervical_spine": "cspine cervicalspine",
    "thoracic_spine": "tspine thoracicspine",
    "lumbar_spine": "lspine lumbarspine lsspinal lumbosacralspine",
    "sacrum": "sacrum coccyx",
    "upper_limb": "upperlimb upperextremity",
    "shoulder": "shoulder clavicle scapula",
    "arm": "arm upperarm forearm humerus radius ulna",
    "elbow": "elbow",
    "wrist": "wrist",
    "hand": "hand finger thumb",
    "lower_limb": "lowerlimb lowerextremity",
    "hip": "hip",
    "leg": "leg thigh lowerleg femur tibia fibula",
    "knee": "knee patella",
    "ankle": "ankle",
    "foot": "foot feet toe calcaneus",
    "whole_body": "wholebody totalbody ganzkorper ganzkoerper",
}
_DICOM_ASSIGNMENTS: dict[str, tuple[Assignment, ...]] = {
    token: (_area(area_id),) for area_id, tokens in _DICOM_AREA_CODES.items() for token in tokens.split()
}
_DICOM_ASSIGNMENTS["chestabdomen"] = (_area("chest"), _area("abdomen"))
_DICOM_ASSIGNMENTS["chestabdomenpelvis"] = (_area("chest"), _area("abdomen_pelvis"))
_DICOM_SIDES: dict[str, Side] = {"left": "left", "right": "right", "bilateral": "bilateral"}


def derive_dicom(body_part: str | None) -> tuple[Assignment, ...]:
    """Map DICOM BodyPartExamined of a series: standard terms first, then the wording of body regions."""
    if not body_part:
        return ()
    text = _fold(body_part).strip()
    assignments = _DICOM_ASSIGNMENTS.get(re.sub(r"[^a-z0-9]", "", text), ())
    if assignments:
        return assignments
    tokens = re.split(r"[\s_-]+", text)
    side: Side | None = None
    if len(tokens) > 1 and tokens[0] in _DICOM_SIDES:
        side, tokens = _DICOM_SIDES[tokens[0]], tokens[1:]
    elif len(tokens) > 1 and tokens[-1] in _DICOM_SIDES:
        side, tokens = _DICOM_SIDES[tokens[-1]], tokens[:-1]
    if side is not None:
        assignments = tuple(_with_side(a, side) for a in _DICOM_ASSIGNMENTS.get("".join(tokens), ()))
    # Scanners are often configured with local wording ("KNIE RE", "LWS") instead of the standard terms.
    return assignments or derive_body_region(body_part)


_REGION_ALIASES = {
    "head_neck": "kopf hals|head neck",
    "head": "kopf|schadel|schaedel|schadelbasis|kopfschmerz|kopfschmerzen|migrane|migraene|head|skull",
    "brain": "gehirn|hirn|brain",
    "eye": "auge|augen|orbita|augenhohle|augenarzt|augeninnendruck|brille|visus|sehscharfe|sehschaerfe|sehstarke"
    "|sehstaerke|eye|eyes|orbits",
    "ear": "ohr|ohren|innenohr|mittelohr|aussenohr|gehorgang|gehoergang|felsenbein|trommelfell|gehor|gehoer"
    "|ohrenschmerzen|mittelohrentzundung|mittelohrentzuendung|tinnitus|horsturz|hoersturz|horgerat|hoergeraet"
    "|horgerate|hoergeraete|ear|ears",
    "nose_sinuses": "nase|nasennebenhohlen|nasennebenhoehlen|nebenhohlen|nnh|nasenhaupthohle|nasenscheidewand"
    "|nose|sinuses",
    "mouth_teeth": "mund|mundhohle|zahne|zaehne|zahn|kiefer|oberkiefer|unterkiefer|kiefergelenk|zahnarzt"
    "|zahnreinigung|zahnersatz|zahnfleisch|zahnstein|zahnspange|karies|mouth|teeth|jaw",
    "throat_larynx": "rachen|kehlkopf|halsschmerzen|mandeln|mandelentzundung|mandelentzuendung|larynx|pharynx|throat",
    "neck": "hals|nacken|halsweichteile|neck",
    "thyroid": "schilddruse|schilddruese|thyroid",
    "chest": "brust|brustkorb|thorax|chest",
    "heart": "herz|herzens|koronararterien|herzkranzgefasse|herzkranzgefaesse|heart",
    "lungs": "lunge|lungen|lungenflugel|lung|lungs",
    "breast": "brustdruse|brustdruese|mamma|mammae|bruste|brueste|breast|breasts",
    "ribs": "rippe|rippen|rib|ribs",
    "abdomen_pelvis": "bauch becken|abdomen pelvis",
    "abdomen": "bauch|oberbauch|unterbauch|abdomen|abdominal",
    "pelvis": "becken|pelvis",
    "stomach": "magen|stomach",
    "bowel": "darm|dunndarm|duenndarm|dickdarm|enddarm|rektum|colon|bowel",
    "liver": "leber|liver",
    "gallbladder": "galle|gallenblase|gallenweg|gallenwege|gallbladder|bile duct|bile ducts",
    "pancreas": "bauchspeicheldruse|bauchspeicheldruese|pankreas|pancreas",
    "spleen": "milz|spleen",
    "kidney": "niere|nieren|kidney|kidneys",
    "bladder": "harnblase|bladder",
    "reproductive_organs": "geschlechtsorgane|prostata|uterus|gebarmutter|hoden|eierstock|eierstocke|prostate",
    "back_spine": "rucken|ruecken|wirbelsaule|wirbelsaeule|spine|back",
    "cervical_spine": "halswirbelsaule|halswirbelsaeule|hws|cervical spine",
    "thoracic_spine": "brustwirbelsaule|brustwirbelsaeule|bws|thoracic spine",
    "lumbar_spine": "lendenwirbelsaule|lendenwirbelsaeule|lws|lumbar spine",
    "sacrum": "kreuzbein|steissbein|sacrum|coccyx",
    "upper_limb": "obere extremitat|obere extremitaten|upper limb|upper extremity|upper limbs",
    "shoulder": "schulter|schultern|schultergelenk|shoulder|shoulders",
    "arm": "arm|arme|armen|oberarm|oberarme|unterarm|unterarme|arms|upper arm|forearm",
    "elbow": "ellenbogen|ellbogen|ellenbogengelenk|elbow|elbows",
    "wrist": "handgelenk|handgelenke|handwurzel|wrist|wrists",
    "hand": "hand|hande|haende|finger|daumen|hands|thumb",
    "lower_limb": "untere extremitat|untere extremitaten|lower limb|lower extremity|lower limbs",
    "hip": "hufte|huften|huefte|huftgelenk|hip|hips",
    "leg": "bein|beine|beinen|oberschenkel|unterschenkel|wade|leg|legs|thigh",
    "knee": "knie|knien|kniegelenk|knee|knees",
    "ankle": "sprunggelenk|sprunggelenke|knochel|knoechel|ankle|ankles",
    "foot": "fuss|fusse|fuessen|fuesse|fussen|vorfuss|mittelfuss|ruckfuss|rueckfuss|fusswurzel|zehe|zehen|ferse"
    "|foot|feet|toe",
    "whole_body": "ganzkorper|ganzkoerper|gesamtkoerper|gesamtkorper|whole body|total body|full body",
}
_SYSTEM_ALIASES = {
    "cardiovascular": "gefasse|gefaesse|gefassen|arterien|venen|halsgefasse|halsgefaesse|karotiden|carotiden"
    "|blutdruck|blutdruckmessung|langzeitblutdruck|langzeitblutdruckmessung|vascular|vessels",
    "respiratory": "erkaltung|erkaeltung|grippe|grippaler infekt|bronchitis|husten|schnupfen|atemwege|atemwegsinfekt",
    "digestive": "ubelkeit|uebelkeit|erbrechen|durchfall|verdauung",
    "nervous": "nervensystem|nervous system",
    "skin": "haut|ausschlag|hautausschlag|hautkrebsscreening|hautscreening|hautkrebsvorsorge|muttermal|muttermale|skin",
    "blood": "blutbild|blutabnahme|blutentnahme|blutuntersuchung|blutwerte",
    "musculoskeletal": "chiropraktik|chiropraktiker|chirotherapie|osteopathie|physiotherapie|krankengymnastik"
    "|manuelle therapie",
    "pregnancy": "mutterpass|geburt|entbindung|kaiserschnitt|wochenbett|pregnancy",
    "mental": "depression|angststorung|angststoerung",
}
# Words whose system differs from the default of their area.
_SPECIAL_ALIASES = {
    _area("brain", system="cardiovascular"): "schlaganfall|hirninfarkt|hirnblutung|apoplex",
    _area("back_spine", system=_MUSCULOSKELETAL): "bandscheibenvorfall|bandscheibe|bandscheiben|hexenschuss|ischias",
}
# Word stems with many compounds ("Schwangerschaftsvorsorge", "Psychotherapie").
_STEM_ASSIGNMENTS = {
    "schwanger": Assignment(None, system="pregnancy"),
    "psych": Assignment(None, system="mental"),
}
_STEM_WORD = re.compile(r"\b(" + "|".join(_STEM_ASSIGNMENTS) + r")[a-z]*")
# Leading parts of compounds that always name their organ ("Ohrentest", "Augenarzt", "Zahnröntgen"); each is a
# region word of its own. The bare "ohr" is no such part: "Ohrtropfen" is a medicine, not an examination.
_COMPOUND_STEMS = ("ohren", "augen", "zahn")
_COMPOUND_WORD = re.compile(r"\b(" + "|".join(_COMPOUND_STEMS) + r")[a-z]+")
# Examinations that name their organ only through the method ("Tonaudiogramm", "Koloskopie").
_EXAM_ALIASES = {
    "ear": "tonaudiogramm|audiogramm|audiometrie|tonaudiometrie|sprachaudiogramm|sprachaudiometrie|tympanometrie"
    "|tympanogramm|otoskopie|ohrmikroskopie|hortest|hoertest|teoae|dpoae|kalorik|kalorische prufung"
    "|kalorische pruefung|horprufung|hoerpruefung|horvermogen|hoervermoegen|horverlust|hoerverlust|horminderung"
    "|hoerminderung|horschwelle|hoerschwelle|horkurve|hoerkurve|schwerhorigkeit|schwerhoerigkeit|horscreening"
    "|hoerscreening|gleichgewichtstest|gleichgewichtsprufung|gleichgewichtspruefung",
    "nose_sinuses": "rhinoskopie|rhinomanometrie|nasenendoskopie",
    "throat_larynx": "laryngoskopie|kehlkopfspiegelung",
    "heart": "ekg|echokardiographie|echokardiografie|herzecho|herzultraschall|herzkatheter|koronarangiographie"
    "|koronarangiografie",
    "lungs": "spirometrie|lungenfunktion|lungenfunktionstest|lungenfunktionsprufung|lungenfunktionspruefung"
    "|bodyplethysmographie|bodyplethysmografie|bronchoskopie",
    "stomach": "gastroskopie|magenspiegelung",
    "bowel": "koloskopie|coloskopie|darmspiegelung|rektoskopie|sigmoidoskopie",
    "breast": "mammographie|mammografie|mammasonographie|mammasonografie",
    "brain": "eeg",
    "eye": "sehtest|funduskopie|perimetrie|augenhintergrund",
    "bladder": "zystoskopie|blasenspiegelung",
}
_TEXT_ASSIGNMENTS = {
    **{
        token: _area(area_id)
        for aliases in (_REGION_ALIASES, _EXAM_ALIASES)
        for area_id, tokens in aliases.items()
        for token in tokens.split("|")
    },
    **{
        token: Assignment(None, system=system)
        for system, tokens in _SYSTEM_ALIASES.items()
        for token in tokens.split("|")
    },
    **{token: assignment for assignment, tokens in _SPECIAL_ALIASES.items() for token in tokens.split("|")},
}
# The optional ending covers the genitive of titles ("MRT des Kniegelenks", "Sonographie des Kopfes").
_REGION_WORD = re.compile(r"\b(" + "|".join(sorted(_TEXT_ASSIGNMENTS, key=len, reverse=True)) + r")(?:e?s)?\b")
_LEFT_WORDS = ["links", "linke", "linker", "linkes", "linken", "linkem", "left"]
_RIGHT_WORDS = ["rechts", "rechte", "rechter", "rechtes", "rechten", "rechtem", "right"]
_BILATERAL_WORDS = [
    "beide",
    "beider",
    "beiden",
    "beides",
    "beidseits",
    "beidseitig",
    "beidseitige",
    "beidseitigen",
    "beidseitiger",
    "beidseitiges",
    "bilateral",
    "bilat",
    "bds",
]
_SIDE_WORDS: dict[str, Side] = {
    **dict.fromkeys(_LEFT_WORDS, "left"),
    **dict.fromkeys(_RIGHT_WORDS, "right"),
    **dict.fromkeys(_BILATERAL_WORDS, "bilateral"),
}
_SIDE_PAIR = re.compile(
    rf"\b(?:(?:{'|'.join(_LEFT_WORDS)})\s*(?:und|and|/)\s*(?:{'|'.join(_RIGHT_WORDS)})|"
    rf"(?:{'|'.join(_RIGHT_WORDS)})\s*(?:und|and|/)\s*(?:{'|'.join(_LEFT_WORDS)}))\b"
)
# "li."/"re." anywhere, the bare abbreviation only at the end of a clause ("Knie re").
_SIDE_ABBREVIATION = re.compile(r"\b(li|re)(?:\.(?=\s|[,;/+&()]|$)|(?=\s*(?:[,;/+&()]|$)))")
_SIDE_AFTER_COMMA = re.compile(rf",\s*({'|'.join(_SIDE_WORDS)})\b(?=\s*(?:[,;/+&]|$))")
_CLAUSE_BOUNDARY = re.compile(r"[;,/+&]|\b(?:und|and|sowie)\b")
_UNSURE_SIDE = re.compile(r"\b(?:oder|or|unklar|ggf|unknown)\b")
_BEFORE_AREA = re.compile(r"\b([a-z]+)\s+$")
_AFTER_AREA = re.compile(r"\s+([a-z]+)\b")


def _side_near_area(clause: str, match: re.Match[str]) -> Side | None:
    before = _BEFORE_AREA.search(clause, 0, match.start())
    after = _AFTER_AREA.match(clause, match.end())
    sides: set[Side] = {_SIDE_WORDS[word[1]] for word in (before, after) if word is not None and word[1] in _SIDE_WORDS}
    return next(iter(sides)) if len(sides) == 1 else None


def _prune(assignments: list[Assignment]) -> tuple[Assignment, ...]:
    """Drop what a more specific assignment already says: a bare system next to an area of that system, and a
    whole region next to one of its own areas ("Chiropraktik HWS", "Wirbelsäule LWS")."""
    unique = list(dict.fromkeys(assignments))
    systems = {item.system for item in unique if item.area is not None}
    regions = {AREA_BY_ID[item.area].region for item in unique if item.area and item.area not in REGION_BY_ID}
    return tuple(
        item
        for item in unique
        if not (item.area is None and item.system in systems)
        and not (item.area in REGION_BY_ID and item.area in regions)
    )


def derive_body_region(body_region: str | None) -> tuple[Assignment, ...]:
    """Match complete words in an existing body-region field, with explicit adjacent sides."""
    if not body_region:
        return ()
    text = _SIDE_ABBREVIATION.sub(lambda match: "links" if match[1] == "li" else "rechts", _fold(body_region))
    text = " ".join(re.sub(r"[^a-z0-9,;/+&]", " ", text).split())
    text = _SIDE_PAIR.sub(lambda match: "unklar" if "/" in match[0] else "beidseitig", text)
    # Keep a comma between a region and an explicit, otherwise stand-alone side with the region.
    text = _SIDE_AFTER_COMMA.sub(r" \1", text)
    assignments: list[Assignment] = []
    for clause in _CLAUSE_BOUNDARY.split(text):
        allow_side = _UNSURE_SIDE.search(clause) is None
        words = sorted([*_REGION_WORD.finditer(clause), *_COMPOUND_WORD.finditer(clause)], key=lambda m: m.start())
        for match in words:
            assignment = _TEXT_ASSIGNMENTS[match[1]]
            if assignment.area and AREA_BY_ID[assignment.area].sided and allow_side:
                assignment = _with_side(assignment, _side_near_area(clause, match))
            assignments.append(assignment)
        assignments.extend(_STEM_ASSIGNMENTS[match[1]] for match in _STEM_WORD.finditer(clause))
    return _prune(assignments)


def derive_ecg() -> tuple[Assignment, ...]:
    return (_area("heart"),)
