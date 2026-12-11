import pytest

from app.core.body.catalog import AREA_BY_ID, BODY_AREAS, REGION_BY_ID, SYSTEM_BY_ID, Assignment
from app.core.body.derive import derive_body_region, derive_dicom, derive_ecg, derive_icd10


def test_catalog_uses_valid_regions_and_systems() -> None:
    assert len(AREA_BY_ID) == len(BODY_AREAS)
    assert all(AREA_BY_ID[region].region == region for region in REGION_BY_ID)
    assert all(area.region in REGION_BY_ID for area in BODY_AREAS)
    assert all(area.system is None or area.system in SYSTEM_BY_ID for area in BODY_AREAS)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("H60.5 G L", (Assignment("ear", "left", "sensory"),)),
        ("h95.8 R", (Assignment("ear", "right", "sensory"),)),
        ("H65.9 B", (Assignment("ear", "bilateral", "sensory"),)),
        ("H65.9 L R", (Assignment("ear", system="sensory"),)),
        ("H10.0", (Assignment("eye", system="sensory"),)),
        ("I10.90 G", (Assignment(None, system="cardiovascular"),)),
        ("E1190 G", (Assignment(None, system="endocrine"),)),
        ("N20.1 G", (Assignment(None, system="urinary"),)),
        ("H60.5 N20.1", ()),
        ("Z00.0", ()),
    ],
)
def test_icd_does_not_infer_specific_regions_for_systemic_codes(code: str, expected: tuple[Assignment, ...]) -> None:
    assert derive_icd10(code) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        # injuries: a category with one joint maps to it, a mixed block to its whole region
        ("S83.2 R", (Assignment("knee", "right", "musculoskeletal"),)),
        ("S93.40 R", (Assignment("lower_limb", "right"),)),
        ("S52.5 L", (Assignment("upper_limb", "left"),)),
        ("S92.3", (Assignment("foot"),)),
        ("S06.0", (Assignment("brain", system="nervous"),)),
        ("S13.4", (Assignment("neck"),)),
        # joints and spine
        ("M17.1 L", (Assignment("knee", "left", "musculoskeletal"),)),
        ("M23.2 R", (Assignment("knee", "right", "musculoskeletal"),)),
        ("M75.1", (Assignment("shoulder", system="musculoskeletal"),)),
        ("M54.5", (Assignment("back_spine", system="musculoskeletal"),)),
        ("M50.1", (Assignment("cervical_spine", system="musculoskeletal"),)),
        ("M79.1", (Assignment(None, system="musculoskeletal"),)),
        ("E78.0", (Assignment(None, system="endocrine"),)),
        ("N40", (Assignment("reproductive_organs", system="reproductive"),)),
        # several codes in one field, qualifier without a space
        ("H65.1 G, H90.3", (Assignment("ear", system="sensory"),)),
        ("H65.1LG; M17.1 R", (Assignment("ear", "left", "sensory"), Assignment("knee", "right", "musculoskeletal"))),
    ],
)
def test_icd_maps_injuries_joints_and_code_lists(code: str, expected: tuple[Assignment, ...]) -> None:
    assert derive_icd10(code) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Ohren bds.", (Assignment("ear", "bilateral", "sensory"),)),
        ("Knie re", (Assignment("knee", "right", "musculoskeletal"),)),
        ("Knie Re-Evaluation", (Assignment("knee", system="musculoskeletal"),)),
        ("MRT des linken Kniegelenks", (Assignment("knee", "left", "musculoskeletal"),)),
        ("Sonographie des Abdomens", (Assignment("abdomen"),)),
        ("Tonaudiogramm", (Assignment("ear", system="sensory"),)),
        ("Koloskopie", (Assignment("bowel", system="digestive"),)),
        ("Belastungs-EKG", (Assignment("heart", system="cardiovascular"),)),
        ("Vorfuß rechts", (Assignment("foot", "right"),)),
        ("Kiefergelenk", (Assignment("mouth_teeth"),)),
        ("Handlung", ()),
    ],
)
def test_body_region_reads_titles_abbreviations_and_examination_names(
    text: str, expected: tuple[Assignment, ...]
) -> None:
    assert derive_body_region(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MRT Schädel", (Assignment("head"),)),
        ("Ohr, li.", (Assignment("ear", "left", "sensory"),)),
        ("Linker Arm und rechter Fuß", (Assignment("arm", "left"), Assignment("foot", "right"))),
        ("Beide Arme", (Assignment("arm", "bilateral"),)),
        ("Linkes und rechtes Ohr", (Assignment("ear", "bilateral", "sensory"),)),
        ("Linkes/rechtes Ohr", (Assignment("ear", system="sensory"),)),
        ("Arm links oder rechts", (Assignment("arm"),)),
        ("Ganzkörper-MRT", (Assignment("whole_body"),)),
        ("HNO / Ohrtropfen", ()),
    ],
)
def test_body_region_respects_word_boundaries_and_limits_laterality_to_explicit_sides(
    text: str, expected: tuple[Assignment, ...]
) -> None:
    assert derive_body_region(text) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("I63.9", (Assignment("brain", system="cardiovascular"),)),
        ("O24.4", (Assignment(None, system="pregnancy"),)),
        ("Z34.0", (Assignment(None, system="pregnancy"),)),
        ("F32.1 G", (Assignment(None, system="mental"),)),
        ("C50.9 L", (Assignment("breast", "left"),)),
        ("C61", (Assignment("reproductive_organs", system="reproductive"),)),
        ("C18.7", (Assignment("bowel", system="digestive"),)),
        ("C43.5", (Assignment(None, system="skin"),)),
        ("C80.9", ()),
        ("J06.9", (Assignment(None, system="respiratory"),)),
        ("U07.1", (Assignment(None, system="respiratory"),)),
        ("A09.0", (Assignment(None, system="digestive"),)),
        ("R51", (Assignment("head"),)),
        ("R20.2", (Assignment(None, system="skin"),)),
        ("R42", ()),
        ("T78.4", (Assignment(None, system="immune"),)),
    ],
)
def test_icd_covers_stroke_pregnancy_mental_health_tumours_and_symptoms(
    code: str, expected: tuple[Assignment, ...]
) -> None:
    assert derive_icd10(code) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Chiropraktik HWS", (Assignment("cervical_spine", system="musculoskeletal"),)),
        ("Chiropraktiker", (Assignment(None, system="musculoskeletal"),)),
        ("Bandscheibenvorfall LWS", (Assignment("lumbar_spine", system="musculoskeletal"),)),
        ("Bandscheibenvorfall", (Assignment("back_spine", system="musculoskeletal"),)),
        ("MRT Kopf Schlaganfall", (Assignment("head"), Assignment("brain", system="cardiovascular"))),
        ("Schwangerschaftsvorsorge", (Assignment(None, system="pregnancy"),)),
        ("Psychotherapie", (Assignment(None, system="mental"),)),
        ("Erkältung", (Assignment(None, system="respiratory"),)),
        ("Blutabnahme", (Assignment(None, system="blood"),)),
        ("Langzeit-Blutdruckmessung", (Assignment(None, system="cardiovascular"),)),
        ("Zahnreinigung", (Assignment("mouth_teeth"),)),
        ("Hautkrebsscreening", (Assignment(None, system="skin"),)),
        ("Brille", (Assignment("eye", system="sensory"),)),
        ("Blutung", ()),
        # compounds whose first part names the organ, and hearing words beyond the method names
        ("Ohrentest", (Assignment("ear", system="sensory"),)),
        ("Ohrentest rechts", (Assignment("ear", "right", "sensory"),)),
        ("Augenarzt-Befund", (Assignment("eye", system="sensory"),)),
        ("Zahnröntgen", (Assignment("mouth_teeth"),)),
        ("Hörprüfung", (Assignment("ear", system="sensory"),)),
        ("Gleichgewichtsprüfung", (Assignment("ear", system="sensory"),)),
        ("Ohrtropfen", ()),
    ],
)
def test_body_region_covers_everyday_terms(text: str, expected: tuple[Assignment, ...]) -> None:
    assert derive_body_region(text) == expected


def test_every_rule_points_to_a_known_area_and_system() -> None:
    from app.core.body import derive

    rules = [rule for ranges in derive._ICD_FAMILIES.values() for _, _, rule in ranges]
    rules += [*derive._TEXT_ASSIGNMENTS.values(), *derive._STEM_ASSIGNMENTS.values()]
    rules += [rule for group in derive._DICOM_ASSIGNMENTS.values() for rule in group]
    for rule in rules:
        assert rule.area is None or rule.area in AREA_BY_ID, rule
        assert rule.system is None or rule.system in SYSTEM_BY_ID, rule
        assert rule.area is not None or rule.system is not None, rule


def test_imaging_terms_distinguish_whole_body_from_local_coverage() -> None:
    assert derive_dicom("HEAD") == (Assignment("head"),)
    assert derive_dicom("KNEE") == (Assignment("knee", system="musculoskeletal"),)
    assert derive_dicom("KNEE RIGHT") == (Assignment("knee", "right", "musculoskeletal"),)
    assert derive_dicom("WHOLE_BODY") == (Assignment("whole_body"),)
    assert derive_dicom("CHEST_ABDOMEN_PELVIS") == (Assignment("chest"), Assignment("abdomen_pelvis"))
    assert not derive_dicom("BODY")
    # local wording instead of the standard terms
    assert derive_dicom("KNIE RE") == (Assignment("knee", "right", "musculoskeletal"),)
    assert derive_dicom("LWS") == (Assignment("lumbar_spine", system="musculoskeletal"),)
    assert derive_ecg() == (Assignment("heart", system="cardiovascular"),)


def test_every_paired_area_has_a_name_for_one_of_the_pair() -> None:
    for area in BODY_AREAS:
        if area.sided and area.id not in ("ribs", "breast"):
            assert area.label_one_de and area.label_one_en, area.id
    assert (AREA_BY_ID["ear"].label_one_de, AREA_BY_ID["knee"].label_one_en, AREA_BY_ID["heart"].label_one_de) == (
        "Ohr",
        "Knee",
        None,
    )
