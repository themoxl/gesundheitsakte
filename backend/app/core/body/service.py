from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import batched
from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.core.body.catalog import AREA_BY_ID, GROUP_BY_ID, SYSTEMS, Assignment, Side
from app.core.body.derive import derive_body_region
from app.core.body.models import BodyOverride
from app.core.documents.models import Document
from app.core.links.models import Link
from app.core.timeline.contract import TimelineEvent
from app.errors import bad_request
from app.plugins import registry_of

Ref = tuple[str, str]
Origin = Literal["manual", "derived"]
SYSTEM_IDS = frozenset(system.id for system in SYSTEMS)
BATCH_SIZE = 400
# Document kinds that never describe a body part: their titles are not read for one, and they are not listed as
# left to assign (see ``unassigned_refs``).
DOCUMENT_KINDS_WITHOUT_BODY = frozenset(
    {"lab_report", "vaccination_record", "prescription", "medication_plan", "allergy_pass", "sick_note", "invoice"}
)


@dataclass(frozen=True)
class EffectiveAssignments:
    assignments: tuple[Assignment, ...] = ()
    origin: Origin | None = None


def validate_assignment(assignment: Assignment) -> Assignment:
    area = AREA_BY_ID.get(assignment.area) if assignment.area is not None else None
    if assignment.area is not None and area is None:
        raise bad_request("unknown_body_area", "Unknown body area")
    if assignment.system is not None and assignment.system not in SYSTEM_IDS:
        raise bad_request("unknown_body_system", "Unknown body system")
    if area is None and assignment.system is None:
        raise bad_request("empty_body_assignment", "Choose a body area or system")
    if assignment.side is not None and (area is None or not area.sided):
        raise bad_request("invalid_body_side", "This area does not support a side")
    return Assignment(
        area=assignment.area,
        side=assignment.side,
        system=assignment.system or (area.system if area is not None else None),
    )


def _unique(assignments: Iterable[Assignment]) -> tuple[Assignment, ...]:
    return tuple(dict.fromkeys(assignments))


def _by_type(targets: dict[Ref, str]) -> dict[str, dict[str, str]]:
    grouped: dict[str, dict[str, str]] = defaultdict(dict)
    for (ref_type, ref_id), person_id in targets.items():
        grouped[ref_type][ref_id] = person_id
    return grouped


def _overrides(session: Session, grouped: dict[str, dict[str, str]]) -> dict[Ref, EffectiveAssignments]:
    results: dict[Ref, EffectiveAssignments] = {}
    for ref_type, expected_person in grouped.items():
        for ids in batched(expected_person, BATCH_SIZE):
            rows = session.scalars(
                select(BodyOverride).where(
                    BodyOverride.person_id.in_({expected_person[ref_id] for ref_id in ids}),
                    BodyOverride.ref_type == ref_type,
                    BodyOverride.ref_id.in_(ids),
                )
            )
            for row in rows:
                if expected_person[row.ref_id] == row.person_id:
                    assignments = tuple(Assignment(**value) for value in row.assignments)
                    results[ref_type, row.ref_id] = EffectiveAssignments(assignments, "manual")
    return results


def _document_sources(session: Session, documents: dict[str, str]) -> dict[str, list[Ref]]:
    sources: dict[str, list[Ref]] = defaultdict(list)
    for ids in batched(documents, BATCH_SIZE):
        links = session.execute(
            select(Link.to_id, Link.from_type, Link.from_id, Link.person_id)
            .where(
                Link.to_type == "document",
                Link.to_id.in_(ids),
                Link.from_type != "document",
                Link.relation.in_(("source", "report")),
            )
            .order_by(Link.created_at, Link.id)
        )
        for document_id, source_type, source_id, person_id in links:
            if person_id == documents[document_id]:
                sources[document_id].append((source_type, source_id))
    return sources


def effective_for_refs(session: Session, targets: dict[Ref, str]) -> dict[Ref, EffectiveAssignments]:
    """Resolve the current rules and source links. Stored replacements win, including an empty one."""
    registry = registry_of(session)
    documents = {ref_id: owner for (ref_type, ref_id), owner in targets.items() if ref_type == "document"}
    sources = _document_sources(session, documents)
    candidates = targets.copy()
    for document_id, refs in sources.items():
        for ref in refs:
            candidates.setdefault(ref, documents[document_id])
    grouped = _by_type(candidates)
    resolved = _overrides(session, grouped)
    for ref_type, expected_person in grouped.items():
        provider = registry.body_providers.get(ref_type)
        if provider is None:
            continue
        pending = {ref_id: owner for ref_id, owner in expected_person.items() if (ref_type, ref_id) not in resolved}
        for ids in batched(pending, BATCH_SIZE):
            for ref_id, assignments in provider.derive(session, {ref_id: pending[ref_id] for ref_id in ids}).items():
                if assignments:
                    resolved[ref_type, ref_id] = EffectiveAssignments(
                        _unique(validate_assignment(assignment) for assignment in assignments), "derived"
                    )

    for document_id, refs in sources.items():
        key = ("document", document_id)
        if key in resolved:
            continue
        assignments = _unique(
            assignment
            for ref in refs
            if candidates[ref] == documents[document_id] and ref in resolved
            for assignment in resolved[ref].assignments
        )
        if assignments:
            resolved[key] = EffectiveAssignments(assignments, "derived")
    # A document no placed record points to (a photo uploaded on its own) is placed by its name ("Ohrentest").
    resolved.update(
        _documents_by_title(
            session, {doc_id: owner for doc_id, owner in documents.items() if ("document", doc_id) not in resolved}
        )
    )
    return {ref: resolved[ref] for ref in targets if ref in resolved}


def _documents_by_title(session: Session, documents: dict[str, str]) -> dict[Ref, EffectiveAssignments]:
    results: dict[Ref, EffectiveAssignments] = {}
    for ids in batched(documents, BATCH_SIZE):
        rows = session.execute(
            select(Document.id, Document.person_id, Document.kind, Document.title, Document.original_filename).where(
                Document.id.in_(ids)
            )
        )
        for document_id, person_id, kind, title, filename in rows:
            if person_id != documents[document_id] or kind in DOCUMENT_KINDS_WITHOUT_BODY:
                continue
            # The name the lists show: the title, otherwise the file name ("MRT_Knie_links.pdf").
            name = title or filename
            assignments = _unique(validate_assignment(item) for item in derive_body_region(name))
            if assignments:
                results["document", document_id] = EffectiveAssignments(assignments, "derived")
    return results


def matches_for_events(session: Session, events: Iterable[TimelineEvent]) -> dict[Ref, tuple[Assignment, ...]]:
    targets = {(event.ref.type, event.ref.id): event.person_id for event in events if event.ref is not None}
    return {ref: result.assignments for ref, result in effective_for_refs(session, targets).items()}


def matches_filter(assignment: Assignment, area: str | None, system: str | None, side: Side | None) -> bool:
    """Whether one assignment satisfies a body filter (area, region or area-group ID, system, side)."""
    assigned_area = AREA_BY_ID.get(assignment.area) if assignment.area is not None else None
    if area is not None:
        group = GROUP_BY_ID.get(area)
        targets = group.members if group else (area,)
        if assigned_area is None or not ({assigned_area.id, assigned_area.region} & set(targets)):
            return False
    if system is not None and assignment.system != system:
        return False
    # An entry without a known side may concern either side, so it stays visible under both.
    return side is None or assignment.side in (side, "bilateral", None)


def parse_body_areas(area: str | None) -> list[str | None]:
    """IDs of a ``body_area`` filter: areas, regions or groups separated by commas. ``[None]`` = any area."""
    parts: list[str | None] = [part for part in (area or "").split(",") if part]
    if any(part not in AREA_BY_ID and part not in GROUP_BY_ID for part in parts):
        raise bad_request("unknown_body_area", "Unknown body area")
    return parts or [None]


def matching_ref_ids(
    session: Session,
    person_id: str,
    ref_type: str,
    areas: list[str | None],
    system: str | None,
    side: Side | None,
) -> list[str]:
    """IDs of one person's records of ``ref_type`` whose body assignment satisfies the filter.

    For module lists (diagnoses, examinations, imaging, documents) that narrow themselves to a body part.
    """
    entry = registry_of(session).entity_types.get(ref_type)
    if entry is None or entry.model is None or entry.person_attr is None:
        raise bad_request("unknown_ref_type", "This kind of record has no body assignment")
    ids = session.scalars(select(entry.model.id).where(getattr(entry.model, entry.person_attr) == person_id))
    effective = effective_for_refs(session, {(ref_type, ref_id): person_id for ref_id in ids})
    return [
        ref_id
        for (_, ref_id), result in effective.items()
        if any(matches_filter(item, part, system, side) for item in result.assignments for part in areas)
    ]


def unassigned_refs(
    session: Session, events: Iterable[TimelineEvent], assigned: Mapping[Ref, tuple[Assignment, ...]]
) -> set[Ref]:
    """Records that normally have a body area but currently have none.

    Only record types with a body provider and clinical documents count. Lab values, vitals, medication and the
    like never get an area, so they stay out of the list of entries left to assign.
    """
    registry = registry_of(session)
    missing = {(event.ref.type, event.ref.id) for event in events if event.ref is not None} - {
        ref for ref, assignments in assigned.items() if assignments
    }
    providers = registry.body_providers
    expected = {ref for ref in missing if ref[0] in providers and providers[ref[0]].expected}
    for ids in batched(sorted(ref_id for ref_type, ref_id in missing if ref_type == "document"), BATCH_SIZE):
        kinds = session.execute(select(Document.id, Document.kind).where(Document.id.in_(ids)))
        expected.update(("document", doc_id) for doc_id, kind in kinds if kind not in DOCUMENT_KINDS_WITHOUT_BODY)
    return expected


def replace_override(session: Session, ref: Ref, person_id: str, values: Iterable[Assignment]) -> EffectiveAssignments:
    assignments = _unique(validate_assignment(value) for value in values)
    payload = [{"area": value.area, "side": value.side, "system": value.system} for value in assignments]
    stmt = insert(BodyOverride).values(ref_type=ref[0], ref_id=ref[1], person_id=person_id, assignments=payload)
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[BodyOverride.person_id, BodyOverride.ref_type, BodyOverride.ref_id],
            set_={"assignments": stmt.excluded.assignments},
        )
    )
    return EffectiveAssignments(assignments, "manual")


def reset_override(session: Session, ref: Ref, person_id: str) -> EffectiveAssignments:
    session.execute(
        delete(BodyOverride).where(
            BodyOverride.person_id == person_id, BodyOverride.ref_type == ref[0], BodyOverride.ref_id == ref[1]
        )
    )
    return effective_for_refs(session, {ref: person_id}).get(ref, EffectiveAssignments())
