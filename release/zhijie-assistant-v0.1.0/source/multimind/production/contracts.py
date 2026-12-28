"""Strict, serializable contracts for the production multi-mind pipeline.

The contracts separate proposals from committed world state. Models can create
plans, candidates and ledger claims, while only the coordinator may turn
validated claims into KnowledgeBase entries.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from typing import Any, Mapping, Sequence


def _text(value: Any, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(name)
    if not allow_empty and not value.strip():
        raise ValueError(name)
    return value


def _id(value: Any, name: str) -> str:
    value = _text(value, name)
    if any(ch.isspace() for ch in value):
        raise ValueError(name)
    return value


def _finite(value: Any, name: str) -> float:
    value = float(value)
    if not 0.0 <= value <= 1.0:
        raise ValueError(name)
    return value


def _tuple_strings(value: Sequence[str] | None, name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)):
        raise TypeError(name)
    result = tuple(_text(item, name) for item in value)
    return result


def _plain(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _plain(item) for key, item in asdict(value).items()}
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


@dataclass(frozen=True)
class EvidenceSpan:
    """A character-accurate span in the generated chapter."""

    start: int
    end: int
    quote: str

    def __post_init__(self):
        if type(self.start) is not int or type(self.end) is not int:
            raise TypeError("evidence_offset")
        if self.start < 0 or self.end <= self.start:
            raise ValueError("evidence_offset")
        _text(self.quote, "evidence_quote")

    def verify(self, text: str):
        _text(text, "source_text")
        if self.end > len(text) or text[self.start:self.end] != self.quote:
            raise ValueError("evidence_mismatch")

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class PlanBeat:
    """One causal beat. It is guidance for the writer, not a checklist."""

    id: str
    trigger: str
    action: str
    obstacle: str
    consequence: str
    # DeepSeek's volume planner also made the purpose and the local boundary
    # explicit. They remain optional for legacy non-volume callers, while the
    # production volume schema requires them so each beat is writable rather
    # than a two-word event list.
    purpose: str = ""
    constraint: str = ""

    def __post_init__(self):
        for name in ("id", "trigger", "action", "obstacle", "consequence"):
            _text(getattr(self, name), name)
        for name in ("purpose", "constraint"):
            _text(getattr(self, name), name, allow_empty=True)


@dataclass(frozen=True)
class ChapterPlan:
    objective: str
    beats: tuple[PlanBeat, ...]
    character_goals: tuple[Mapping[str, Any], ...] = ()
    ending_question: str = ""
    hard_constraints: tuple[str, ...] = ()
    inspiration_notes: tuple[str, ...] = ()
    # These are immutable handoff packets from the two creative roles.  They
    # are proposals only.  They never mutate KnowledgeBase and are included in
    # the author/writer context so the calls cannot disappear as an unused
    # side effect.
    muse_options: tuple[Mapping[str, Any], ...] = ()
    actor_advice: tuple[Mapping[str, Any], ...] = ()
    selected_route_id: str = ""
    actor_decisions: tuple[Mapping[str, Any], ...] = ()
    # Planned character development is carried with the chapter plan.  It is
    # an executable intention for the writer and remains uncommitted until
    # BinderMind extracts the change from the finished chapter.
    character_growth: tuple[Mapping[str, Any], ...] = ()
    relationship_changes: tuple[str, ...] = ()
    # AuthorMind's structured cast handoff. It records the cast decision used
    # by ActorMind and WriterMind instead of leaving it only in a transient
    # context packet.
    selected_cast: tuple[Mapping[str, Any], ...] = ()
    # Explicit route accounting. These fields are planning evidence, not
    # world facts. They let the host verify that a chapter is moving the
    # active volume and the whole-book route instead of replaying a prior
    # scene with new wording.
    volume_progress: str = ""
    book_progress: str = ""
    resolved_threads: tuple[str, ...] = ()
    advanced_threads: tuple[str, ...] = ()
    new_state_changes: tuple[str, ...] = ()
    used_events: tuple[str, ...] = ()
    repetition_risk: str = ""
    # An editorial proposal. Only a committed chapter can advance the outline.
    outline_decision: Mapping[str, Any] = field(default_factory=dict)
    # Author-initiated world deepening requests (Genesis V4 original mode only).
    world_requests: tuple[Mapping[str, Any], ...] = ()

    def __post_init__(self):
        _text(self.objective, "plan_objective")
        if not self.beats:
            raise ValueError("plan_beats")
        if len(self.beats) > 8:
            raise ValueError("plan_beats_too_many")
        if any(not isinstance(beat, PlanBeat) for beat in self.beats):
            raise TypeError("plan_beats")
        if self.ending_question:
            _text(self.ending_question, "ending_question")
        object.__setattr__(self, "hard_constraints",
                           _tuple_strings(self.hard_constraints, "hard_constraint"))
        object.__setattr__(self, "inspiration_notes",
                           _tuple_strings(self.inspiration_notes, "inspiration_note"))
        for name in ("muse_options", "actor_advice"):
            value = getattr(self, name)
            if isinstance(value, (str, bytes)):
                raise TypeError(name)
            if any(not isinstance(item, Mapping) for item in value):
                raise TypeError(name)
            normalized = tuple(dict(item) for item in value)
            object.__setattr__(self, name, normalized)
        _text(self.selected_route_id, "selected_route_id", allow_empty=True)
        if self.muse_options:
            route_ids = {str(item.get("route_id", "")) for item in self.muse_options}
            if not self.selected_route_id or self.selected_route_id not in route_ids:
                raise ValueError("selected_route_id")
        if isinstance(self.actor_decisions, (str, bytes)):
            raise TypeError("actor_decisions")
        if any(not isinstance(item, Mapping) for item in self.actor_decisions):
            raise TypeError("actor_decisions")
        object.__setattr__(self, "actor_decisions",
                           tuple(dict(item) for item in self.actor_decisions))
        if isinstance(self.character_growth, (str, bytes)):
            raise TypeError("character_growth")
        if any(not isinstance(item, Mapping) for item in self.character_growth):
            raise TypeError("character_growth")
        object.__setattr__(self, "character_growth",
                           tuple(dict(item) for item in self.character_growth))
        object.__setattr__(self, "relationship_changes",
                           _tuple_strings(self.relationship_changes,
                                          "relationship_change"))
        if isinstance(self.selected_cast, (str, bytes)):
            raise TypeError("plan_selected_cast")
        if any(not isinstance(item, Mapping) for item in self.selected_cast):
            raise TypeError("plan_selected_cast")
        object.__setattr__(self, "selected_cast",
                           tuple(dict(item) for item in self.selected_cast))
        for name in ("resolved_threads", "advanced_threads", "new_state_changes",
                     "used_events"):
            object.__setattr__(self, name, _tuple_strings(getattr(self, name), name))
        for name in ("volume_progress", "book_progress", "repetition_risk"):
            _text(getattr(self, name), name, allow_empty=True)
        if self.actor_advice:
            advice_ids = {str(item.get("character_id", ""))
                          for item in self.actor_advice}
            decision_ids = {str(item.get("character_id", ""))
                            for item in self.actor_decisions}
            if not advice_ids.issubset(decision_ids):
                raise ValueError("actor_decisions_incomplete")
            for item in self.actor_decisions:
                if str(item.get("decision", "")) not in {"adopt", "adapt", "decline"}:
                    raise ValueError("actor_decision")
                if not str(item.get("reason", "")).strip():
                    raise ValueError("actor_decision_reason")
        if isinstance(self.world_requests, (str, bytes)):
            raise TypeError("world_requests")
        if any(not isinstance(item, Mapping) for item in self.world_requests):
            raise TypeError("world_requests")
        object.__setattr__(self, "world_requests",
                           tuple(dict(item) for item in self.world_requests))

    def to_dict(self) -> dict[str, Any]:
        data = _plain(self)
        if not self.world_requests:
            # Preserve pre-V4 chapter fingerprints for existing books.
            data.pop("world_requests", None)
        return data


@dataclass(frozen=True)
class MuseProposal:
    """A creative option.  It is deliberately not part of committed state.

    MuseMind may suggest a direction, emotional tone and a possible hook.  The
    author is still responsible for selecting one option and turning it into a
    causal chapter plan.  Keeping this as a separate contract prevents a
    creative suggestion from being accidentally treated as a fact.
    """

    route_id: str
    premise: str
    emotional_direction: str = ""
    novelty: str = ""
    risks: tuple[str, ...] = ()
    # MuseMind may propose new world material, but these rows remain proposals
    # until AuthorMind selects them and the chapter evidence is bound.
    creative_assets: tuple[Mapping[str, Any], ...] = ()
    reader_payoff: str = ""
    world_impact: str = ""

    def __post_init__(self):
        _id(self.route_id, "muse_route_id")
        _text(self.premise, "muse_premise")
        if self.emotional_direction:
            _text(self.emotional_direction, "muse_emotional_direction")
        if self.novelty:
            _text(self.novelty, "muse_novelty")
        object.__setattr__(self, "risks", _tuple_strings(self.risks, "muse_risk"))
        if isinstance(self.creative_assets, (str, bytes)):
            raise TypeError("muse_creative_assets")
        if any(not isinstance(item, Mapping) for item in self.creative_assets):
            raise TypeError("muse_creative_assets")
        object.__setattr__(self, "creative_assets",
                           tuple(dict(item) for item in self.creative_assets))
        for name in ("reader_payoff", "world_impact"):
            value = getattr(self, name)
            if value:
                _text(value, "muse_" + name)

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class ActorAdvice:
    """A character-local action and growth proposal.

    The packet is still proposal-only.  The extra fields make the actor's
    long-lived character line explicit so AuthorMind can decide which parts
    belong in the chapter plan.  None of these fields can mutate canonical
    state until BinderMind finds evidence in the completed chapter.
    """

    character_id: str
    knows: tuple[str, ...] = ()
    goal: str = ""
    fear: str = ""
    proposed_action: str = ""
    constraint: str = ""
    possible_deviation: str = ""
    planned_growth: str = ""
    planned_relationship_change: str = ""
    required_experience: str = ""
    emotional_trajectory: str = ""
    arc_stage: str = ""

    def __post_init__(self):
        _id(self.character_id, "actor_character_id")
        object.__setattr__(self, "knows", _tuple_strings(self.knows, "actor_knowledge"))
        for name in ("goal", "fear", "proposed_action", "constraint",
                     "possible_deviation", "planned_growth",
                     "planned_relationship_change", "required_experience",
                     "emotional_trajectory", "arc_stage"):
            value = getattr(self, name)
            if value:
                _text(value, "actor_" + name)

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class ReaderEmotionPoint:
    """A reader-facing emotional response to one complete-chapter moment.

    Reader feedback is an evaluation signal. It has no authority over world
    state and cannot create a fact or an event.
    """
    scene: str
    emotion: str
    intensity: float
    evidence: EvidenceSpan | None = None

    def __post_init__(self):
        _text(self.scene, "reader_scene")
        _text(self.emotion, "reader_emotion")
        object.__setattr__(self, "intensity", _finite(self.intensity, "reader_intensity"))
        if self.evidence is not None and not isinstance(self.evidence, EvidenceSpan):
            raise TypeError("reader_evidence")

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class ReaderReview:
    """Structured full-chapter reader feedback used for soft revision gates."""
    emotional_curve: tuple[ReaderEmotionPoint, ...] = ()
    engagement: float = 0.0
    novelty: float = 0.0
    boredom_risk: float = 0.0
    confusion_risk: float = 0.0
    reader_questions: tuple[str, ...] = ()
    must_fix: tuple[str, ...] = ()
    strengths: tuple[str, ...] = ()
    # A soft audience signal for the next planning pass. It is kept separate
    # from canonical world facts and never enters the ledger as an event.
    next_plot_demands: tuple[str, ...] = ()
    rewrite_required: bool = False

    def __post_init__(self):
        if any(not isinstance(item, ReaderEmotionPoint) for item in self.emotional_curve):
            raise TypeError("reader_emotional_curve")
        for name in ("engagement", "novelty", "boredom_risk", "confusion_risk"):
            object.__setattr__(self, name, _finite(getattr(self, name), "reader_" + name))
        for name in ("reader_questions", "must_fix", "strengths", "next_plot_demands"):
            object.__setattr__(self, name, _tuple_strings(getattr(self, name), "reader_" + name))
        if type(self.rewrite_required) is not bool:
            raise TypeError("reader_rewrite_required")

    @property
    def status(self) -> str:
        return "rewrite_requested" if self.rewrite_required else "accepted"

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class GuardConflict:
    code: str
    message: str
    severity: str = "hard"
    evidence: EvidenceSpan | None = None

    def __post_init__(self):
        _id(self.code, "conflict_code")
        _text(self.message, "conflict_message")
        if self.severity not in {"hard", "warning"}:
            raise ValueError("conflict_severity")
        if self.evidence is not None and not isinstance(self.evidence, EvidenceSpan):
            raise TypeError("conflict_evidence")


@dataclass(frozen=True)
class GuardReport:
    allowed: bool
    hard_conflicts: tuple[GuardConflict, ...] = ()
    warnings: tuple[GuardConflict, ...] = ()
    repairs: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.allowed) is not bool:
            raise TypeError("guard_allowed")
        for name in ("hard_conflicts", "warnings"):
            values = getattr(self, name)
            if any(not isinstance(value, GuardConflict) for value in values):
                raise TypeError(name)
        object.__setattr__(self, "repairs", _tuple_strings(self.repairs, "repair"))
        if self.allowed and self.hard_conflicts:
            raise ValueError("allowed_with_hard_conflict")

    @property
    def status(self) -> str:
        return "approved" if self.allowed else "rejected_hard"

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class CandidateEvidence:
    """A LitMind candidate. It has no authority until bound and validated."""

    span: EvidenceSpan
    action: str
    card_kind: str
    time_code: str
    mentions: tuple[str, ...] = ()
    confidence: float = 0.0

    def __post_init__(self):
        if not isinstance(self.span, EvidenceSpan):
            raise TypeError("candidate_span")
        for name in ("action", "card_kind", "time_code"):
            _text(getattr(self, name), name)
        object.__setattr__(self, "mentions", _tuple_strings(self.mentions, "mention"))
        object.__setattr__(self, "confidence", _finite(self.confidence, "confidence"))

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class LedgerClaim:
    """A proposed state change with evidence in the current draft."""

    evidence: EvidenceSpan
    subject: str
    key: str
    value: Any
    kind: str = "component"
    audience: tuple[str, ...] = ()
    reader: bool = False
    story: int | None = None
    until: int | None = None
    acquired: tuple[tuple[str, int], ...] = ()
    memory_observer: str | None = None
    memory_mode: str | None = None
    memory_learned: int | None = None
    materiality: str = "major"
    # Epistemic status is separate from narrative kind.  Only confirmed
    # claims are eligible for KnowledgeBase commit.  Creative proposals and
    # unresolved hypotheses remain visible to reviewers but stay quarantined.
    epistemic: str = "fact"
    memory_speaker: str | None = None
    memory_only: bool = False

    def __post_init__(self):
        if not isinstance(self.evidence, EvidenceSpan):
            raise TypeError("claim_evidence")
        for name in ("subject", "key"):
            _id(getattr(self, name), name)
        if self.kind not in {"component", "entity", "relation"}:
            raise ValueError("claim_kind")
        if self.materiality not in {"major", "continuity", "ordinary"}:
            raise ValueError("claim_materiality")
        if self.epistemic not in {"fact", "creative", "hypothesis"}:
            raise ValueError("claim_epistemic")
        if type(self.reader) is not bool:
            raise TypeError("claim_reader")
        object.__setattr__(self, "audience", _tuple_strings(self.audience, "audience"))
        if self.story is not None and (type(self.story) is not int or self.story < 0):
            raise ValueError("claim_story")
        if self.until is not None and (type(self.until) is not int or self.until < 0):
            raise ValueError("claim_until")
        if self.memory_observer is None:
            if self.memory_only or self.memory_speaker:
                raise ValueError("memory_observer")
            if any(x is not None for x in (self.memory_mode, self.memory_learned)):
                raise ValueError("memory_fields")
        else:
            _id(self.memory_observer, "memory_observer")
            _text(self.memory_mode, "memory_mode")
            if self.memory_learned is not None and (type(self.memory_learned) is not int or self.memory_learned < 0):
                raise ValueError("memory_learned")

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class LedgerProposal:
    claims: tuple[LedgerClaim, ...] = ()
    candidates: tuple[CandidateEvidence, ...] = ()
    hard_conflicts: tuple[GuardConflict, ...] = ()
    warnings: tuple[GuardConflict, ...] = ()

    def __post_init__(self):
        for name, cls in (("claims", LedgerClaim), ("candidates", CandidateEvidence),
                          ("hard_conflicts", GuardConflict), ("warnings", GuardConflict)):
            if any(not isinstance(value, cls) for value in getattr(self, name)):
                raise TypeError(name)

    @property
    def status(self) -> str:
        return "rejected_hard" if self.hard_conflicts else ("provisional" if self.warnings else "approved")

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class CanonicalStateSnapshot:
    """Detached KnowledgeBase projection. It is read-only by convention."""

    branch: str
    head: int
    entities: Mapping[str, Any]
    relations: tuple[Mapping[str, Any], ...]
    memories: tuple[Mapping[str, Any], ...]
    pending: tuple[Any, ...]

    def __post_init__(self):
        _id(self.branch, "branch")
        if type(self.head) is not int or self.head < 0:
            raise ValueError("head")
        if not isinstance(self.entities, Mapping):
            raise TypeError("entities")
        for name in ("relations", "memories", "pending"):
            if isinstance(getattr(self, name), (str, bytes)):
                raise TypeError(name)

    @classmethod
    def from_packet(cls, packet: Mapping[str, Any], *, branch: str, head: int) -> "CanonicalStateSnapshot":
        required = {"entities", "relations", "memories", "pending"}
        missing = required - set(packet)
        if missing:
            raise ValueError("missing_state_fields:" + ",".join(sorted(missing)))
        return cls(branch, head, packet["entities"], tuple(packet["relations"]),
                   tuple(packet["memories"]), tuple(packet["pending"]))

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)


@dataclass(frozen=True)
class WriterContext:
    """The compact, mutually exclusive read-only package sent to Qwen."""

    chapter: int
    task: str
    recent_text: str
    active_characters: tuple[Mapping[str, Any], ...]
    current_relations: tuple[Mapping[str, Any], ...]
    open_threads: tuple[Mapping[str, Any], ...]
    hard_rules: tuple[str, ...]
    # ``recent_text`` is the compressed world timeline. This optional field
    # lets production callers supply the complete immediately preceding
    # chapter without replacing that compact timeline.
    previous_chapter_text: str = ""
    plan: ChapterPlan | None = None
    muse_candidates: tuple[MuseProposal, ...] = ()
    actor_advice: tuple[ActorAdvice, ...] = ()
    # AuthorMind's pre-actor cast selection. This is a proposal only and is
    # never treated as a world fact.
    selected_cast: tuple[Mapping[str, Any], ...] = ()
    # Current slice of the book/volume/chapter authorial route plan.
    narrative_slice: Mapping[str, Any] | None = None
    # All currently known cards are supplied to the binder. Author and Actor
    # still receive only the person-facing projection, while the binder must
    # resolve existing things and places in relation/component claims.
    known_entities: tuple[Mapping[str, Any], ...] = ()
    # Set for character-local ActorMind calls. It prevents a provider that
    # returns advice for every visible person from leaking duplicate advice
    # into the requested actor's handoff packet.
    actor_id: str | None = None
    # Versioned growth packets are derived from committed character
    # components. Planned deltas may be supplied by AuthorMind, while only
    # observed and committed deltas are allowed to affect future ActorMind
    # calls.
    character_profiles: tuple[Mapping[str, Any], ...] = ()
    snapshot_branch: str = ""
    snapshot_head: int = 0
    # ReaderMind's audience signal. This is preference data, never a world
    # fact. AuthorMind may use it when selecting the next route.
    audience_profile: Mapping[str, Any] | None = None
    # Optional prose-style conditioning. It has no world-state authority.
    style_profile: Mapping[str, Any] | None = None
    memories: tuple[Mapping[str, Any], ...] = ()
    private_view: bool = False

    def __post_init__(self):
        if type(self.chapter) is not int or self.chapter < 1:
            raise ValueError("context_chapter")
        _text(self.task, "context_task")
        _text(self.recent_text, "context_recent_text", allow_empty=True)
        _text(self.previous_chapter_text, "context_previous_chapter_text", allow_empty=True)
        object.__setattr__(self, "hard_rules", _tuple_strings(self.hard_rules, "hard_rule"))
        if self.plan is not None and not isinstance(self.plan, ChapterPlan):
            raise TypeError("context_plan")
        if any(not isinstance(x, MuseProposal) for x in self.muse_candidates):
            raise TypeError("context_muse_candidates")
        if any(not isinstance(x, ActorAdvice) for x in self.actor_advice):
            raise TypeError("context_actor_advice")
        if isinstance(self.selected_cast, (str, bytes)):
            raise TypeError("context_selected_cast")
        if any(not isinstance(x, Mapping) for x in self.selected_cast):
            raise TypeError("context_selected_cast")
        if self.narrative_slice is not None and not isinstance(self.narrative_slice, Mapping):
            raise TypeError("context_narrative_slice")
        if self.actor_id is not None:
            _id(self.actor_id, "context_actor_id")
        if isinstance(self.character_profiles, (str, bytes)):
            raise TypeError("context_character_profiles")
        if any(not isinstance(x, Mapping) for x in self.character_profiles):
            raise TypeError("context_character_profiles")
        if self.snapshot_branch:
            _id(self.snapshot_branch, "snapshot_branch")
        if type(self.snapshot_head) is not int or self.snapshot_head < 0:
            raise ValueError("snapshot_head")
        if self.audience_profile is not None and not isinstance(self.audience_profile, Mapping):
            raise TypeError("audience_profile")
        if self.style_profile is not None and not isinstance(self.style_profile, Mapping):
            raise TypeError("style_profile")

    def to_dict(self) -> dict[str, Any]:
        return _plain(self)

