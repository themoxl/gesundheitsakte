"""Shared, language-independent identifiers for body areas and organ systems."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

Side = Literal["left", "right", "bilateral"]


@dataclass(frozen=True)
class Assignment:
    area: str | None
    side: Side | None = None
    system: str | None = None


@dataclass(frozen=True)
class BodyGroup:
    id: str
    label_de: str
    label_en: str


@dataclass(frozen=True)
class BodyArea:
    id: str
    region: str
    system: str | None
    label_de: str
    label_en: str
    sided: bool = False
    # one of a pair ("Knie" stays, "Ohren" -> "Ohr"): shown together with a side ("Ohr · links")
    label_one_de: str | None = None
    label_one_en: str | None = None


REGIONS = (
    BodyGroup("head_neck", "Kopf & Hals", "Head & neck"),
    BodyGroup("chest", "Brustkorb", "Chest"),
    BodyGroup("abdomen_pelvis", "Bauch & Becken", "Abdomen & pelvis"),
    BodyGroup("back_spine", "Rücken & Wirbelsäule", "Back & spine"),
    BodyGroup("upper_limb", "Arme & Hände", "Arms & hands"),
    BodyGroup("lower_limb", "Beine & Füße", "Legs & feet"),
    BodyGroup("whole_body", "Ganzkörper", "Whole body"),
)

SYSTEMS = (
    BodyGroup("cardiovascular", "Herz & Gefäße", "Heart & circulatory system"),
    BodyGroup("respiratory", "Atmung", "Respiratory system"),
    BodyGroup("digestive", "Verdauung", "Digestive system"),
    BodyGroup("urinary", "Nieren & Harnwege", "Kidneys & urinary system"),
    BodyGroup("reproductive", "Fortpflanzungsorgane", "Reproductive system"),
    BodyGroup("endocrine", "Hormone & Stoffwechsel", "Hormones & metabolism"),
    BodyGroup("nervous", "Nervensystem", "Nervous system"),
    BodyGroup("sensory", "Sinnesorgane", "Sense organs"),
    BodyGroup("musculoskeletal", "Knochen, Muskeln & Gelenke", "Bones, muscles & joints"),
    BodyGroup("skin", "Haut", "Skin"),
    BodyGroup("blood", "Blut", "Blood"),
    BodyGroup("immune", "Immunsystem", "Immune system"),
    BodyGroup("mental", "Psyche", "Mental health"),
    BodyGroup("pregnancy", "Schwangerschaft & Geburt", "Pregnancy & birth"),
)

_SIDED_REGIONS = {"upper_limb", "lower_limb"}

_BODY_AREAS = (
    *(
        BodyArea(group.id, group.id, None, group.label_de, group.label_en, group.id in _SIDED_REGIONS)
        for group in REGIONS
    ),
    BodyArea("head", "head_neck", None, "Kopf", "Head"),
    BodyArea("brain", "head_neck", "nervous", "Gehirn", "Brain"),
    BodyArea("eye", "head_neck", "sensory", "Augen", "Eyes", True),
    BodyArea("ear", "head_neck", "sensory", "Ohren", "Ears", True),
    BodyArea("nose_sinuses", "head_neck", "respiratory", "Nase & Nebenhöhlen", "Nose & sinuses"),
    BodyArea("mouth_teeth", "head_neck", None, "Mund, Zähne & Kiefer", "Mouth, teeth & jaw"),
    BodyArea("throat_larynx", "head_neck", None, "Rachen & Kehlkopf", "Throat & larynx"),
    BodyArea("neck", "head_neck", None, "Hals", "Neck"),
    BodyArea("thyroid", "head_neck", "endocrine", "Schilddrüse", "Thyroid"),
    BodyArea("heart", "chest", "cardiovascular", "Herz", "Heart"),
    BodyArea("lungs", "chest", "respiratory", "Lunge", "Lungs", True),
    BodyArea("breast", "chest", None, "Brust", "Breast", True),
    BodyArea("ribs", "chest", "musculoskeletal", "Rippen", "Ribs", True),
    BodyArea("abdomen", "abdomen_pelvis", None, "Bauch", "Abdomen"),
    BodyArea("pelvis", "abdomen_pelvis", None, "Becken", "Pelvis"),
    BodyArea("stomach", "abdomen_pelvis", "digestive", "Magen", "Stomach"),
    BodyArea("bowel", "abdomen_pelvis", "digestive", "Darm", "Bowel"),
    BodyArea("liver", "abdomen_pelvis", "digestive", "Leber", "Liver"),
    BodyArea("gallbladder", "abdomen_pelvis", "digestive", "Galle & Gallenwege", "Gallbladder & bile ducts"),
    BodyArea("pancreas", "abdomen_pelvis", None, "Bauchspeicheldrüse", "Pancreas"),
    BodyArea("spleen", "abdomen_pelvis", None, "Milz", "Spleen"),
    BodyArea("kidney", "abdomen_pelvis", "urinary", "Nieren", "Kidneys", True),
    BodyArea("bladder", "abdomen_pelvis", "urinary", "Harnblase", "Bladder"),
    BodyArea("reproductive_organs", "abdomen_pelvis", "reproductive", "Geschlechtsorgane", "Reproductive organs"),
    BodyArea("cervical_spine", "back_spine", "musculoskeletal", "Halswirbelsäule", "Cervical spine"),
    BodyArea("thoracic_spine", "back_spine", "musculoskeletal", "Brustwirbelsäule", "Thoracic spine"),
    BodyArea("lumbar_spine", "back_spine", "musculoskeletal", "Lendenwirbelsäule", "Lumbar spine"),
    BodyArea("sacrum", "back_spine", "musculoskeletal", "Kreuzbein & Steißbein", "Sacrum & coccyx"),
    BodyArea("shoulder", "upper_limb", "musculoskeletal", "Schultern", "Shoulders", True),
    BodyArea("arm", "upper_limb", None, "Arme", "Arms", True),
    BodyArea("elbow", "upper_limb", "musculoskeletal", "Ellenbogen", "Elbows", True),
    BodyArea("wrist", "upper_limb", "musculoskeletal", "Handgelenke", "Wrists", True),
    BodyArea("hand", "upper_limb", None, "Hände", "Hands", True),
    BodyArea("hip", "lower_limb", "musculoskeletal", "Hüften", "Hips", True),
    BodyArea("leg", "lower_limb", None, "Beine", "Legs", True),
    BodyArea("knee", "lower_limb", "musculoskeletal", "Knie", "Knees", True),
    BodyArea("ankle", "lower_limb", "musculoskeletal", "Sprunggelenke", "Ankles", True),
    BodyArea("foot", "lower_limb", None, "Füße", "Feet", True),
)

_ONE_OF_A_PAIR = {
    "upper_limb": ("Arm & Hand", "Arm & hand"),
    "lower_limb": ("Bein & Fuß", "Leg & foot"),
    "eye": ("Auge", "Eye"),
    "ear": ("Ohr", "Ear"),
    "lungs": ("Lungenflügel", "Lung"),
    "kidney": ("Niere", "Kidney"),
    "shoulder": ("Schulter", "Shoulder"),
    "arm": ("Arm", "Arm"),
    "knee": ("Knie", "Knee"),
    "elbow": ("Ellenbogen", "Elbow"),
    "wrist": ("Handgelenk", "Wrist"),
    "hand": ("Hand", "Hand"),
    "hip": ("Hüfte", "Hip"),
    "leg": ("Bein", "Leg"),
    "ankle": ("Sprunggelenk", "Ankle"),
    "foot": ("Fuß", "Foot"),
}
BODY_AREAS = tuple(
    replace(area, label_one_de=_ONE_OF_A_PAIR[area.id][0], label_one_en=_ONE_OF_A_PAIR[area.id][1])
    if area.id in _ONE_OF_A_PAIR
    else area
    for area in _BODY_AREAS
)
AREA_BY_ID = {area.id: area for area in BODY_AREAS}


def area_assignment(area_id: str, system: str | None = None) -> Assignment:
    """The catalogue area with its own body system (or an explicit one), without a side."""
    return Assignment(area_id, None, system or AREA_BY_ID[area_id].system)


@dataclass(frozen=True)
class AreaGroup:
    """Several areas that people look up together. A group is a filter, never an assignment."""

    id: str
    region: str
    label_de: str
    label_en: str
    members: tuple[str, ...]


AREA_GROUPS = (
    AreaGroup(
        "ent", "head_neck", "HNO: Hals, Nase, Ohren", "ENT: ear, nose, throat", ("ear", "nose_sinuses", "throat_larynx")
    ),
)
GROUP_BY_ID = {group.id: group for group in AREA_GROUPS}
REGION_BY_ID = {group.id: group for group in REGIONS}
SYSTEM_BY_ID = {group.id: group for group in SYSTEMS}
