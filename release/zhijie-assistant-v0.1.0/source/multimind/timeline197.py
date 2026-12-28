"""Temporal read model over verified world196 changes, with separate character testimony.

Story ticks are relative to one book. A reading cut is (chapter, characters read).
Acquisition is a point on the story axis, not a database revision.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .world196 import (
    Entity, EventRecord, Evidence, Relation, _check_id, _component,
    _digest, _exclusive, _freeze, _location, _plain, _validate_graph,
)


def tick(value, label="story"):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError(label)
    return value


@dataclass(frozen=True)
class Change:
    """A world change. Default visibility is the privileged world view alone."""
    subject: str
    key: str
    value: object
    kind: Literal["component", "entity", "relation"] = "component"
    audience: tuple[str, ...] = ()
    reader: bool = False
    end: bool = False
    until: int | None = None
    acquired: tuple[tuple[str, int], ...] = ()

    def __post_init__(self):
        _check_id(self.subject, "subject")
        _check_id(self.key, "key")
        if self.kind not in ("entity", "component", "relation"):
            raise ValueError("change_kind")
        if self.subject == "*" or ":event:" in self.subject:
            raise ValueError("reserved_identity")
        if type(self.reader) is not bool or type(self.end) is not bool:
            raise ValueError("flags")
        if not isinstance(self.audience, (tuple, list)) or "*" in self.audience:
            raise ValueError("explicit_audience")
        object.__setattr__(self, "audience", tuple(sorted({_check_id(a, "actor") for a in self.audience})))
        object.__setattr__(self, "value", _freeze(self.value))
        # Delayed *verified* observation only. Testimony belongs to Memory.
        times = tuple((_check_id(a, "actor"), tick(t, "acquired")) for a, t in self.acquired)
        if len(dict(times)) != len(times) or not set(dict(times)).issubset(self.audience):
            raise ValueError("invalid_acquisition")
        object.__setattr__(self, "acquired", tuple(sorted(times)))
        if self.until is not None:
            tick(self.until, "until")
        if self.kind == "relation":
            _check_id(self.value, "relation_target")
        elif self.kind == "entity":
            if self.end or self.until is not None or self.key not in ("人物", "事物", "地点"):
                raise ValueError("entity_definition")
            _check_id(self.value, "label")


@dataclass(frozen=True)
class Memory:
    """Evidence of a mental state. Hearing a claim never modifies objective facts."""
    observer: str
    mode: str
    subject: str
    key: str
    value: object
    learned: int
    about: int | None = None
    speaker: str | None = None

    def __post_init__(self):
        for name in ("observer", "subject", "key"):
            _check_id(getattr(self, name), name)
        if self.mode not in {"听闻", "相信", "怀疑", "推测", "待核", "梦境", "亲历", "撤回", "意图"}:
            raise ValueError("memory_mode")
        if self.speaker is not None:
            _check_id(self.speaker, "speaker")
        tick(self.learned, "learned")
        if self.about is not None:
            tick(self.about, "about")
            if self.mode == "亲历" and self.about > self.learned:
                raise ValueError("future_observation")
        object.__setattr__(self, "value", _freeze(self.value))


@dataclass(frozen=True)
class Entry:
    evidence: Evidence
    story: int | None
    changes: tuple[Change, ...] = ()
    memories: tuple[Memory, ...] = ()
    origin: str = "reviewed"
    pending_id: str | None = None
    resolves: tuple[str, ...] = ()

    def __post_init__(self):
        if not isinstance(self.evidence, Evidence):
            raise TypeError("evidence")
        object.__setattr__(self, "changes", tuple(self.changes))
        object.__setattr__(self, "memories", tuple(self.memories))
        if self.story is not None:
            tick(self.story)
        if not self.changes and not self.memories:
            raise ValueError("empty_entry")
        _check_id(self.origin, "origin")
        if self.pending_id is not None:
            _check_id(self.pending_id, "pending_id")
            if self.memories:
                raise ValueError("unverified_memory")
        if not isinstance(self.resolves, (tuple, list)):
            raise ValueError("resolution_ids")
        object.__setattr__(self, "resolves", tuple(sorted({_check_id(i, "resolution") for i in self.resolves})))
        if self.resolves and (self.pending_id is not None or self.story is None or not self.changes):
            raise ValueError("unverified_resolution")
        for c in self.changes:
            if not isinstance(c, Change):
                raise TypeError("change")
            if c.until is not None and (self.story is None or c.until <= self.story):
                raise ValueError("empty_interval")
            if any(self.story is None or learned < self.story for _, learned in c.acquired):
                raise ValueError("premature_knowledge")
        for m in self.memories:
            if not isinstance(m, Memory):
                raise TypeError("memory")
            if self.story is not None and m.learned < self.story:
                raise ValueError("premature_knowledge")

    @classmethod
    def from_event(cls, event: EventRecord, story: int, *, witnesses: tuple[str, ...],
                   reader: bool = False, until: dict | None = None,
                   exclude: tuple[tuple[str, str], ...] = (), memories=()):
        """Import only this event's delta. Never re-date the full object snapshot.

        world196 '*' is confined to the supplied scene witnesses. Explicit private
        fields use their original audience. Their disclosure to a reader is separate.
        """
        changes = []
        def audience(members):
            return witnesses if "*" in members else members

        entities = {c.id: c for c in event.changes if isinstance(c, Entity)}
        edges = {(c.subject, c.predicate, c.object): c for c in event.changes if isinstance(c, Relation)}
        created = {op.values()["id"] for op in event.operations if op.kind == "create"}
        for entity in entities.values():
            if entity.id in created:
                changes.append(Change(entity.id, entity.kind, entity.label, "entity",
                                      audience(entity.audience), reader))
            for attr in entity.components:
                pair = (entity.id, attr.name)
                if attr.observed_at != event.order or pair in exclude:
                    continue
                if entity.id in created and attr.value is None:
                    continue  # Factory defaults are not evidence about an object.
                changes.append(Change(entity.id, attr.name, attr.value, "component",
                                      audience(attr.audience), reader, until=(until or {}).get(pair)))
        for edge in edges.values():
            members = audience(edge.audience)
            pair = (edge.subject, edge.predicate)
            if pair not in exclude:
                if edge.confidence != 1:
                    raise ValueError("unverified_relation")
                changes.append(Change(edge.subject, edge.predicate, edge.object, "relation",
                                      members, reader, edge.status == "ended", (until or {}).get(pair)))
        if any(op.kind == "reveal" for op in event.operations) and not memories:
            raise ValueError("reveal_needs_explicit_memory")
        return cls(event.evidence, story, tuple(changes), tuple(memories), event.id)


@dataclass
class View:
    """Detached view. No quotes, event IDs, audience lists, hashes or database versions."""
    entities: dict[str, Entity] = field(default_factory=dict)
    relations: dict[tuple, Relation] = field(default_factory=dict)
    memories: list[Memory] = field(default_factory=list)
    pending: list[Change] = field(default_factory=list)
    personal: bool = False

    def value(self, ident, key, default=None):
        card = self.entities.get(ident)
        return card.component(key, default) if card else default

    def targets(self, ident, predicate):
        return tuple(sorted(o for s, p, o in self.relations if (s, p) == (ident, predicate)))

    def location(self, ident):
        return _location(self.entities, self.relations, ident) if ident in self.entities else None

    def stance(self, ident, key):
        for m in reversed(self.memories):
            if (m.subject, m.key) == (ident, key) and m.mode in {"相信", "怀疑", "撤回", "待核"}:
                return None if m.mode == "撤回" else m
        return None

    def packet(self):
        """A serializable record for later role adapters, never an unfiltered source log."""
        def timing(record):
            t, learned = record.observed_at
            return {"as_of": t, **({"learned": learned} if self.personal else {})}

        return {
            "entities": {i: {"kind": e.kind, "label": e.label,
                             "components": {c.name: {"value": _plain(c.value), **timing(c)}
                                            for c in e.components}} for i, e in self.entities.items()},
            "relations": [{"subject": r.subject, "key": r.predicate, "target": r.object, **timing(r)}
                          for r in self.relations.values()],
            "memories": [_plain(m) for m in self.memories],
            "pending": [[c.subject, c.key, _plain(c.value), c.kind, c.end] for c in self.pending],
        }


def _check_simultaneous(updates):
    """Two incompatible assertions at the same tick need ordering or review."""
    seen, edges = {}, {}
    for t, c in updates:
        if c.kind == "entity":
            continue
        key = t, c.kind, c.subject, c.key, c.value if c.kind == "relation" else None
        asserted = (c.end, c.until, _digest(_plain(c.value)))
        if seen.setdefault(key, asserted) != asserted:
            raise ValueError("simultaneous_conflict")
        if c.kind == "relation" and not c.end:
            edge = Relation(c.subject, c.key, c.value, (t, 0))
            simultaneous = edges.setdefault(t, {})
            if key not in simultaneous and any(_exclusive(old, edge) for old in simultaneous.values()):
                raise ValueError("simultaneous_conflict")
            simultaneous[key] = edge


def project(entries, story: int, *, role: str, actor=None, validate=False):
    """Project a disclosure-filtered sequence. Apply stable ordering only within a tick."""
    tick(story)
    if role not in {"world", "actor", "reader"} or (role == "actor") != (actor is not None):
        raise ValueError("view_role")
    if role == "actor":
        _check_id(actor, "actor")
    view = View(personal=role == "actor")
    updates = []
    open_items = {}
    # Each event is filtered BEFORE applying changes. A secret termination must not
    # erase someone else's last observation. Hidden changes cannot affect ranking.
    for record in entries:
        t = record["story"]
        if t is not None and t > story:
            continue
        if record.get("pending_id") is not None:
            if role == "world":
                open_items[record["pending_id"]] = [Change(**c) for c in record["changes"]]
            continue
        if role == "world":
            for ticket in record.get("resolves", ()):
                open_items.pop(ticket, None)
        if role == "actor":
            for data in record["memories"]:
                if data["observer"] == actor and data["learned"] <= story:
                    view.memories.append(Memory(**data))
        for data in record["changes"]:
            if role == "reader" and not data["reader"]:
                continue
            if role == "actor":
                if actor not in data["audience"] or dict(data["acquired"]).get(actor, 0) > story:
                    continue
            change = Change(**data)
            if t is None:
                if role == "world":
                    view.pending.append(change)
            else:
                updates.append((t, change))

    for items in open_items.values():
        view.pending.extend(items)
    view.memories.sort(key=lambda m: m.learned)
    if validate:
        _check_simultaneous(updates)
    # Subject and target must both be known in the selected view.
    for t, c in updates:
        if c.kind == "entity":
            prior = view.entities.get(c.subject)
            if prior and (prior.label, prior.kind) != (c.value, c.key):
                raise ValueError("identity_conflict")
            view.entities[c.subject] = Entity(c.subject, c.value, c.key, c.key)

    if role == "actor":
        person = view.entities.get(actor)
        if not person or person.kind != "人物":
            raise ValueError("actor_unavailable")
        view.memories = [m for m in view.memories if m.subject in view.entities
                         and (m.speaker is None or m.speaker in view.entities)]

    for t, c in sorted(updates, key=lambda pair: pair[0]):
        if c.kind == "entity":
            continue
        entity = view.entities.get(c.subject)
        if not entity or (c.kind == "relation" and c.value not in view.entities):
            if validate:
                raise ValueError("missing_entity")
            continue
        # Expiry is itself a change. Never resurrect a superseded value at expiry.
        expired = c.until is not None and story >= c.until
        observed = (t, dict(c.acquired).get(actor, t) if view.personal else 0)
        if c.kind == "component":
            if expired or c.end:
                entity = entity.without_component(c.key)
            else:
                fact = _component(c.key, c.value, observed, None, ("*",))
                entity = entity.with_component(fact)
            view.entities[c.subject] = entity
        else:
            key = c.subject, c.key, c.value
            if c.end:
                view.relations.pop(key, None)
                continue
            edge = Relation(*key, observed)
            for k, old in tuple(view.relations.items()):
                if _exclusive(old, edge):
                    del view.relations[k]
            if not expired:
                view.relations[key] = edge

    if role == "world":
        _validate_graph(view.entities, view.relations)
    return view
