"""Contracts for the upgraded LitMind reasoning heads.

This module intentionally contains contracts and validation before neural
training. It prevents the new model from returning free text that a caller
could accidentally commit as world truth. Neural logits must be decoded into
these objects, then passed through ``UnifiedWorldInterface`` and WorldEngine.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .production.contracts import EvidenceSpan

# Torch is deliberately optional at import time.  The production contracts and
# deterministic WorldEngine are also used on machines which only run the
# coordinator, while training runs install PyTorch separately.  Keeping the
# import lazy means that importing this module never makes the whole service
# depend on a GPU framework.
try:  # pragma: no cover - availability is environment dependent
    import torch
    from torch import Tensor, nn
    import torch.nn.functional as F
except Exception:  # pragma: no cover
    torch = None  # type: ignore[assignment]
    Tensor = Any  # type: ignore[misc,assignment]
    nn = None  # type: ignore[assignment]
    F = None  # type: ignore[assignment]


HORIZONS = frozenset(("current", "1", "3", "10", "unknown"))
EPISTEMIC = frozenset(("fact", "hypothesis", "proposal"))
OPERATIONS = frozenset(("create", "component", "relation", "end_relation", "reveal"))
CAUSE_TYPES = frozenset(("direct", "enable", "block", "reveal", "goal", "condition", "unknown"))


@dataclass(frozen=True)
class ReasoningLitMindConfig:
    """Shape contract for the first trainable reasoning checkpoint."""
    encoder_hidden: int = 768
    model_hidden: int = 192
    max_entities: int = 64
    max_mentions: int = 64
    max_relations: int = 128
    event_slots: int = 16
    rule_slots: int = 8
    future_horizons: tuple[str, ...] = ("1", "3", "10")
    predicate_classes: int = 128
    state_key_classes: int = 128

    @property
    def node_capacity(self) -> int:
        return self.max_entities + self.max_mentions

    def shapes(self) -> dict[str, tuple[int, ...]]:
        e, k, d = self.node_capacity, self.event_slots, self.model_hidden
        return {
            "event_exists": (k, 1),
            "event_subject": (k, e + 1),
            "event_object": (k, e + 1),
            "event_predicate": (k, self.predicate_classes + 1),
            "event_horizon": (k, 5),
            "state_delta": (k, 33),
            "event_confidence": (k, 1),
            "causal_edges": (k, k),
            "mental_state": (e, 32),
            "rule_slots": (self.rule_slots, 33),
            "future_events": (len(self.future_horizons), k, d),
        }


def _text(value: Any, name: str, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise TypeError(name)
    return value


def _confidence(value: Any) -> float:
    value = float(value)
    if not 0 <= value <= 1:
        raise ValueError("confidence")
    return value


def _tuple_text(values: Sequence[str] | None, name: str) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, (str, bytes)):
        raise TypeError(name)
    return tuple(_text(x, name) for x in values)


@dataclass(frozen=True)
class EventPrediction:
    id: str
    subject_node: str
    predicate: str
    object_node: str | None = None
    horizon: str = "current"
    evidence: tuple[EvidenceSpan, ...] = ()
    state_delta_ids: tuple[str, ...] = ()
    epistemic: str = "fact"
    confidence: float = 0.0
    materiality: str = "continuity"

    def __post_init__(self):
        for name in ("id", "subject_node", "predicate"):
            _text(getattr(self, name), name)
        if self.object_node is not None:
            _text(self.object_node, "object_node")
        if self.horizon not in HORIZONS:
            raise ValueError("horizon")
        if self.epistemic not in EPISTEMIC:
            raise ValueError("epistemic")
        if self.materiality not in {"major", "continuity", "ordinary"}:
            raise ValueError("materiality")
        if any(not isinstance(x, EvidenceSpan) for x in self.evidence):
            raise TypeError("evidence")
        object.__setattr__(self, "state_delta_ids",
                           _tuple_text(self.state_delta_ids, "state_delta_id"))
        object.__setattr__(self, "confidence", _confidence(self.confidence))


@dataclass(frozen=True)
class StateDelta:
    id: str
    target_node: str
    operation: str
    key: str
    value: Any = None
    old_value: Any = None
    evidence: tuple[EvidenceSpan, ...] = ()
    preconditions: tuple[str, ...] = ()
    epistemic: str = "fact"
    confidence: float = 0.0

    def __post_init__(self):
        for name in ("id", "target_node", "key"):
            _text(getattr(self, name), name)
        if self.operation not in OPERATIONS:
            raise ValueError("operation")
        if self.epistemic not in EPISTEMIC:
            raise ValueError("epistemic")
        if any(not isinstance(x, EvidenceSpan) for x in self.evidence):
            raise TypeError("evidence")
        object.__setattr__(self, "preconditions",
                           _tuple_text(self.preconditions, "precondition"))
        object.__setattr__(self, "confidence", _confidence(self.confidence))


@dataclass(frozen=True)
class CausalEdge:
    cause_id: str
    effect_id: str
    kind: str = "unknown"
    evidence: tuple[EvidenceSpan, ...] = ()
    confidence: float = 0.0

    def __post_init__(self):
        _text(self.cause_id, "cause_id")
        _text(self.effect_id, "effect_id")
        if self.kind not in CAUSE_TYPES:
            raise ValueError("cause_kind")
        if self.cause_id == self.effect_id:
            raise ValueError("cause_self_edge")
        if any(not isinstance(x, EvidenceSpan) for x in self.evidence):
            raise TypeError("evidence")
        object.__setattr__(self, "confidence", _confidence(self.confidence))


@dataclass(frozen=True)
class FuturePrediction:
    horizon: str
    event_ids: tuple[str, ...] = ()
    expected_state: tuple[str, ...] = ()
    confidence: float = 0.0
    # Deliberately no EvidenceSpan. Future labels are never current evidence.
    cutoff_hash: str = ""

    def __post_init__(self):
        if self.horizon not in {"1", "3", "10"}:
            raise ValueError("future_horizon")
        object.__setattr__(self, "event_ids", _tuple_text(self.event_ids, "future_event_id"))
        object.__setattr__(self, "expected_state", _tuple_text(self.expected_state, "future_state"))
        object.__setattr__(self, "confidence", _confidence(self.confidence))
        _text(self.cutoff_hash, "cutoff_hash")


@dataclass(frozen=True)
class WorldTransactionProposal:
    """LitMind proposal before entity resolution and typed engine validation."""
    operation: str
    target_node: str
    key: str
    value: Any = None
    preconditions: tuple[str, ...] = ()
    evidence: tuple[EvidenceSpan, ...] = ()
    confidence: float = 0.0

    def __post_init__(self):
        if self.operation not in OPERATIONS:
            raise ValueError("operation")
        _text(self.target_node, "target_node")
        _text(self.key, "key")
        object.__setattr__(self, "preconditions",
                           _tuple_text(self.preconditions, "precondition"))
        if any(not isinstance(x, EvidenceSpan) for x in self.evidence):
            raise TypeError("evidence")
        object.__setattr__(self, "confidence", _confidence(self.confidence))


@dataclass(frozen=True)
class PredictionContract:
    """Complete chapter prediction packet consumed by the world boundary."""
    book_id: str
    chapter: int
    cutoff_hash: str
    events: tuple[EventPrediction, ...] = ()
    state_deltas: tuple[StateDelta, ...] = ()
    causes: tuple[CausalEdge, ...] = ()
    future: tuple[FuturePrediction, ...] = ()
    proposals: tuple[WorldTransactionProposal, ...] = ()
    uncertainties: tuple[str, ...] = ()
    model_checkpoint: str = ""

    def __post_init__(self):
        _text(self.book_id, "book_id")
        if type(self.chapter) is not int or self.chapter < 1:
            raise ValueError("chapter")
        _text(self.cutoff_hash, "cutoff_hash")
        for field_name, cls in (("events", EventPrediction),
                                ("state_deltas", StateDelta),
                                ("causes", CausalEdge),
                                ("future", FuturePrediction),
                                ("proposals", WorldTransactionProposal)):
            if any(not isinstance(item, cls) for item in getattr(self, field_name)):
                raise TypeError(field_name)
        # Keep the packet internally referentially safe before it reaches the
        # world boundary.  A decoder may emit malformed IDs or accidentally
        # attach a prediction from another cutoff.  Failing here is preferable
        # to silently dropping the edge later in the deterministic engine.
        event_ids = tuple(item.id for item in self.events)
        delta_ids = tuple(item.id for item in self.state_deltas)
        if len(set(event_ids)) != len(event_ids):
            raise ValueError("duplicate_event_id")
        if len(set(delta_ids)) != len(delta_ids):
            raise ValueError("duplicate_state_delta_id")
        known = set(event_ids) | set(delta_ids)
        for event in self.events:
            if any(ref not in delta_ids for ref in event.state_delta_ids):
                raise ValueError("unknown_state_delta_reference")
        for edge in self.causes:
            if edge.cause_id not in known or edge.effect_id not in known:
                raise ValueError("unknown_causal_reference")
        for label in self.future:
            if label.cutoff_hash != self.cutoff_hash:
                raise ValueError("future_cutoff_mismatch")
        object.__setattr__(self, "uncertainties",
                           _tuple_text(self.uncertainties, "uncertainty"))

    def fact_updates(self) -> tuple[StateDelta, ...]:
        """Only current, evidence-backed facts may proceed toward commit."""
        return tuple(item for item in self.state_deltas
                     if item.epistemic == "fact" and item.evidence)

    def future_labels(self) -> tuple[FuturePrediction, ...]:
        return self.future

    def to_dict(self) -> dict[str, Any]:
        from dataclasses import asdict
        return asdict(self)


if torch is not None:

    class ReasoningLitMind(nn.Module):
        """Small, trainable chapter-level LitMind reasoning network.

        The class is intentionally an *encoder and proposal head*, not a
        database or a text generator.  It accepts cached chapter/world
        embeddings and returns logits.  A separate decoder must turn those
        logits into :class:`PredictionContract` objects and send them through
        ``WorldSandbox`` before anything can be committed.

        ``chapter_embeddings`` may be ``[B, T, encoder_hidden]`` or
        ``[B, encoder_hidden]``.  ``world_pack`` is optional and can contain
        an ``entities`` tensor shaped ``[B, N, encoder_hidden]``.  Additional
        fields are accepted by the caller and are deliberately ignored by the
        first minimal checkpoint.  This makes the network usable with cached
        data while the richer WorldPack encoder is being added incrementally.
        """

        def __init__(self, config: ReasoningLitMindConfig | None = None,
                     *, legacy_event_heads: nn.Module | None = None):
            super().__init__()
            self.config = config or ReasoningLitMindConfig()
            c = self.config
            d = c.model_hidden
            self.chapter_projection = nn.Sequential(
                nn.Linear(c.encoder_hidden, d), nn.GELU(), nn.LayerNorm(d)
            )
            self.world_projection = nn.Sequential(
                nn.Linear(c.encoder_hidden, d), nn.GELU(), nn.LayerNorm(d)
            )
            self.context_norm = nn.LayerNorm(d)
            self.node_seed = nn.Parameter(torch.randn(c.node_capacity, d) * 0.02)
            self.event_queries = nn.Parameter(torch.randn(c.event_slots, d) * 0.02)
            self.rule_queries = nn.Parameter(torch.randn(c.rule_slots, d) * 0.02)
            self.future_queries = nn.Parameter(
                torch.randn(len(c.future_horizons), c.event_slots, d) * 0.02
            )

            self.event_exists_head = nn.Linear(d, 1)
            self.event_predicate_head = nn.Linear(d, c.predicate_classes + 1)
            self.event_horizon_head = nn.Linear(d, 5)
            self.event_state_head = nn.Linear(d, 33)
            self.event_confidence_head = nn.Linear(d, 1)
            # A learned null pointer is appended to the fixed node table.
            self.null_node = nn.Parameter(torch.randn(1, d) * 0.02)
            self.subject_query = nn.Linear(d, d, bias=False)
            self.object_query = nn.Linear(d, d, bias=False)

            self.causal_head = nn.Linear(d, d, bias=False)
            self.mental_head = nn.Linear(d, 32)
            self.rule_head = nn.Linear(d, 33)
            self.future_head = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.LayerNorm(d))
            # An old extractor can be kept attached while new heads are
            # trained.  It is never called unless explicitly requested.
            self.legacy_event_heads = legacy_event_heads

        @staticmethod
        def _sequence_mean(value: Tensor, mask: Tensor | None = None) -> Tensor:
            if value.dim() == 2:
                return value
            if value.dim() != 3:
                raise ValueError("embeddings must have shape [B,D] or [B,T,D]")
            if mask is None:
                return value.mean(dim=1)
            weights = mask.to(value.dtype)
            if weights.dim() == 2:
                weights = weights.unsqueeze(-1)
            return (value * weights).sum(dim=1) / weights.sum(dim=1).clamp_min(1.0)

        def _inputs(self, chapter_embeddings: Tensor | Mapping[str, Tensor],
                    world_pack: Mapping[str, Tensor] | Tensor | None,
                    attention_mask: Tensor | None) -> tuple[Tensor, Tensor]:
            if isinstance(chapter_embeddings, Mapping):
                supplied = chapter_embeddings
                chapter_embeddings = supplied.get("chapter", supplied.get("text"))
                if chapter_embeddings is None:
                    raise ValueError("chapter embeddings missing")
                if world_pack is None:
                    world_pack = supplied.get("world", supplied.get("entities"))
            if not isinstance(chapter_embeddings, Tensor):
                raise TypeError("chapter_embeddings must be a torch.Tensor")
            chapter = self.chapter_projection(
                self._sequence_mean(chapter_embeddings, attention_mask)
            )
            entities: Tensor | None = None
            summary_input = False
            if isinstance(world_pack, Mapping):
                entities = world_pack.get("entities", world_pack.get("nodes"))
                # A snapshot may only expose one pooled world vector.  Treat
                # it as one node, rather than confusing its batch dimension
                # with a node dimension.
                if entities is None:
                    entities = world_pack.get("summary", world_pack.get("world_summary"))
                    summary_input = entities is not None
            elif isinstance(world_pack, Tensor):
                entities = world_pack
            if entities is None:
                entities = chapter.new_zeros((chapter.shape[0], 0, self.config.encoder_hidden))
            if entities.dim() == 1:
                # One unbatched pooled world summary.
                entities = entities.unsqueeze(0).unsqueeze(1)
                summary_input = True
            if entities.dim() == 2 and not summary_input and entities.shape[0] == chapter.shape[0]:
                # A bare [B,D] tensor is most naturally a pooled summary.
                summary_input = True
            if entities.dim() == 2:
                # A pooled summary is batched [B,D]; a raw node list is
                # unbatched [N,D].  The explicit flag avoids guessing when a
                # chapter happens to contain exactly B nodes.
                entities = entities.unsqueeze(1 if summary_input else 0)
            if entities.dim() != 3 or entities.shape[0] != chapter.shape[0]:
                raise ValueError("world entities must have shape [B,N,encoder_hidden]")
            if entities.shape[-1] != self.config.encoder_hidden:
                raise ValueError("world entity width does not match encoder_hidden")
            return chapter, self.world_projection(entities)

        def forward(self, chapter_embeddings: Tensor | Mapping[str, Tensor],
                    world_pack: Mapping[str, Tensor] | Tensor | None = None,
                    attention_mask: Tensor | None = None) -> dict[str, Tensor]:
            chapter, supplied_nodes = self._inputs(chapter_embeddings, world_pack, attention_mask)
            b, d = chapter.shape
            c = self.config
            context = self.context_norm(chapter)
            # The fixed node table makes pointer dimensions stable across
            # chapters.  Supplied world nodes replace the prefix; absent nodes
            # remain learned open-world slots.
            nodes = self.node_seed.unsqueeze(0).expand(b, -1, -1).clone()
            n = min(supplied_nodes.shape[1], c.node_capacity)
            if n:
                nodes[:, :n] = supplied_nodes[:, :n] + context.unsqueeze(1)
            nodes = self.context_norm(nodes)
            pointer_nodes = torch.cat(
                [nodes, self.null_node.unsqueeze(0).expand(b, -1, -1)], dim=1
            )
            events = self.context_norm(self.event_queries.unsqueeze(0) + context.unsqueeze(1))
            subject_q = self.subject_query(events)
            object_q = self.object_query(events)
            subject = torch.einsum("bkd,bnd->bkn", subject_q, pointer_nodes) / (d ** 0.5)
            obj = torch.einsum("bkd,bnd->bkn", object_q, pointer_nodes) / (d ** 0.5)
            rules = self.context_norm(self.rule_queries.unsqueeze(0) + context.unsqueeze(1))
            future = self.future_head(
                self.future_queries.unsqueeze(0) + context[:, None, None, :]
            )
            event_exists = self.event_exists_head(events)
            return {
                "event_exists": event_exists,
                "event_subject": subject,
                "event_object": obj,
                "event_predicate": self.event_predicate_head(events),
                "event_horizon": self.event_horizon_head(events),
                "state_delta": self.event_state_head(events),
                # Keep this as a logit. ``compute_loss`` uses BCEWithLogitsLoss
                # and the decoder can apply sigmoid when it materializes a
                # confidence value for the typed contract.
                "event_confidence": self.event_confidence_head(events),
                "causal_edges": torch.einsum(
                    "bkd,bld->bkl", self.causal_head(events), events
                ) / (d ** 0.5),
                "mental_state": self.mental_head(nodes),
                "rule_slots": self.rule_head(rules),
                "future_events": future,
            }

        def compute_loss(self, outputs: Mapping[str, Tensor],
                         targets: Mapping[str, Tensor], *,
                         weights: Mapping[str, float] | None = None) -> dict[str, Tensor]:
            """Compute masked multi-head loss for a partial teacher packet.

            Missing labels are skipped, which permits curriculum training.  A
            target ending in a class dimension (integer labels shaped ``[B,K]``)
            uses cross entropy.  Floating targets with the same shape as logits
            use BCE-with-logits, and future embeddings use smooth L1.
            """
            if not outputs:
                raise ValueError("outputs")
            default_weights = {
                "event_exists": 1.0, "event_subject": 1.0,
                "event_object": 1.0, "event_predicate": 1.0,
                "event_horizon": .5, "state_delta": .8,
                "causal_edges": .7, "mental_state": .45,
                "rule_slots": .6, "future_events": .8,
            }
            if weights:
                default_weights.update(weights)
            losses: dict[str, Tensor] = {}
            for name, target in targets.items():
                if name not in outputs:
                    continue
                logits = outputs[name]
                if not isinstance(target, Tensor):
                    target = torch.as_tensor(target, device=logits.device)
                if name == "future_events":
                    loss = F.smooth_l1_loss(logits, target.to(logits.dtype))
                elif logits.shape[-1] == 1 and logits.shape[:-1] == target.shape:
                    # Existence labels are binary even when serialized as
                    # integer [B,K] targets.
                    loss = F.binary_cross_entropy_with_logits(
                        logits.squeeze(-1), target.to(logits.dtype)
                    )
                elif logits.dim() == target.dim() + 1 and target.dtype in (
                        torch.int8, torch.int16, torch.int32, torch.int64):
                    loss = F.cross_entropy(logits.reshape(-1, logits.shape[-1]), target.reshape(-1))
                elif logits.shape == target.shape:
                    loss = F.binary_cross_entropy_with_logits(logits, target.to(logits.dtype))
                else:
                    raise ValueError(f"target shape for {name}: {tuple(target.shape)}")
                losses[name] = loss
            if losses:
                losses["total"] = sum(default_weights.get(k, 1.0) * v
                                      for k, v in losses.items())
            else:
                losses["total"] = next(iter(outputs.values())).sum() * 0.0
            return losses

        def training_step(self, chapter_embeddings: Tensor | Mapping[str, Tensor],
                          targets: Mapping[str, Tensor], world_pack=None,
                          attention_mask: Tensor | None = None) -> dict[str, Tensor]:
            outputs = self(chapter_embeddings, world_pack, attention_mask)
            return self.compute_loss(outputs, targets)

else:

    class ReasoningLitMind:  # pragma: no cover - exercised only without torch
        """Placeholder that gives an actionable error on inference-only hosts."""

        def __init__(self, *args, **kwargs):
            raise ImportError(
                "ReasoningLitMind training requires PyTorch. Install torch on the training node; "
                "the structured LitMind contracts remain available without it."
            )


__all__ = ["ReasoningLitMindConfig", "EventPrediction", "StateDelta", "CausalEdge", "FuturePrediction",
           "WorldTransactionProposal", "PredictionContract", "HORIZONS",
           "EPISTEMIC", "OPERATIONS", "ReasoningLitMind"]
