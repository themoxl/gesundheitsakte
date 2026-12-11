from __future__ import annotations

from collections import Counter
from typing import Literal

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, ReadablePerson, User, require_person_access
from app.core.auth.deps import can_access_person
from app.core.body.catalog import AREA_BY_ID, AREA_GROUPS, BODY_AREAS, REGIONS, SYSTEM_BY_ID, SYSTEMS, Assignment, Side
from app.core.body.contract import BodyMeasurementGroup
from app.core.body.service import (
    EffectiveAssignments,
    Ref,
    effective_for_refs,
    matches_filter,
    matches_for_events,
    matching_ref_ids,
    parse_body_areas,
    replace_override,
    reset_override,
    unassigned_refs,
)
from app.core.settings.service import get_setting
from app.core.timeline.api import collect_events
from app.db import SessionDep
from app.deps import RegistryDep
from app.errors import bad_request, not_found
from app.i18n import normalize_lang
from app.plugins import Registry
from app.schemas import ApiModel

router = APIRouter()
SIDES: tuple[Side, Side] = ("left", "right")
# area ID -> whether its region is paired as a whole (arms, legs)
REGION_SIDED = {area.id: AREA_BY_ID[area.region].sided for area in BODY_AREAS}


class BodyGroupCount(ApiModel):
    id: str
    label: str
    count: int
    # lab values and vital signs that belong here (see GET /measurements); not part of ``count``
    measurements: int = 0


class BodyAreaCount(BodyGroupCount):
    sided: bool
    # name of one of a pair, for use with a side ("Ohr · links"); empty where ``label`` already fits
    label_one: str | None = None
    system: str | None
    # Paired areas only: entries shown under that side (the side itself, both sides, or no side recorded).
    left: int | None = None
    right: int | None = None
    # Entries assigned to exactly this ID. Differs from ``count`` only in the row of a whole region, whose
    # ``count`` also includes its areas ("Beine & Füße" with an entry recorded for the knee).
    direct: int = 0
    direct_left: int | None = None
    direct_right: int | None = None


class BodyAreaGroupCount(BodyGroupCount):
    """Areas looked up together ("HNO"): usable as ``body_area`` filter, not assignable."""

    members: list[str]


class BodyRegionCount(BodyGroupCount):
    areas: list[BodyAreaCount]
    groups: list[BodyAreaGroupCount] = Field(default_factory=list)


class BodyOverview(ApiModel):
    regions: list[BodyRegionCount]
    systems: list[BodyGroupCount]
    unassigned: int
    total: int


class BodyAssignment(ApiModel):
    area: str | None = Field(default=None, max_length=64)
    side: Literal["left", "right", "bilateral"] | None = None
    system: str | None = Field(default=None, max_length=64)


class BodyAssignmentsUpdate(ApiModel):
    ref_type: str = Field(min_length=1, max_length=64)
    ref_id: str = Field(min_length=1, max_length=128)
    assignments: list[BodyAssignment] = Field(max_length=60)


class BodyAssignmentsRead(ApiModel):
    assignments: list[BodyAssignment]
    origin: Literal["manual", "derived"] | None
    can_write: bool


@router.get("/overview", response_model=BodyOverview)
def overview(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    ref_type: str | None = None,
) -> BodyOverview:
    """Counts per region, area and system. ``ref_type`` narrows them to one kind of record."""
    lang = normalize_lang(get_setting(session, "language", user.id))
    events = collect_events(session, registry, [person.id], None, None, lang=lang)
    if ref_type is not None:
        events = [event for event in events if event.ref is not None and event.ref.type == ref_type]
    by_ref = matches_for_events(session, events)
    missing = unassigned_refs(session, events, by_ref)
    areas: Counter[str] = Counter()
    regions: Counter[str] = Counter()
    systems: Counter[str] = Counter()
    groups: Counter[str] = Counter()
    sides: Counter[tuple[str, Side]] = Counter()
    direct_sides: Counter[tuple[str, Side]] = Counter()
    unassigned = 0
    for event in events:
        ref = (event.ref.type, event.ref.id) if event.ref is not None else None
        assignments = by_ref.get(ref, ()) if ref is not None else ()
        if not assignments:
            unassigned += ref in missing
            continue
        attached_areas = {value.area for value in assignments if value.area is not None}
        areas.update(attached_areas)
        groups.update(group.id for group in AREA_GROUPS if attached_areas.intersection(group.members))
        hits: set[tuple[str, Side]] = {
            (value.area, side)
            for value in assignments
            if value.area is not None and AREA_BY_ID[value.area].sided
            for side in SIDES
            if matches_filter(value, value.area, None, side)
        }
        direct_sides.update(hits)
        region_hits: set[tuple[str, Side]] = {
            (AREA_BY_ID[area].region, side) for area, side in hits if REGION_SIDED[area]
        }
        sides.update(hits | region_hits)
        regions.update({AREA_BY_ID[area].region for area in attached_areas})
        systems.update({value.system for value in assignments if value.system is not None})

    # where measurements exist: a lab panel or vital-sign group counts at each area, region and system it targets
    measured: Counter[str] = Counter()
    measured_systems: Counter[str] = Counter()
    for provider in registry.body_measurement_providers if ref_type is None else ():
        for key, number in provider.counts(session, person.id).items():
            targets = provider.targets.get(key, ())
            target_areas = {target.area for target in targets if target.area is not None}
            measured.update(dict.fromkeys(target_areas | {AREA_BY_ID[a].region for a in target_areas}, number))
            measured_systems.update(dict.fromkeys({t.system for t in targets if t.system is not None}, number))

    return BodyOverview(
        regions=[
            BodyRegionCount(
                id=region.id,
                label=region.label_en if lang == "en" else region.label_de,
                count=regions[region.id],
                measurements=measured[region.id],
                areas=[
                    BodyAreaCount(
                        id=area.id,
                        label=area.label_en if lang == "en" else area.label_de,
                        label_one=area.label_one_en if lang == "en" else area.label_one_de,
                        count=regions[area.id] if area.id == region.id else areas[area.id],
                        measurements=measured[area.id],
                        sided=area.sided,
                        system=area.system,
                        left=sides[area.id, "left"] if area.sided else None,
                        right=sides[area.id, "right"] if area.sided else None,
                        direct=areas[area.id],
                        direct_left=direct_sides[area.id, "left"] if area.sided else None,
                        direct_right=direct_sides[area.id, "right"] if area.sided else None,
                    )
                    for area in BODY_AREAS
                    if area.region == region.id
                ],
                groups=[
                    BodyAreaGroupCount(
                        id=group.id,
                        label=group.label_en if lang == "en" else group.label_de,
                        count=groups[group.id],
                        members=list(group.members),
                    )
                    for group in AREA_GROUPS
                    if group.region == region.id
                ],
            )
            for region in REGIONS
        ],
        systems=[
            BodyGroupCount(
                id=system.id,
                label=system.label_en if lang == "en" else system.label_de,
                count=systems[system.id],
                measurements=measured_systems[system.id],
            )
            for system in SYSTEMS
        ],
        unassigned=unassigned,
        total=len(events),
    )


class BodyRefIds(ApiModel):
    ids: list[str]


@router.get("/refs", response_model=BodyRefIds)
def matching_refs(
    person: ReadablePerson,
    session: SessionDep,
    ref_type: str,
    body_area: str | None = None,
    body_system: str | None = None,
    body_side: Side | None = None,
) -> BodyRefIds:
    """Records of one kind (``condition``, ``procedure``, ``imaging_study``, ``document`` ...) at a body part."""
    areas = parse_body_areas(body_area)
    if body_system is not None and body_system not in SYSTEM_BY_ID:
        raise bad_request("unknown_body_system", "Unknown body system")
    return BodyRefIds(ids=matching_ref_ids(session, person.id, ref_type, areas, body_system, body_side))


@router.get("/measurements", response_model=list[BodyMeasurementGroup])
def measurements(
    person: ReadablePerson,
    user: CurrentUser,
    session: SessionDep,
    registry: RegistryDep,
    body_area: str | None = None,
    body_system: str | None = None,
) -> list[BodyMeasurementGroup]:
    """Lab panels and vital signs that belong to a body area or system: latest value and a short history each."""
    areas = parse_body_areas(body_area)
    if body_system is not None and body_system not in SYSTEM_BY_ID:
        raise bad_request("unknown_body_system", "Unknown body system")
    if body_area is None and body_system is None:
        return []
    lang = normalize_lang(get_setting(session, "language", user.id))
    groups: list[BodyMeasurementGroup] = []
    for provider in registry.body_measurement_providers:
        keys = [
            key
            for key, targets in provider.targets.items()
            if any(matches_filter(target, part, body_system, None) for target in targets for part in areas)
        ]
        if keys:
            groups.extend(provider.load(session, person.id, keys, lang))
    return groups


def _owner(session: Session, registry: Registry, user: User, ref: Ref, *, write: bool = False) -> str:
    target = registry.resolve_entity(session, *ref)
    if target is None or target.person_id is None:
        raise not_found("target")
    require_person_access(session, user, target.person_id, write=write)
    return target.person_id


def _read(result: EffectiveAssignments, can_write: bool) -> BodyAssignmentsRead:
    return BodyAssignmentsRead(
        assignments=[BodyAssignment.model_validate(value) for value in result.assignments],
        origin=result.origin,
        can_write=can_write,
    )


@router.get("/assignments", response_model=BodyAssignmentsRead)
def get_assignments(
    ref_type: str, ref_id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> BodyAssignmentsRead:
    ref = (ref_type, ref_id)
    person_id = _owner(session, registry, user, ref)
    result = effective_for_refs(session, {ref: person_id}).get(ref, EffectiveAssignments())
    return _read(result, can_access_person(session, user, person_id, write=True))


@router.put("/assignments", response_model=BodyAssignmentsRead)
def put_assignments(
    body: BodyAssignmentsUpdate, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> BodyAssignmentsRead:
    # Keep the existence check and write atomic with a concurrent deletion of the referenced record.
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    ref = (body.ref_type, body.ref_id)
    person_id = _owner(session, registry, user, ref, write=True)
    values = (Assignment(area=value.area, side=value.side, system=value.system) for value in body.assignments)
    result = replace_override(session, ref, person_id, values)
    session.commit()
    return _read(result, True)


@router.delete("/assignments", response_model=BodyAssignmentsRead)
def delete_assignments(
    ref_type: str, ref_id: str, user: CurrentUser, session: SessionDep, registry: RegistryDep
) -> BodyAssignmentsRead:
    ref = (ref_type, ref_id)
    person_id = _owner(session, registry, user, ref, write=True)
    result = reset_override(session, ref, person_id)
    session.commit()
    return _read(result, True)
