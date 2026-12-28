"""Canonical world boundary for the multi-mind architecture.

This module is the only model-facing path to world state. ``WorldInterface``
is an in-memory speculative branch. ``UnifiedWorldInterface`` adds the dynamic
KnowledgeBase boundary and the LitMind neural analysis stage. Coordinator is
allowed to commit only a validated WorldSubmission.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Iterable, Mapping

from .knowledge197 import KnowledgeBase
from .production.contracts import CanonicalStateSnapshot, LedgerClaim
from .production.engine import replay_world, validate_world
from .production.ledger import build_entries
from .production.state import snapshot_from_kb, snapshot_from_view_packet
from .timeline197 import Entry
from .world196 import WorldEngine, _plain


def _packet(engine: WorldEngine, *, branch: str, observer: str | None = None) -> dict[str, Any]:
    view = engine.state.visible(observer)
    entities = {}
    for ident, entity in view.entities.items():
        entities[ident] = {
            "id": ident, "kind": entity.kind, "label": entity.label,
            "class_name": entity.class_name, "aliases": list(entity.aliases),
            "components": {component.name: _plain(component.value)
                           for component in entity.components},
        }
    relations = [{"subject": row.subject, "predicate": row.predicate,
                  "object": row.object, "status": row.status,
                  "observed_at": list(row.observed_at)}
                 for row in view.relations.values()]
    return {"book": engine.state.book, "branch": branch,
            "version": engine.state.version, "digest": engine.state.digest(),
            "entities": entities, "relations": relations,
            "known_events": sorted(view.known_events),
            "last_order": list(view.last_order)}


@dataclass(frozen=True)
class WorldTrial:
    valid: bool
    branch: str
    entries: tuple[Entry, ...]
    stats: Mapping[str, Any]
    state: Mapping[str, Any]

    def to_dict(self):
        return {"valid": self.valid, "branch": self.branch,
                "entries": len(self.entries), "stats": dict(self.stats),
                "state": dict(self.state)}


@dataclass(frozen=True)
class LitMindChapterAnalysis:
    """Neural candidates and optional macro events kept in separate fields."""
    candidates: tuple[Any, ...] = ()
    macro_events: tuple[Mapping[str, Any], ...] = ()
    source_length: int = 0
    extractor: str = "litmind-neural"
    reasoning_contract: Any | None = None

    def to_dict(self):
        return {"candidates": [x.to_dict() if hasattr(x, "to_dict") else x
                                for x in self.candidates],
                "macro_events": [dict(x) for x in self.macro_events],
                "source_length": self.source_length,
                "extractor": self.extractor,
                "reasoning_contract": (
                    self.reasoning_contract.to_dict()
                    if hasattr(self.reasoning_contract, "to_dict")
                    else self.reasoning_contract),}


class WorldInterface:
    """Pure branch-local world view with trial, apply and fork operations."""
    def __init__(self, book: str, snapshot: CanonicalStateSnapshot,
                 source_text: str, *, branch: str = "main",
                 entries: Iterable[Entry] = ()):
        if not isinstance(snapshot, CanonicalStateSnapshot):
            raise TypeError("canonical_snapshot")
        if not isinstance(source_text, str) or not source_text:
            raise ValueError("source_text")
        self.book, self.snapshot, self.source_text = book, snapshot, source_text
        self.branch = str(branch)
        self._entries = tuple(entries)
        self._engine = replay_world(book, snapshot, self._entries, source_text)

    @classmethod
    def from_snapshot(cls, snapshot, source_text, *, book, branch=None):
        return cls(book, snapshot, source_text, branch=branch or snapshot.branch)

    @property
    def engine(self): return self._engine
    @property
    def entries(self): return self._entries

    def read(self, observer=None):
        return _packet(self._engine, branch=self.branch, observer=observer)

    def trial(self, entries: Iterable[Entry]) -> WorldTrial:
        proposed = tuple(entries)
        engine = replay_world(self.book, self.snapshot,
                              self._entries + proposed, self.source_text)
        stats = {"valid": True, "book": self.book,
                 "engine_version": engine.state.version,
                 "state_digest": engine.state.digest(),
                 "entries_checked": len(self._entries) + len(proposed)}
        return WorldTrial(True, self.branch, proposed, stats,
                          _packet(engine, branch=self.branch))

    def apply(self, entries: Iterable[Entry]) -> WorldTrial:
        proposed = tuple(entries)
        result = self.trial(proposed)
        self._entries += proposed
        self._engine = replay_world(self.book, self.snapshot,
                                    self._entries, self.source_text)
        return result

    def trial_claims(self, claims: Iterable[LedgerClaim], *, story_base=0):
        entries = build_entries(book=self.book, chapter=self.snapshot.head + 1,
                                draft=self.source_text, claims=tuple(claims),
                                story_base=story_base,
                                origin="litmind.world_trial")
        return self.trial(entries)

    def fork(self, branch):
        if not isinstance(branch, str) or not branch.strip():
            raise ValueError("branch")
        return WorldInterface(self.book, self.snapshot, self.source_text,
                              branch=branch, entries=self._entries)


class InterfaceWorldSandbox:
    """WorldInterface facade with no KnowledgeBase write capability.

    ``multimind.world_sandbox.WorldSandbox`` is the lower-level multi-branch
    manager.  This distinct name prevents the two layers from being confused.
    ``WorldSandbox`` remains an alias for compatibility with older callers.
    """
    def __init__(self, world: WorldInterface):
        if not isinstance(world, WorldInterface):
            raise TypeError("world_interface")
        self._world = world
    def snapshot(self, observer=None): return self._world.read(observer)
    def trial(self, entries): return self._world.trial(entries)
    def trial_claims(self, claims, *, story_base=0):
        return self._world.trial_claims(claims, story_base=story_base)
    def apply(self, entries): return self._world.apply(entries)
    def fork(self, branch): return InterfaceWorldSandbox(self._world.fork(branch))


# Backwards-compatible import for existing production callers.
WorldSandbox = InterfaceWorldSandbox


class LitMindWorldEngine:
    """LitMind neural extraction plus deterministic branch trials."""
    def __init__(self, service, *, book=None, macro_extractor=None):
        self.service, self.book, self.macro_extractor = service, book, macro_extractor
    def analyze(self, draft, context):
        neural = getattr(self.service, "extract_world", None)
        packet = neural(draft, context) if callable(neural) else None
        from .litmind_reasoning import PredictionContract
        if isinstance(packet, PredictionContract):
            macro = tuple({
                "id": event.id,
                "subject_node": event.subject_node,
                "predicate": event.predicate,
                "object_node": event.object_node,
                "horizon": event.horizon,
                "epistemic": event.epistemic,
                "confidence": event.confidence,
            } for event in packet.events)
            return LitMindChapterAnalysis(
                (), macro, len(draft), "litmind-reasoning", packet)
        candidates = tuple(packet.candidates) if packet is not None else tuple(
            self.service.postflight(draft, context))
        macro = ()
        if self.macro_extractor is not None:
            value = self.macro_extractor(draft, context)
            value = value.get("events", ()) if isinstance(value, Mapping) else value
            macro = tuple(dict(x) for x in value)
        if not macro and packet is not None:
            macro = tuple(packet.macro_events)
        return LitMindChapterAnalysis(
            candidates, macro, len(draft),
            "litmind-neural+macro" if self.macro_extractor else "litmind-neural")
    def preflight(self, plan, context): return self.service.preflight(plan, context)
    def trial(self, snapshot, *, draft, entries, branch="trial"):
        if not self.book: raise ValueError("book_required_for_trial")
        return WorldInterface.from_snapshot(snapshot, draft, book=self.book,
                                            branch=branch).trial(entries)

    def decode_prediction(self, contract, *, node_map, min_confidence=0.0):
        """Explicitly bridge a reasoning contract to evidence-bound claims."""
        from .litmind_adapter import decode_prediction_contract
        return decode_prediction_contract(
            contract, node_map=node_map, min_confidence=min_confidence)


@dataclass(frozen=True)
class WorldSubmission:
    entries: tuple[Entry, ...]
    validation: Mapping[str, Any]


class UnifiedWorldInterface:
    """Persistent world boundary used by Coordinator and all model roles."""
    def __init__(self, kb: KnowledgeBase, *, branch: str, litmind, engine=None):
        if not isinstance(kb, KnowledgeBase): raise TypeError("knowledge_base")
        self.kb, self.branch, self.litmind = kb, branch, litmind
        self.engine = engine or WorldEngine(kb.book)
        self.litmind_engine = LitMindWorldEngine(litmind, book=kb.book)

    def snapshot(self, *, chapter, version=None):
        head = self.kb.head(self.branch)
        return snapshot_from_kb(self.kb, branch=self.branch, chapter=chapter,
                                version=head if version is None else version)

    def class_registry(self):
        """Expose a detached class registry packet to LitMind.

        LitMind can propose an unknown class or component, but it is never
        given ``ClassFactory`` and therefore cannot mutate the registry.
        Registration remains a Coordinator/WorldEngine operation after a
        sandbox trial.
        """
        return tuple(self.engine.factory.snapshot())

    def actor_context(self, *, chapter, actor, task, recent_text="",
                      previous_chapter_text=""):
        from .production.context import compile_writer_context
        head = self.kb.head(self.branch)
        empty = dict(entities={}, relations=[], memories=[], pending=[])
        try:
            packet = (self.kb.view(chapter=min(chapter, head), story=2**63 - 1,
                                  role="actor", actor=actor, branch=self.branch,
                                  version=head).packet() if head or self.kb.has_opening() else empty)
        except ValueError as exc:
            if str(exc) != "actor_unavailable":
                raise
            # Legacy identity records sometimes have no audience. Only the
            # actor's own label may be recovered, never the global projection.
            packet = empty
            own = self.snapshot(chapter=min(chapter, head), version=head).entities.get(actor)
            if own and own.get("kind") == "人物":
                packet["entities"][actor] = dict(kind="人物", label=own.get("label",actor), components={})
        snapshot = snapshot_from_view_packet(packet, branch=self.branch, head=head)
        context = compile_writer_context(snapshot, chapter=chapter, task=task, actor_id=str(actor))
        return replace(context, private_view=True)

    def extract_world(self, draft, context):
        return self.litmind_engine.analyze(draft, context)
    def extract(self, draft, context): return tuple(self.extract_world(draft, context).candidates)

    def read_source(self, reader, *, chapter, source_text, prior=None,
                    request_id="world-read"):
        if hasattr(reader, "ask"):
            schema = {"type": "object", "properties": {
                "characters": {"type": "array", "items": {"type": "string"}},
                "events": {"type": "array", "items": {"type": "string"}},
                "state_changes": {"type": "array", "items": {"type": "string"}},
                "causal_links": {"type": "array", "items": {"type": "string"}},
                "rules": {"type": "array", "items": {"type": "string"}},
                "open_threads": {"type": "array", "items": {"type": "string"}},
            }}
            observation = reader.ask("reader", request_id,
                "按顺序阅读原文，只输出未验证宏观观察JSON，不写事实。\n" + source_text,
                schema, 4000)
        elif callable(reader):
            observation = reader(self.snapshot(chapter=self.kb.head(self.branch)),
                                 source_text, "阅读原文")
        else: raise TypeError("reader")
        if not isinstance(observation, Mapping): raise TypeError("reader_observation")
        # Reader output is deliberately an unverified observation, but its
        # transport shape must still be deterministic.  In particular,
        # ``list('事件')`` would silently turn a malformed string into single
        # character observations and poison the teacher corpus.
        result = {}
        for key in ("characters", "events", "state_changes", "causal_links",
                    "rules", "open_threads"):
            value = observation.get(key, ())
            if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
                raise TypeError(f"reader_{key}")
            result[key] = list(value)
        return result

    def prepare_litmind_input(self, reader, *, chapter, source_text,
                              recent_text="", request_id="world-read",
                              chapter_encoder=None, world_encoder=None):
        """Read a complete chapter and build the explicit LitMind input pack.

        The Reader output stays unverified metadata.  The raw chapter is
        retained and encoded separately so LitMind receives a complete,
        reproducible chapter representation instead of an unchecked summary.
        """
        from .litmind_input import build_litmind_input
        observation = self.read_source(
            reader, chapter=chapter, source_text=source_text,
            request_id=request_id)
        snapshot = self.snapshot(chapter=self.kb.head(self.branch),
                                 version=self.kb.head(self.branch))
        return build_litmind_input(
            book_id=self.kb.book, chapter=chapter, source_text=source_text,
            reader_observation=observation, world_snapshot=snapshot.to_dict(),
            class_registry=self.class_registry(), recent_text=recent_text,
            chapter_encoder=chapter_encoder, world_encoder=world_encoder)

    def build_litmind_input(self, *, reader, encoder, chapter, source_text,
                            recent_context="", request_id="litmind-read",
                            world_embeddings=None, attention_mask=None):
        """Compatibility alias for :meth:`prepare_litmind_input`.

        The canonical argument names are ``chapter_encoder`` and
        ``world_encoder``. This alias keeps earlier callers working while
        ensuring both routes construct the same immutable input packet.
        """
        def chapter_encoder(text):
            encoded = encoder(text)
            return (encoded, attention_mask) if attention_mask is not None else encoded
        def world_encoder(snapshot, registry):
            return world_embeddings
        return self.prepare_litmind_input(
            reader, chapter=chapter, source_text=source_text,
            recent_text=recent_context, request_id=request_id,
            chapter_encoder=chapter_encoder, world_encoder=world_encoder)

    def prepare(self, *, chapter, draft, claims, snapshot, story_base=0):
        entries = build_entries(book=self.kb.book, chapter=chapter, draft=draft,
                                claims=tuple(claims), story_base=story_base,
                                origin="production.world_interface")
        trial = self.sandbox(snapshot=snapshot, source_text=draft,
                             branch=f"trial-c{chapter}").trial(entries)
        # Keep the deterministic engine as the live in-memory world state for
        # this interface. The KB is still untouched until commit().
        self.engine = replay_world(self.kb.book, snapshot, entries, draft)
        validation = dict(validate_world(self.kb.book, snapshot, entries, draft))
        validation["sandbox_trial"] = trial.to_dict()
        return WorldSubmission(entries, validation)

    def prepare_prediction(self, *, chapter, draft, contract, node_map,
                           snapshot, story_base=0, min_confidence=0.0):
        """Prepare a neural prediction through the normal sandbox boundary.

        The return value contains the normal ``WorldSubmission`` and the
        decoder audit packet.  Callers may inspect ``quarantined`` before
        explicitly invoking ``commit``.  Future predictions and hypotheses
        never enter the submission.
        """
        decoded = self.litmind_engine.decode_prediction(
            contract, node_map=node_map, min_confidence=min_confidence)
        submission = self.prepare(
            chapter=chapter, draft=draft, claims=decoded.claims,
            snapshot=snapshot, story_base=story_base)
        return submission, decoded

    def commit(self, *, chapter, draft, submission, expected, handoff=None):
        if not isinstance(submission, WorldSubmission) or not submission.validation.get("valid"):
            raise ValueError("world_validation")
        check = validate_world(self.kb.book, self.snapshot(chapter=expected,
                              version=expected), submission.entries, draft)
        if check.get("state_digest") != submission.validation.get("state_digest"):
            raise ValueError("world_validation_changed")
        return self.kb.append(chapter, draft, submission.entries,
                              expected=expected, branch=self.branch,
                              **({"handoff": handoff} if handoff is not None else {}))

    def ingest(self, *, chapter, source_text, claims, story_base=0):
        head = self.kb.head(self.branch)
        snapshot = self.snapshot(chapter=head, version=head)
        submission = self.prepare(chapter=chapter, draft=source_text, claims=claims,
                                  snapshot=snapshot, story_base=story_base)
        return self.commit(chapter=chapter, draft=source_text, submission=submission,
                           expected=head)

    def fork_sandbox(self, *, chapter, source_text, version=None, branch="trial"):
        return InterfaceWorldSandbox(WorldInterface.from_snapshot(
            self.snapshot(chapter=chapter, version=version), source_text,
            book=self.kb.book, branch=branch))
    def trial_claims(self, *, chapter, draft, claims, story_base=0):
        return self.fork_sandbox(chapter=chapter, source_text=draft).trial_claims(
            tuple(claims), story_base=story_base)
    def sandbox(self, *, snapshot, source_text, branch="main"):
        return WorldInterface.from_snapshot(snapshot, source_text,
                                            book=self.kb.book, branch=branch)
    def trial(self, *, snapshot, source_text, entries, branch="main"):
        return self.sandbox(snapshot=snapshot, source_text=source_text,
                            branch=branch).trial(entries)


__all__ = ["WorldInterface", "InterfaceWorldSandbox", "WorldSandbox", "WorldTrial",
           "LitMindChapterAnalysis", "LitMindWorldEngine",
           "UnifiedWorldInterface", "WorldSubmission"]
