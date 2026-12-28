"""Versioned LitMind world engine.

This module is the first implementation of the world-model redesign.  It is
deliberately independent of the older world148/world152 experiments.  Natural
language models may propose operations, but only the typed transaction layer
can commit them.  The engine does not read a novel and it does not decide
whether a creative proposal is good.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass, replace
from functools import wraps
from hashlib import sha256
import json
import math
import re
from threading import RLock
from types import MappingProxyType
from typing import Any, Iterable, Mapping
from uuid import uuid4


KINDS = frozenset(("人物", "事物", "地点"))
BASE_CLASSES = {
    "person": "人物",
    "thing": "事物",
    "place": "地点",
}
_MISSING = object()


def _freeze(value):
    """Detach JSON inputs, including nested structures, from callers."""
    if isinstance(value, Mapping):
        return MappingProxyType({_check_id(k, "key"): _freeze(v) for k, v in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(map(_freeze, value))
    if value is None or type(value) in (str, bool, int) or (type(value) is float and math.isfinite(value)):
        return value
    raise ValueError("invalid_value")


def _plain(value):
    if is_dataclass(value):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)
                if not f.metadata.get("derived")}
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return list(map(_plain, value))
    return value


def _digest(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return sha256(raw.encode("utf8")).hexdigest()


def _members(values, name):
    if not isinstance(values, (tuple, list, set, frozenset)):
        raise ValueError(name)
    return tuple(sorted({_check_id(v, name) for v in values}))


def _check_id(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(name)
    return value


def _order(value: tuple[int, int] | list[int]) -> tuple[int, int]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError("event_order")
    if any(type(x) is not int or x < 0 for x in value):
        raise ValueError("event_order")
    return int(value[0]), int(value[1])


@dataclass(frozen=True)
class Evidence:
    """A source location supplied by the reading or rereading service."""

    book: str
    chapter: int
    start: int
    end: int
    quote: str
    digest: str = ""

    def __post_init__(self) -> None:
        _check_id(self.book, "evidence_book")
        if type(self.chapter) is not int or self.chapter < 1:
            raise ValueError("evidence_chapter")
        if type(self.start) is not int or type(self.end) is not int:
            raise ValueError("evidence_offset")
        if (self.start < 0 or not isinstance(self.quote, str) or not self.quote.strip()
                or self.end != self.start + len(self.quote)):
            raise ValueError("evidence_range")
        if self.digest and not re.fullmatch("[0-9a-f]{64}", self.digest):
            raise ValueError("evidence_digest")

    @classmethod
    def from_text(cls, book: str, chapter: int, start: int, quote: str,
                  source_text: str | None = None) -> "Evidence":
        if source_text is not None and source_text[start:start + len(quote)] != quote:
            raise ValueError("evidence_mismatch")
        digest = sha256(source_text.encode("utf8")).hexdigest() if source_text is not None else ""
        return cls(book, chapter, start, start + len(quote), quote, digest)

    def verify(self, source_text: str) -> None:
        if not self.digest or self != Evidence.from_text(
                self.book, self.chapter, self.start, self.quote, source_text):
            raise ValueError("evidence_mismatch")


@dataclass(frozen=True)
class Component:
    name: str
    value: Any
    observed_at: tuple[int, int]
    source: Evidence | None = None
    audience: tuple[str, ...] = ("*",)

    def __post_init__(self) -> None:
        _check_id(self.name, "component_name")
        _order(self.observed_at)
        if not isinstance(self.audience, tuple) or not self.audience:
            raise ValueError("component_audience")


@dataclass(frozen=True)
class Entity:
    """An identity card with composable state, not a closed inheritance tree."""

    id: str
    label: str
    kind: str
    class_name: str
    aliases: tuple[str, ...] = ()
    components: tuple[Component, ...] = ()
    active: bool = True
    audience: tuple[str, ...] = ("*",)

    def __post_init__(self) -> None:
        _check_id(self.id, "entity_id")
        _check_id(self.label, "entity_label")
        if self.kind not in KINDS:
            raise ValueError("entity_kind")
        _check_id(self.class_name, "class_name")
        if not isinstance(self.aliases, tuple) or any(not isinstance(x, str) or not x for x in self.aliases):
            raise ValueError("aliases")
        if len({c.name for c in self.components}) != len(self.components):
            raise ValueError("duplicate_component")

    def component(self, name: str, default: Any = None) -> Any:
        for item in self.components:
            if item.name == name:
                return item.value
        return default

    def has_component(self, name: str) -> bool:
        return any(item.name == name for item in self.components)

    def with_component(self, item: Component) -> "Entity":
        old = {x.name: x for x in self.components}
        old[item.name] = item
        return replace(self, components=tuple(old[k] for k in sorted(old)))

    def without_component(self, name: str) -> "Entity":
        return replace(self, components=tuple(x for x in self.components if x.name != name))


@dataclass(frozen=True)
class Relation:
    subject: str
    predicate: str
    object: str
    observed_at: tuple[int, int]
    source: Evidence | None = None
    confidence: float = 1.0
    audience: tuple[str, ...] = ("*",)
    status: str = "active"

    def __post_init__(self) -> None:
        for value, name in ((self.subject, "relation_subject"),
                            (self.predicate, "relation_predicate"),
                            (self.object, "relation_object")):
            _check_id(value, name)
        _order(self.observed_at)
        if type(self.confidence) not in (float, int) or not 0 <= self.confidence <= 1:
            raise ValueError("relation_confidence")
        if self.status not in ("active", "ended"):
            raise ValueError("relation_status")
        if not isinstance(self.audience, tuple) or not self.audience:
            raise ValueError("relation_audience")


@dataclass(frozen=True)
class Operation:
    kind: str
    data: tuple[tuple[str, Any], ...]

    @classmethod
    def make(cls, kind: str, **data: Any) -> "Operation":
        if kind not in {"create", "component", "relation", "end_relation", "reveal"}:
            raise ValueError("operation_kind")
        return cls(kind, tuple(sorted(_freeze(data).items())))

    def values(self) -> dict[str, Any]:
        return dict(self.data)


@dataclass(frozen=True)
class EventRecord:
    id: str
    label: str
    order: tuple[int, int]
    evidence: Evidence
    operations: tuple[Operation, ...]
    version: int
    branch: str
    # Derived entirely from the event during replay. Exclude from the saved log.
    changes: tuple[Entity | Relation, ...] = field(default=(), repr=False, metadata={"derived": True})

    @property
    def kind(self) -> str:
        return "事件"


@dataclass(frozen=True)
class WorldState:
    book: str
    version: int = 0
    entities: Mapping[str, Entity] = field(default_factory=dict)
    relations: Mapping[tuple[str, str, str], Relation] = field(default_factory=dict)
    knowledge: Mapping[str, frozenset[str]] = field(default_factory=dict)
    events: tuple[EventRecord, ...] = ()
    last_order: tuple[int, int] = (-1, -1)
    baseline: tuple[Entity | Relation, ...] = ()

    def __post_init__(self) -> None:
        _check_id(self.book, "book")
        if self.version != len(self.events):
            raise ValueError("version_events")
        for attr in ("entities", "relations", "knowledge"):
            object.__setattr__(self, attr, MappingProxyType(dict(getattr(self, attr))))

    def entity(self, ident: str) -> Entity:
        try:
            return self.entities[ident]
        except KeyError as exc:
            raise ValueError("unknown_entity") from exc

    def active_relations(self, subject: str | None = None, predicate: str | None = None) -> tuple[Relation, ...]:
        return tuple(r for r in self.relations.values()
                     if r.status == "active" and (subject is None or r.subject == subject)
                     and (predicate is None or r.predicate == predicate))

    def location(self, ident: str) -> str | None:
        """Resolve a person, cargo or passenger to a known place, if any."""
        return _location(self.entities, self.relations, ident)

    def digest(self) -> str:
        return _digest(dict(book=self.book, version=self.version, order=self.last_order,
                            entities=_plain(self.entities),
                            relations=[_plain(self.relations[k]) for k in sorted(self.relations)],
                            knowledge={k: sorted(v) for k, v in self.knowledge.items()}))

    def visible(self, observer: str | None = None) -> "WorldView":
        if observer is not None:
            _require_entity(self.entities, observer, kind="人物")
        # Filtering only the final state discloses private changes by disappearance.
        # Reconstruct last observations, never attach unfiltered evidence to them.
        entities, relations = {}, {}
        # Project the original cards first, never the final state: a later
        # private update must not erase or reveal an earlier observation.
        from itertools import chain
        for changes in chain((self.baseline,), (event.changes for event in self.events)):
            for change in changes:
                if not _audience_allows(change.audience, observer):
                    continue
                if isinstance(change, Entity):
                    prior = entities.get(change.id)
                    observed = {c.name: c for c in prior.components} if prior else {}
                    for c in change.components:
                        if _audience_allows(c.audience, observer):
                            observed[c.name] = replace(c, source=None, audience=("*",))
                    entities[change.id] = replace(change, audience=("*",),
                                                  components=tuple(observed[k] for k in sorted(observed)))
                elif change.subject in entities and change.object in entities:
                    key = change.subject, change.predicate, change.object
                    if change.status == "ended":
                        relations.pop(key, None)
                    else:
                        # Newer visible observations supersede obsolete local assumptions.
                        for k, old in tuple(relations.items()):
                            if _exclusive(old, change):
                                del relations[k]
                        relations[key] = replace(change, source=None, audience=("*",))
        known = frozenset(self.knowledge.get(observer, frozenset())) if observer else frozenset()
        return WorldView(self.book, self.version, MappingProxyType(entities),
                         MappingProxyType(relations), known, self.last_order)

    def apply(self, event: EventRecord, factory: "ClassFactory") -> "WorldState":
        if event.version != self.version + 1:
            raise ValueError("event_version")
        if event.order <= self.last_order:
            raise ValueError("event_order")
        if event.evidence.book != self.book:
            raise ValueError("wrong_book")
        if self.events and event.evidence.chapter < self.events[-1].evidence.chapter:
            raise ValueError("chapter_order")
        if not event.operations or event.id != _event_id(self.book, event.branch, event.version):
            raise ValueError("invalid_event")
        entities = dict(self.entities)
        relations = dict(self.relations)
        knowledge = dict(self.knowledge)
        for operation in event.operations:
            _apply_operation(self, entities, relations, knowledge, operation, event.order, event.evidence, factory)
        _validate_graph(entities, relations)
        edits = {}
        for operation in event.operations:
            d = operation.values()
            if operation.kind in ("create", "component"):
                edits[d["id"]] = entities[d["id"]]
            elif operation.kind in ("relation", "end_relation"):
                key = d["subject"], d["predicate"], d["object"]
                edits[key] = relations[key]
        event = replace(event, changes=tuple(edits.values()))
        return WorldState(self.book, event.version, entities, relations, knowledge,
                          self.events + (event,), event.order, self.baseline)


@dataclass(frozen=True)
class WorldView:
    book: str
    version: int
    entities: Mapping[str, Entity]
    relations: Mapping[tuple[str, str, str], Relation]
    known_events: frozenset[str]
    last_order: tuple[int, int]

    def location(self, ident: str) -> str | None:
        return _location(self.entities, self.relations, ident)


@dataclass(frozen=True)
class ClassSpec:
    name: str
    base: str
    kind: str
    components: tuple[str, ...] = ()
    methods: tuple[str, ...] = ()
    since: int = 0


class ClassFactory:
    """A safe class registry.  Inheritance is metadata and component composition."""

    def __init__(self) -> None:
        self._specs: dict[str, ClassSpec] = {
            name: ClassSpec(name, "", kind) for name, kind in BASE_CLASSES.items()
        }

    @property
    def specs(self):
        return MappingProxyType(self._specs)

    def snapshot(self) -> tuple[dict[str, object], ...]:
        """Return a JSON-friendly, read-only view for LitMind inputs.

        The neural model may inspect the currently available class vocabulary
        and inherited components, but it must never receive the factory
        object itself.  Returning plain dictionaries also makes this packet
        safe to cache with a chapter manifest.
        """
        return tuple({
            "name": spec.name,
            "base": spec.base,
            "kind": spec.kind,
            "components": list(spec.components),
            "methods": list(spec.methods),
            "since": spec.since,
        } for spec in self._specs.values())

    def clone(self, end=None):
        factory = ClassFactory()
        factory._specs = {k: s for k, s in self._specs.items() if end is None or s.since <= end}
        return factory

    def define(self, name: str, base: str = "thing", *, components: Iterable[str] = (),
               methods: Iterable[str] = (), since: int = 0) -> ClassSpec:
        _check_id(name, "class_name")
        if name in self.specs:
            raise ValueError("class_exists")
        if base not in self.specs:
            raise ValueError("unknown_base_class")
        parent = self.specs[base]
        if type(since) is not int or since < parent.since:
            raise ValueError("class_version")
        comps = tuple(sorted(set(parent.components).union(_members(components, "components"))))
        meths = tuple(sorted(set(parent.methods).union(_members(methods, "methods"))))
        if set(meths) - {"open", "close", "put", "take"}:
            raise ValueError("unknown_method")
        if meths and (parent.kind != "事物" or not {"container", "open"} <= set(comps)):
            raise ValueError("method_components")
        spec = ClassSpec(name, base, parent.kind, comps, meths, since)
        self._specs[name] = spec
        return spec

    def resolve(self, name: str) -> ClassSpec:
        if name not in self.specs:
            raise ValueError("unknown_class")
        return self.specs[name]

    def inherited(self, name: str) -> tuple[str, ...]:
        return self.resolve(name).components

    def kind(self, name: str) -> str:
        return self.resolve(name).kind


def _require_entity(entities: Mapping[str, Entity], ident: str, *, kind: str | None = None) -> Entity:
    try:
        entity = entities[ident]
    except KeyError as exc:
        raise ValueError("unknown_entity") from exc
    if not entity.active:
        raise ValueError("inactive_entity")
    if kind is not None and entity.kind != kind:
        raise ValueError("wrong_entity_kind")
    return entity


def _audience_allows(audience: tuple[str, ...], observer: str | None) -> bool:
    return "*" in audience or (observer is not None and observer in audience)


def _event_id(book, branch, version):
    return f"{book}:{branch}:event:{version}"


def _audience(entities, values):
    result = _members(values, "audience")
    if not result or ("*" in result and result != ("*",)):
        raise ValueError("audience")
    for ident in result:
        if ident != "*":
            _require_entity(entities, ident, kind="人物")
    return result


# The direction is item -> holder, passenger -> carrier, person -> body.
# Other fictional relations remain open to new predicates.
_SPATIAL = {"位于", "乘坐", "置于", "持有"}
_UNIQUE = _SPATIAL | {"使用身体", "所有者", "部件属于"}


def _exclusive(old, new):
    if old.subject == new.subject:
        if old.predicate in _SPATIAL and new.predicate in _SPATIAL:
            return True
        if old.predicate == new.predicate and new.predicate in _UNIQUE:
            return True
    return old.object == new.object and old.predicate == new.predicate == "使用身体"


def _parents(relations):
    parents = {}
    for r in relations.values():
        if r.status == "active" and r.predicate in _SPATIAL:
            if r.subject in parents:
                raise ValueError("multiple_locations")
            parents[r.subject] = r.object
    for r in relations.values():
        if r.status == "active" and r.predicate == "使用身体":
            parents.setdefault(r.subject, r.object)
    return parents


def _check_cycles(parents, error):
    checked = set()
    for node in parents:
        path = set()
        while node in parents and node not in checked:
            if node in path:
                raise ValueError(error)
            path.add(node)
            node = parents[node]
        checked.update(path)


def _validate_graph(entities, relations):
    _check_cycles(_parents(relations), "spatial_cycle")
    _check_cycles({r.subject: r.object for r in relations.values()
                   if r.status == "active" and r.predicate == "部件属于"}, "part_cycle")
    counts = {}
    for r in relations.values():
        if r.status == "active":
            _check_relation(entities[r.subject], r.predicate, entities[r.object])
        if r.status == "active" and r.predicate == "置于":
            counts[r.object] = counts.get(r.object, 0) + 1
    for ident, count in counts.items():
        capacity = entities[ident].component("capacity")
        if capacity is not None and count > capacity:
            raise ValueError("capacity_exceeded")
    for obj in entities.values():
        if obj.component("open") and obj.component("locked"):
            raise ValueError("locked_open")


def _location(entities, relations, ident):
    parents = _parents(relations)
    seen = set()
    while _require_entity(entities, ident).kind != "地点":
        # Incomplete personal observations can be inconsistent across time.
        if ident in seen or ident not in parents:
            return None
        seen.add(ident)
        ident = parents[ident]
    return ident


def _check_relation(a, predicate, b):
    if a.id == b.id and predicate in _UNIQUE:
        raise ValueError("self_relation")
    if predicate in ("持有", "所有者") and (a.kind, b.kind) != ("事物", "人物"):
        raise ValueError("wrong_entity_kind")
    if predicate == "部件属于" and (a.kind, b.kind) != ("事物", "事物"):
        raise ValueError("wrong_entity_kind")
    if predicate == "使用身体" and (a.kind != "人物" or b.kind != "事物" or b.component("body") is not True):
        raise ValueError("invalid_body")
    if predicate == "位于" and b.kind != "地点":
        raise ValueError("invalid_place")
    if predicate == "乘坐" and (a.kind != "人物" or b.kind != "事物" or b.component("carrier") is not True):
        raise ValueError("invalid_carrier")
    if predicate == "置于" and (a.kind != "事物" or b.kind != "事物" or b.component("container") is not True):
        raise ValueError("invalid_container")


def _component(name, value, order, evidence, audience):
    if name == "capacity" and value is not None and (type(value) is not int or value < 0):
        raise ValueError("capacity")
    if name in {"body", "carrier", "container", "open", "locked", "transferable"}:
        if value is not None and type(value) is not bool:
            raise ValueError("component_type")
    return Component(name, value, order, evidence, audience)


def _apply_operation(base: WorldState, entities: dict[str, Entity],
                     relations: dict[tuple[str, str, str], Relation],
                     knowledge: dict[str, frozenset[str]], operation: Operation,
                     order: tuple[int, int], evidence: Evidence,
                     factory: ClassFactory) -> None:
    data = operation.values()
    if operation.kind == "create":
        ident = _check_id(data.get("id", ""), "entity_id")
        if ident == "*" or ident in entities or ":event:" in ident:
            raise ValueError("identity_collision")
        class_name = data.get("class_name", "thing")
        spec = factory.resolve(class_name)
        if spec.since > base.version:
            raise ValueError("class_version")
        label = _check_id(data.get("label", ""), "entity_label")
        aliases = _members(data.get("aliases", ()), "aliases")
        # Unknown states (e.g. open) start at None, never assume an unlocked container.
        comps = {k: True if k in ("container", "body", "carrier") else None for k in spec.components}
        comps.update(data.get("components", {}))
        # A new person may see their own identity at the creation tick.
        # Validate all other observers against the pre-existing world.
        observers = data.get("audience", ("*",))
        if spec.kind == "人物" and tuple(observers) == (ident,):
            audience = (ident,)
        else:
            audience = _audience(entities, observers)
        entities[ident] = Entity(ident, label, spec.kind, class_name, aliases, tuple(
            _component(k, comps[k], order, evidence, audience) for k in sorted(comps)
        ), audience=audience)
        return
    if operation.kind == "component":
        ident = data.get("id")
        entity = _require_entity(entities, ident)
        name = _check_id(data.get("name", ""), "component_name")
        prior = next((c for c in entity.components if c.name == name), None)
        old = prior.value if prior else None
        if "expected" in data and old != data["expected"]:
            raise ValueError("component_precondition")
        default = prior.audience if prior else entity.audience
        audience = _audience(entities, data.get("audience", default))
        entities[ident] = entity.with_component(_component(name, data["value"], order, evidence, audience))
        return
    if operation.kind in ("relation", "end_relation"):
        subject = _check_id(data.get("subject", ""), "relation_subject")
        obj = _check_id(data.get("object", ""), "relation_object")
        predicate = _check_id(data.get("predicate", ""), "relation_predicate")
        a = _require_entity(entities, subject)
        b = _require_entity(entities, obj)
        key = (subject, predicate, obj)
        if operation.kind == "end_relation":
            prior = relations.get(key)
            if prior is None or prior.status != "active":
                raise ValueError("relation_not_active")
            audience = _audience(entities, data.get("audience", prior.audience))
            relations[key] = replace(prior, status="ended", audience=audience,
                                     observed_at=order, source=evidence)
            return
        _check_relation(a, predicate, b)
        for prior in relations.values():
            if prior.status != "active" or prior.predicate != predicate:
                continue
            if prior.subject == subject and (predicate in _UNIQUE or prior.object == obj):
                raise ValueError("relation_conflict")
            if predicate == "使用身体" and prior.object == obj:
                raise ValueError("body_in_use")
        confidence = data.get("confidence", 1.0)
        audience = _audience(entities, data.get("audience", ("*",)))
        relations[key] = Relation(subject, predicate, obj, order, evidence, confidence, audience)
        return
    if operation.kind == "reveal":
        observer = _check_id(data.get("observer", ""), "observer")
        event_id = _check_id(data.get("event_id", ""), "event_id")
        _require_entity(entities, observer, kind="人物")
        if not any(e.id == event_id for e in base.events):
            raise ValueError("unknown_event")
        knowledge[observer] = knowledge.get(observer, frozenset()) | {event_id}
        return
    raise ValueError("operation_kind")


def _transaction_step(method):
    """A rejected command invalidates the batch, including preceding writes."""
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if self._closed:
            raise ValueError("transaction_closed")
        try:
            return method(self, *args, **kwargs)
        except Exception:
            self.rollback()
            raise
    return guarded


class Transaction:
    """Stage each change once. Only a complete event can become visible."""

    def __init__(self, engine: "WorldEngine", order: tuple[int, int], evidence: Evidence, label: str):
        self.engine = engine
        self._base = engine.state
        self.order = _order(order)
        self.evidence = evidence
        self.label = _check_id(label, "event_label")
        self._ops: list[Operation] = []
        self._entities = dict(self._base.entities)
        self._relations = dict(self._base.relations)
        self._knowledge = dict(self._base.knowledge)
        self._closed = False

    def rollback(self):
        self._closed = True
        self._ops.clear()
        self._entities.clear()
        self._relations.clear()
        self._knowledge.clear()

    def _record(self, kind, **data):
        op = Operation.make(kind, **data)
        _apply_operation(self._base, self._entities, self._relations, self._knowledge,
                         op, self.order, self.evidence, self.engine.factory)
        self._ops.append(op)
        return self

    @_transaction_step
    def create(self, ident: str, label: str, class_name: str = "thing", *,
               aliases=(), components=None, audience=("*",)) -> "Transaction":
        return self._record("create", id=ident, label=label, class_name=class_name,
                            aliases=aliases, components=dict(components or {}), audience=audience)

    @_transaction_step
    def set_component(self, ident: str, name: str, value: Any, *, expected: Any = _MISSING,
                      audience=None) -> "Transaction":
        data = dict(id=ident, name=name, value=value)
        if audience is not None:
            data["audience"] = audience
        if expected is not _MISSING:
            data["expected"] = expected
        return self._record("component", **data)

    @_transaction_step
    def relate(self, subject: str, predicate: str, obj: str, *,
               confidence: float = 1.0, audience=("*",)) -> "Transaction":
        return self._record("relation", subject=subject, predicate=predicate,
                            object=obj, confidence=confidence, audience=audience)

    @_transaction_step
    def end_relation(self, subject: str, predicate: str, obj: str, *, audience=None) -> "Transaction":
        data = dict(subject=subject, predicate=predicate, object=obj)
        if audience is not None:
            data["audience"] = audience
        return self._record("end_relation", **data)

    @_transaction_step
    def reveal(self, observer: str, event_id: str) -> "Transaction":
        # Awareness of an event is not permission to see its full source or private facts.
        return self._record("reveal", observer=observer, event_id=event_id)

    def _edge(self, subject, predicate):
        return next((r for r in self._relations.values() if r.subject == subject
                     and r.predicate == predicate and r.status == "active"), None)

    @_transaction_step
    def transfer(self, item: str, source: str, target: str) -> "Transaction":
        obj = _require_entity(self._entities, item, kind="事物")
        for person in (source, target):
            _require_entity(self._entities, person, kind="人物")
        if source == target or obj.component("transferable") is False:
            raise ValueError("invalid_transfer")
        current = self._edge(item, "持有")
        if not current:
            raise ValueError("unknown_holder")
        if current.object != source:
            raise ValueError("wrong_holder")
        self.end_relation(item, "持有", source)
        return self.relate(item, "持有", target, audience=current.audience)

    @_transaction_step
    def swap_bodies(self, first: str, second: str) -> "Transaction":
        if first == second:
            raise ValueError("same_person")
        a, b = (self._edge(person, "使用身体") for person in (first, second))
        if not a or not b:
            raise ValueError("unknown_body")
        self.end_relation(first, "使用身体", a.object)
        self.end_relation(second, "使用身体", b.object)
        self.relate(first, "使用身体", b.object, audience=a.audience)
        return self.relate(second, "使用身体", a.object, audience=b.audience)

    @_transaction_step
    def move(self, ident: str, origin: str, destination: str) -> "Transaction":
        current = self._edge(ident, "位于")
        if not current or current.object != origin or origin == destination:
            raise ValueError("wrong_origin")
        self.end_relation(ident, "位于", origin)
        return self.relate(ident, "位于", destination, audience=current.audience)

    @_transaction_step
    def container(self, method: str, actor: str, box: str, item: str | None = None) -> "Transaction":
        """Execute a permitted method. Raw observations are a separate, trusted input."""
        obj = _require_entity(self._entities, box, kind="事物")
        _require_entity(self._entities, actor, kind="人物")
        if method not in self.engine.factory.resolve(obj.class_name).methods:
            raise ValueError("method_not_allowed")
        holder = self._edge(box, "持有")
        if not holder or holder.object != actor or obj.component("container") is not True:
            raise ValueError("box_inaccessible")
        if method in ("open", "close"):
            if item is not None or (method == "open" and obj.component("locked") is True):
                raise ValueError("invalid_switch")
            return self.set_component(box, "open", method == "open", expected=method == "close")
        if obj.component("open") is not True or obj.component("locked") is True:
            raise ValueError("box_not_open")
        if method == "put":
            old, origin, new, target = "持有", actor, "置于", box
        else:
            old, origin, new, target = "置于", box, "持有", actor
        edge = self._edge(item, old)
        if not edge or edge.object != origin:
            raise ValueError("wrong_origin")
        self.end_relation(item, old, origin)
        return self.relate(item, new, target, audience=edge.audience)

    @_transaction_step
    def simulate(self) -> WorldState:
        if not self._ops:
            raise ValueError("empty_transaction")
        version = self._base.version + 1
        branch = self.engine.branch_id
        event = EventRecord(_event_id(self._base.book, branch, version), self.label, self.order,
                            self.evidence, tuple(self._ops), version, branch)
        # Re-evaluate from the immutable base so replay and commit always run the same checks.
        return self._base.apply(event, self.engine.factory)

    @_transaction_step
    def commit(self) -> EventRecord:
        with self.engine._lock:
            if self._base is not self.engine.state:
                raise ValueError("stale_transaction")
            state = self.simulate()
            self.engine._state = state
            self._closed = True
            return state.events[-1]


class WorldEngine:
    """One append-only branch. The shared prefix is immutable, class registries are local."""

    def __init__(self, book: str, *, factory: ClassFactory | None = None,
                 state: WorldState | None = None, narrative_plan=None) -> None:
        self._lock = RLock()
        self.factory = factory.clone() if factory else ClassFactory()
        self._state = state or WorldState(book)
        self.branch_id = uuid4().hex
        # Authorial route plan is a read-only control layer beside factual
        # world state. Planned events never enter the append-only event log.
        self.narrative_plan = narrative_plan
        if self.state.book != book:
            raise ValueError("wrong_book")

    @classmethod
    def from_abstract_context(cls, context: Mapping[str, Any]) -> "WorldEngine":
        """Create a read-only world baseline from summary/cards only.

        This is the Qwen generation path.  It intentionally rejects raw source
        and evidence fields.  Cards are materialized as the current abstract
        state, with no append-only event claimed as a verified fact.  Later
        chapter changes still use the normal evidence-aware transaction path
        when a caller explicitly chooses it.
        """
        if not isinstance(context, Mapping):
            raise TypeError("abstract_context")
        forbidden = {"source_text", "quote", "evidence", "证据", "原文", "start", "end"}
        if forbidden.intersection(context):
            raise ValueError("raw_evidence_not_allowed_in_abstract_context")
        book = _check_id(str(context.get("book", "")), "book")
        chapter = context.get("chapter", 0)
        if type(chapter) is not int or chapter < 0:
            raise ValueError("abstract_chapter")
        entities: dict[str, Entity] = {}
        category_map = (("entity_cards", None), ("object_cards", "事物"),
                        ("place_cards", "地点"))
        class_map = {"人物": "person", "事物": "thing", "地点": "place"}
        for field_name, forced_kind in category_map:
            rows = context.get(field_name, {})
            if not isinstance(rows, Mapping):
                raise TypeError(field_name)
            for raw_id, raw in rows.items():
                if not isinstance(raw, Mapping):
                    raise TypeError(field_name + "_card")
                ident = _check_id(str(raw.get("id", raw_id)), "abstract_entity_id")
                kind = forced_kind or str(raw.get("kind", "人物"))
                if kind not in KINDS:
                    raise ValueError("abstract_entity_kind")
                label = _check_id(str(raw.get("label", raw.get("canonical", ident))),
                                  "abstract_entity_label")
                aliases = _members(raw.get("aliases", ()), "abstract_aliases")
                components = []
                raw_components = raw.get("components", {})
                if isinstance(raw_components, Mapping):
                    for name, value in raw_components.items():
                        audience = raw.get("component_audience", {}).get(name, ("*",))
                        components.append(Component(str(name), value, (chapter, 0), None,
                                                    _members(audience, "component_audience")))
                entities[ident] = Entity(
                    ident, label, kind, class_map[kind], aliases,
                    tuple(components), True, _members(raw.get("audience", ("*",)), "audience"))
        relations = {}
        for row in context.get("initial_relations", ()):
            key = (row["subject"], row["key"], row["target"])
            relations[key] = Relation(*key, (chapter, 0),
                                      audience=_members(row.get("audience", ("*",)), "audience"))
        if relations:
            _validate_graph(entities, relations)
        state = WorldState(book, entities=entities, relations=relations,
                           baseline=(*entities.values(), *relations.values()))
        engine = cls(book, state=state,
                     narrative_plan=context.get("timeline"))
        engine._abstract_context = dict(context)
        engine._abstract_baseline = engine.state
        engine.abstract_context_chapter = chapter
        return engine

    def abstract_context(self) -> dict[str, Any] | None:
        """Return the detached summary/card package loaded for Qwen."""
        value = getattr(self, "_abstract_context", None)
        return dict(value) if isinstance(value, Mapping) else None

    def update_abstract_context(self, context: Mapping[str, Any]) -> "WorldEngine":
        """Replace the abstract baseline with the next compressed world pack.

        This method is for the evidence-free Qwen loop.  It refuses to mix an
        abstract replacement with an append-only evidence event log.  The
        complete compressed packet is the source of the next read-only world
        state, so no original chapter text is required here.
        """
        if self.state.events:
            raise ValueError("abstract_update_after_evidence_events")
        next_engine = type(self).from_abstract_context(context)
        self.factory = next_engine.factory
        self._state = next_engine.state
        self.narrative_plan = next_engine.narrative_plan
        self._abstract_context = dict(next_engine._abstract_context)
        self._abstract_baseline = next_engine._abstract_baseline
        self.abstract_context_chapter = next_engine.abstract_context_chapter
        return self

    @property
    def state(self) -> WorldState:
        return self._state

    def define_class(self, name: str, base: str = "thing", *,
                     components: Iterable[str] = (), methods: Iterable[str] = ()) -> ClassSpec:
        with self._lock:
            return self.factory.define(name, base, components=components, methods=methods,
                                       since=self.state.version)

    def begin(self, order: tuple[int, int], evidence: Evidence, label: str) -> Transaction:
        with self._lock:
            if evidence.book != self.state.book:
                raise ValueError("wrong_book")
            if _order(order) <= self.state.last_order:
                raise ValueError("event_order")
            return Transaction(self, order, evidence, label)

    def branch(self) -> "WorldEngine":
        with self._lock:
            child = WorldEngine(self.state.book, factory=self.factory, state=self.state,
                                narrative_plan=self.narrative_plan)
            if hasattr(self, "_abstract_context"):
                child._abstract_context = dict(self._abstract_context)
                child._abstract_baseline = self._abstract_baseline
                child.abstract_context_chapter = getattr(self, "abstract_context_chapter", 0)
            return child

    def route_for_chapter(self, chapter: int):
        """Return the current authorial route slice without mutating facts."""
        if self.narrative_plan is None:
            return None
        getter = getattr(self.narrative_plan, "slice_for_chapter", None)
        return getter(chapter) if callable(getter) else None

    def replay(self, end: int | None = None) -> "WorldEngine":
        with self._lock:
            if end is None:
                end = self.state.version
            if type(end) is not int or not 0 <= end <= self.state.version:
                raise ValueError("replay_end")
            state = getattr(self, "_abstract_baseline", WorldState(self.state.book))
            for event in self.state.events[:end]:
                state = state.apply(event, self.factory)
            return WorldEngine(self.state.book, factory=self.factory.clone(end), state=state,
                               narrative_plan=self.narrative_plan)

    def export_log(self) -> dict:
        """Portable, privileged log. Never pass this to a character or to the writer."""
        with self._lock:
            payload = dict(format="world196.1", book=self.state.book,
                           classes=[_plain(s) for k, s in self.factory.specs.items() if k not in BASE_CLASSES],
                           events=_plain(self.state.events), state_digest=self.state.digest())
            return dict(payload=payload, checksum=_digest(payload))

    @classmethod
    def restore(cls, book: str, log: dict) -> "WorldEngine":
        """Recompute state from a local log. The checksum detects accidental edits, not forgery."""
        data = log["payload"]
        if log["checksum"] != _digest(data) or data["format"] != "world196.1":
            raise ValueError("log_checksum")
        if data["book"] != book:
            raise ValueError("wrong_book")
        engine = cls(book)
        for spec in data["classes"]:
            definition = engine.factory.define(spec["name"], spec["base"], since=spec["since"],
                                               components=spec["components"], methods=spec["methods"])
            if definition.since > len(data["events"]):
                raise ValueError("class_version")
            if spec != _plain(definition):
                raise ValueError("class_mismatch")
        for record in data["events"]:
            ops = tuple(Operation.make(op["kind"], **dict(op["data"])) for op in record["operations"])
            event = EventRecord(record["id"], _check_id(record["label"], "event_label"),
                                _order(record["order"]), Evidence(**record["evidence"]), ops,
                                record["version"], _check_id(record["branch"], "branch"))
            engine._state = engine.state.apply(event, engine.factory)
        if engine.state.digest() != data["state_digest"]:
            raise ValueError("state_mismatch")
        return engine
