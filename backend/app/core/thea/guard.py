"""Answer checker ("Antwortprüfung", thea.md §5) for every AI statement and chat answer:

1. **Numbers** - every number must match a ``TheaFact`` value (de/en formats tolerated) or appear in the
   question. Dates, times, years, page numbers, list markers and ``[Qn]`` are masked first; small counts (0-12)
   are allowed.
2. **References** - every ``[Qn]`` must exist.
3. **Boundaries** - sentence-wise patterns from ``catalog/thea/grenzen.yaml`` (diagnosis, dosing, stopping,
   interactions, valuations, urgency). A missing or broken catalog never disables the check: the repo copy is
   the fallback.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.catalog import CatalogError, load_file
from app.config import REPO_ROOT
from app.core.thea.contract import TheaFact

log = logging.getLogger(__name__)

GRENZEN_FILE = "grenzen.yaml"
SMALL_COUNTS = 12
IssueKind = Literal["number", "ref", "boundary"]


class GrenzenExamples(BaseModel):
    block: dict[str, list[str]] = Field(default_factory=dict)
    allow: dict[str, list[str]] = Field(default_factory=dict)


class GrenzenRule(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: dict[str, str]
    patterns: dict[str, list[str]]
    exceptions: dict[str, list[str]] = Field(default_factory=dict)
    examples: GrenzenExamples = Field(default_factory=GrenzenExamples)


class GrenzenFile(BaseModel):
    schema_: Literal["thea-grenzen/v1"] = Field(alias="schema")
    source: str
    rules: list[GrenzenRule]


@dataclass
class GuardIssue:
    kind: IssueKind
    detail: str  # the number, the reference or the rule id
    sentence: str = ""


@dataclass
class GuardResult:
    issues: list[GuardIssue] = field(default_factory=list)

    @property
    def boundary(self) -> list[GuardIssue]:
        return [i for i in self.issues if i.kind == "boundary"]

    @property
    def numbers(self) -> list[GuardIssue]:
        return [i for i in self.issues if i.kind == "number"]

    @property
    def refs(self) -> list[GuardIssue]:
        return [i for i in self.issues if i.kind == "ref"]

    @property
    def ok(self) -> bool:
        return not self.issues


# --- numbers -----------------------------------------------------------------------------------
_MASKS = [
    re.compile(r"\[Q\d+(?:\s*[–\-]\s*Q?\d+)?(?:\s*[,;]\s*Q?\d+(?:\s*[–\-]\s*Q?\d+)?)*\]"),
    re.compile(r"\bQ\d+\b"),
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b"),
    re.compile(r"\b\d{1,2}\.\d{1,2}\.(?:\d{2,4}\b)?"),
    re.compile(r"\b(?:0?[1-9]|1[0-2])/(?:19|20)\d{2}\b"),
    re.compile(r"\b(?:19|20)\d{2}\b"),
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),
    re.compile(r"\b(?:Seiten?|S\.|pages?|p\.)\s*\d+(?:\s*[–\-]\s*\d+)?", re.IGNORECASE),
    re.compile(r"(?m)^\s*\d+[.)]\s"),
]
_NUMBER = re.compile(r"(?<![A-Za-zÄÖÜäöüß\d.,])\d+(?:[.,]\d+)*")


def _mask(text: str) -> str:
    for pattern in _MASKS:
        text = pattern.sub(lambda m: " " * len(m.group(0)), text)
    return text


def number_candidates(token: str) -> set[float]:
    """Possible numeric values of a token in de or en notation."""
    out: set[float] = set()
    try:
        if "," in token and "." in token:
            if token.rfind(",") > token.rfind("."):
                out.add(float(token.replace(".", "").replace(",", ".")))
            else:
                out.add(float(token.replace(",", "")))
        elif "," in token:
            parts = token.split(",")
            if len(parts) == 2:
                out.add(float(token.replace(",", ".")))
                if len(parts[1]) == 3:
                    out.add(float(token.replace(",", "")))
            else:
                out.add(float(token.replace(",", "")))
        elif "." in token:
            parts = token.split(".")
            if len(parts) == 2:
                out.add(float(token))
                if len(parts[1]) == 3:
                    out.add(float(token.replace(".", "")))
            else:
                out.add(float(token.replace(".", "")))
        else:
            out.add(float(token))
    except ValueError:
        pass
    return out


def numbers_in(text: str) -> list[tuple[str, set[float]]]:
    return [(m.group(0), number_candidates(m.group(0))) for m in _NUMBER.finditer(_mask(text))]


def allowed_numbers(facts: list[TheaFact], question: str) -> set[float]:
    allowed: set[float] = set()
    texts = [question]
    for fact in facts:
        texts += [fact.value, fact.unit or "", fact.label, fact.source.locator or "", fact.source.excerpt or ""]
    for text in texts:
        for _token, candidates in numbers_in(text):
            allowed |= candidates
    return allowed


def number_issues(text: str, facts: list[TheaFact], question: str) -> list[GuardIssue]:
    allowed = allowed_numbers(facts, question)
    issues: list[GuardIssue] = []
    for token, candidates in numbers_in(text):
        if not candidates:
            continue
        if any(c.is_integer() and 0 <= c <= SMALL_COUNTS for c in candidates) and token.isdigit():
            continue
        if not any(abs(c - a) < 1e-9 for c in candidates for a in allowed):
            issues.append(GuardIssue("number", token))
    return issues


# --- references --------------------------------------------------------------------------------
_REF_BLOCK = re.compile(r"\[(Q\d+(?:\s*[–\-,;]\s*Q?\d+)*)\]")


def ref_issues(text: str, facts: list[TheaFact]) -> list[GuardIssue]:
    known = {f.id for f in facts}
    issues: list[GuardIssue] = []
    for match in _REF_BLOCK.finditer(text):
        inner = match.group(1)
        ids: list[str] = []
        for part in re.split(r"\s*[,;]\s*", inner):
            span = re.split(r"\s*[–\-]\s*", part)
            numbers = [int(re.sub(r"\D", "", s)) for s in span if re.sub(r"\D", "", s)]
            if len(numbers) == 2 and 0 < numbers[1] - numbers[0] <= 50:
                ids += [f"Q{n}" for n in range(numbers[0], numbers[1] + 1)]
            else:
                ids += [f"Q{n}" for n in numbers]
        issues += [GuardIssue("ref", i) for i in ids if i not in known]
    return issues


def referenced_ids(text: str) -> list[str]:
    found: list[str] = []
    for match in _REF_BLOCK.finditer(text):
        for part in re.split(r"\s*[,;]\s*", match.group(1)):
            span = [int(re.sub(r"\D", "", s)) for s in re.split(r"\s*[–\-]\s*", part) if re.sub(r"\D", "", s)]
            if len(span) == 2 and 0 < span[1] - span[0] <= 50:
                found += [f"Q{n}" for n in range(span[0], span[1] + 1)]
            else:
                found += [f"Q{n}" for n in span]
    return list(dict.fromkeys(found))


# --- boundaries --------------------------------------------------------------------------------
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass
class _CompiledRule:
    id: str
    patterns: list[re.Pattern[str]]
    exceptions: list[re.Pattern[str]]


class Guard:
    def __init__(self, grenzen: GrenzenFile) -> None:
        self.grenzen = grenzen
        flags = re.IGNORECASE | re.UNICODE
        self.rules = [
            _CompiledRule(
                id=rule.id,
                patterns=[re.compile(p, flags) for patterns in rule.patterns.values() for p in patterns],
                exceptions=[re.compile(p, flags) for patterns in rule.exceptions.values() for p in patterns],
            )
            for rule in grenzen.rules
        ]

    def boundary_issues(self, text: str) -> list[GuardIssue]:
        issues: list[GuardIssue] = []
        for sentence in (s.strip() for s in _SENTENCES.split(text)):
            if not sentence:
                continue
            for rule in self.rules:
                if any(p.search(sentence) for p in rule.patterns) and not any(
                    e.search(sentence) for e in rule.exceptions
                ):
                    issues.append(GuardIssue("boundary", rule.id, sentence[:200]))
        return issues

    def check(self, text: str, *, facts: list[TheaFact], question: str = "") -> GuardResult:
        return GuardResult(
            issues=[*self.boundary_issues(text), *ref_issues(text, facts), *number_issues(text, facts, question)]
        )


def grenzen_path(catalog_dir: Path | None) -> Path:
    if catalog_dir is not None:
        candidate = catalog_dir / "thea" / GRENZEN_FILE
        if candidate.is_file():
            return candidate
    return REPO_ROOT / "catalog" / "thea" / GRENZEN_FILE


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> Guard:
    return Guard(load_file(Path(path), GrenzenFile))


def get_guard(catalog_dir: Path | None = None) -> Guard:
    """Guard for the configured catalog; falls back to the repository copy if the file is missing/invalid."""
    path = grenzen_path(catalog_dir)
    try:
        return _load(str(path), path.stat().st_mtime)
    except (CatalogError, OSError, re.error) as exc:
        log.warning("Thea boundary catalog %s unusable (%s), using repository copy", path.name, type(exc).__name__)
        fallback = REPO_ROOT / "catalog" / "thea" / GRENZEN_FILE
        return _load(str(fallback), fallback.stat().st_mtime)


def correction_text(result: GuardResult, lang: str = "de") -> str:
    """Issues in sentences for the single correction round (as in Designsystem)."""
    lines: list[str] = []
    for issue in result.issues:
        if issue.kind == "boundary":
            lines.append(
                f"Der Satz „{issue.sentence}“ überschreitet deine Grenze ({issue.detail}). Formuliere ihn neutral "
                "oder verweise an Arzt oder Apotheke."
                if lang == "de"
                else f"The sentence “{issue.sentence}” crosses your boundary ({issue.detail}). Rephrase it neutrally "
                "or refer to the doctor or pharmacy."
            )
        elif issue.kind == "number":
            lines.append(
                f"Die Zahl „{issue.detail}“ steht nicht in den FAKTEN. Nenne nur Zahlen aus den FAKTEN mit Kennung."
                if lang == "de"
                else f"The number “{issue.detail}” is not in the FACTS. Only use numbers from the FACTS with their id."
            )
        else:
            lines.append(
                f"Die Kennung [{issue.detail}] gibt es nicht."
                if lang == "de"
                else f"The id [{issue.detail}] does not exist."
            )
    head = "Bitte überarbeite deine Antwort:" if lang == "de" else "Please revise your answer:"
    return head + "\n- " + "\n- ".join(lines)
