"""Parallel requests per provider ("Gleichzeitige Anfragen", Provider-Oberflaeche ``parallel_requests``).

AI calls come from several threads at once - request handlers (Thea, previews, model check) and the job worker
(capture extraction, Vision-OCR) - each with its own event loop (``asyncio.run``). A per-provider gate counts the
requests in flight across all of them; ``HttpProvider.send`` waits for a free slot before it sends. Local providers
default to 1 (one computer, one loaded model), cloud providers to 4, at most 16 (``catalog.MAX_PARALLEL``).

Waiting happens in a worker thread (``asyncio.to_thread``); a cancelled waiter never leaks a slot.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from app.core.ai.catalog import MAX_PARALLEL


@dataclass
class _Gate:
    cond: threading.Condition = field(default_factory=threading.Condition)
    active: int = 0
    peak: int = 0


@dataclass
class _Ticket:
    acquired: bool = False
    cancelled: bool = False


_GATES: dict[str, _Gate] = {}
_GATES_LOCK = threading.Lock()


def _gate(key: str) -> _Gate:
    with _GATES_LOCK:
        gate = _GATES.get(key)
        if gate is None:
            gate = _GATES[key] = _Gate()
        return gate


def _clamp(limit: int) -> int:
    return max(1, min(MAX_PARALLEL, int(limit or 1)))


def _acquire(gate: _Gate, limit: int, ticket: _Ticket) -> None:
    with gate.cond:
        while not ticket.cancelled and gate.active >= limit:
            gate.cond.wait(0.25)
        if ticket.cancelled:
            return
        gate.active += 1
        gate.peak = max(gate.peak, gate.active)
        ticket.acquired = True


def _release(gate: _Gate, ticket: _Ticket) -> None:
    with gate.cond:
        if ticket.acquired:
            ticket.acquired = False
            gate.active -= 1
            gate.cond.notify_all()


@asynccontextmanager
async def request_slot(key: str | None, limit: int) -> AsyncIterator[None]:
    """Hold one of ``limit`` slots of provider ``key`` while the body runs (``None`` = no gate, unsaved probes)."""
    if not key:
        yield
        return
    gate, ticket = _gate(key), _Ticket()
    try:
        await asyncio.to_thread(_acquire, gate, _clamp(limit), ticket)
    except BaseException:
        with gate.cond:
            ticket.cancelled = True
        _release(gate, ticket)
        raise
    try:
        yield
    finally:
        _release(gate, ticket)


def in_flight(key: str) -> int:
    gate = _GATES.get(key)
    return gate.active if gate else 0


def peak(key: str) -> int:
    """Highest number of simultaneous requests seen for ``key`` (tests, diagnostics)."""
    gate = _GATES.get(key)
    return gate.peak if gate else 0


def reset(key: str | None = None) -> None:
    """Forget counters (tests)."""
    with _GATES_LOCK:
        if key is None:
            _GATES.clear()
        else:
            _GATES.pop(key, None)
