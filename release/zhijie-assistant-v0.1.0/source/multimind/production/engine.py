"""In-memory bridge from the production ledger to :mod:`world196`.

The timeline ledger and the object world engine serve different purposes.
``KnowledgeBase`` stores evidence-indexed changes, while ``WorldEngine``
checks that those changes form a legal object graph.  This module connects the
two without giving the engine a database handle.  Validation runs on a fresh
in-memory engine and therefore cannot partially write the book database.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Iterable

from ..timeline197 import Change, Entry
from ..world196 import Evidence, WorldEngine
from .contracts import CanonicalStateSnapshot


_CLASS_FOR_KIND = {"人物": "person", "事物": "thing", "地点": "place"}


def _audience(value: Iterable[str]) -> tuple[str, ...]:
    """Convert timeline visibility to world196 visibility.

    Timeline ``Change`` uses an empty audience to mean the privileged world
    view.  world196 represents that same visibility with ``("*",)``.
    """
    values = tuple(str(item) for item in value)
    return ("*",) if not values else values


def _component_values(row: Mapping[str, Any]) -> dict[str, Any]:
    raw = row.get("components", {})
    if not isinstance(raw, Mapping):
        raise ValueError("snapshot_components")
    result: dict[str, Any] = {}
    for name, value in raw.items():
        if isinstance(value, Mapping) and "value" in value:
            value = value["value"]
        result[str(name)] = value
    return result


def _snapshot_entities(snapshot: CanonicalStateSnapshot) -> dict[str, Mapping[str, Any]]:
    if not isinstance(snapshot, CanonicalStateSnapshot):
        raise TypeError("canonical_snapshot")
    result: dict[str, Mapping[str, Any]] = {}
    for ident, row in snapshot.entities.items():
        if not isinstance(ident, str) or not ident.strip() or not isinstance(row, Mapping):
            raise ValueError("snapshot_entity")
        kind = row.get("kind")
        if kind not in _CLASS_FOR_KIND:
            raise ValueError("unknown_entity_kind")
        result[ident] = row
    return result


def _relation_fields(row: Mapping[str, Any]) -> tuple[str, str, str]:
    subject = row.get("subject")
    predicate = row.get("predicate", row.get("key"))
    target = row.get("object", row.get("target"))
    if not all(isinstance(value, str) and value.strip()
               for value in (subject, predicate, target)):
        raise ValueError("snapshot_relation")
    return subject, predicate, target


def _base_engine(book: str, snapshot: CanonicalStateSnapshot,
                 draft: str) -> WorldEngine:
    """Materialize canonical entities and relations into a detached engine."""
    if not isinstance(book, str) or not book.strip():
        raise ValueError("book")
    if not isinstance(draft, str) or not draft:
        raise ValueError("draft")
    entities = _snapshot_entities(snapshot)
    engine = WorldEngine(book)
    if not entities and not snapshot.relations:
        return engine

    # Canonical state does not retain source quotes.  The one synthetic
    # bootstrap event is still evidence-bound to the supplied draft so the
    # detached engine never receives an unverifiable source object.
    evidence = Evidence.from_text(book, 1, 0, draft[0], draft)
    tx = engine.begin((0, 0), evidence, "canonical_snapshot")
    for ident, row in entities.items():
        tx.create(
            ident,
            str(row.get("label", ident)),
            _CLASS_FOR_KIND[row["kind"]],
            components=_component_values(row),
            audience=("*",),
        )
    for raw in snapshot.relations:
        if not isinstance(raw, Mapping):
            raise ValueError("snapshot_relation")
        subject, predicate, target = _relation_fields(raw)
        tx.relate(subject, predicate, target, audience=("*",))
    tx.commit()
    return engine


def _apply_change(tx, change: Change) -> int:
    """Apply one timeline Change and return the number of world operations."""
    if not isinstance(change, Change):
        raise TypeError("entry_change")
    audience = _audience(change.audience)
    if change.kind == "entity":
        if change.end or change.until is not None or change.key not in _CLASS_FOR_KIND:
            raise ValueError("world_entity_change")
        tx.create(change.subject, str(change.value), _CLASS_FOR_KIND[change.key],
                  audience=audience)
        return 1
    if change.kind == "component":
        # world196 has explicit transactions for current state.  An interval
        # or deletion needs a future event and cannot be silently flattened.
        if change.end or change.until is not None:
            raise ValueError("world_component_interval")
        tx.set_component(change.subject, change.key, change.value, audience=audience)
        return 1
    if change.kind == "relation":
        if change.until is not None:
            raise ValueError("world_relation_interval")
        if change.end:
            tx.end_relation(change.subject, change.key, str(change.value), audience=audience)
        else:
            tx.relate(change.subject, change.key, str(change.value), audience=audience)
        return 1
    raise ValueError("change_kind")


def _replay_entries(book: str, snapshot: CanonicalStateSnapshot,
                    entries: Iterable[Entry], draft: str) -> tuple[WorldEngine, dict[str, Any]]:
    """Replay entries into a detached engine and return the engine plus stats."""
    if not isinstance(entries, (tuple, list)):
        entries = tuple(entries)
    if not all(isinstance(item, Entry) for item in entries):
        raise TypeError("entries")
    engine = _base_engine(book, snapshot, draft)
    last_order = engine.state.last_order
    checked = 0
    applied = 0
    executed = 0
    previous_span = (-1, -1)
    expected_chapter = snapshot.head + 1
    for entry in entries:
        evidence = entry.evidence
        if evidence.book != book:
            raise ValueError("wrong_book")
        if evidence.chapter != expected_chapter:
            raise ValueError("wrong_chapter")
        # This verifies both direction and the original source digest.
        evidence.verify(draft)
        span = (evidence.start, evidence.end)
        if span < previous_span:
            raise ValueError("entry_order")
        previous_span = span
        if entry.pending_id is not None or entry.story is None:
            raise ValueError("unverified_world_entry")
        offset = evidence.end
        order = (evidence.chapter, max(offset, last_order[1] + 1)
                 if evidence.chapter == last_order[0] else offset)
        if order <= last_order:
            raise ValueError("entry_order")
        if not entry.changes:
            checked += 1
            continue
        tx = engine.begin(order, evidence, entry.origin)
        # An entry can introduce entities and refer to them in the same
        # evidence span. Materialize definitions before dependent operations.
        changes = sorted(entry.changes, key=lambda change: change.kind != "entity")
        count = 0
        for change in changes:
            if change.kind == "relation" and change.key == "持有" and not change.end:
                previous = engine.state.active_relations(change.subject, "持有")
                if previous and previous[0].object != change.value:
                    item = engine.state.entity(change.subject)
                    if item.component("transferable") is False:
                        raise ValueError("invalid_transfer")
            count += _apply_change(tx, change)
        # simulate executes the same graph validation as commit, while commit
        # atomically advances the detached engine only after simulation passes.
        tx.simulate()
        tx.commit()
        last_order = engine.state.last_order
        checked += 1
        applied += 1
        executed += count
    state = engine.state
    stats = {
        "book": book,
        "valid": True,
        "engine_version": state.version,
        "state_digest": state.digest(),
        "events_executed": applied,
        "bootstrap_events": len(state.events) - applied,
        "operations_executed": executed,
        "entries_checked": checked,
        "entities": len(state.entities),
        "active_relations": sum(1 for relation in state.relations.values()
                                 if relation.status == "active"),
        "entries_applied": applied,
    }
    return engine, stats


def replay_world(book: str, snapshot: CanonicalStateSnapshot,
                 entries: Iterable[Entry], draft: str) -> WorldEngine:
    """Build a detached object world from a canonical snapshot and entries.

    This is the read/try interface used by LitMind's world layer. It never
    touches a KnowledgeBase and raises before exposing a partially applied
    state. Callers may use ``WorldEngine.branch()`` for speculative branches.
    """
    engine, _ = _replay_entries(book, snapshot, entries, draft)
    return engine


def validate_world(book: str, snapshot: CanonicalStateSnapshot,
                   entries: Iterable[Entry], draft: str) -> dict[str, Any]:
    """Validate evidence-bound entries against a detached ``WorldEngine``.

    The function raises on malformed evidence or an illegal object operation.
    A successful result is plain JSON data and includes the actual replayed
    engine version, state digest, event count and operation count. Neither
    ``snapshot`` nor the caller's ``KnowledgeBase`` is mutated.
    """
    _, stats = _replay_entries(book, snapshot, entries, draft)
    return stats


__all__ = ["validate_world", "replay_world"]
