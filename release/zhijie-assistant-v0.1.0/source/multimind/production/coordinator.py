"""Single-chapter transactional coordinator for the production architecture."""
from __future__ import annotations

from dataclasses import dataclass, asdict, replace
import difflib
import re
from typing import Any, Callable, Iterable, Mapping

from ..knowledge197 import KnowledgeBase
from .context import compile_writer_context, volume_writer_context
from .contracts import (
    ActorAdvice, ChapterPlan, GuardConflict, GuardReport, LedgerProposal, MuseProposal,
    PlanBeat, WriterContext,
)
from .litmind import LitMindService
from .narrative import BookPlan
from .style import default_style_profile
from .reading_support import repeated_phrasing, volume_cast
from .qwen import _cross_chapter_echo
from ..world196 import WorldEngine
from ..world_interface import UnifiedWorldInterface


Planner = Callable[[WriterContext], ChapterPlan]
NarrativeSliceProvider = Callable[[int, Any, str, Mapping[str, Any]], Mapping[str, Any] | None]
Muse = Callable[[WriterContext], tuple[MuseProposal, ...]]
Actor = Callable[[WriterContext], tuple[ActorAdvice, ...]]
CastSelector = Callable[[WriterContext], tuple[Mapping[str, Any], ...]]
Writer = Callable[[WriterContext], str]
Binder = Callable[[str, WriterContext, tuple[Any, ...]], LedgerProposal]
Reader = Callable[[str, WriterContext], Any]
Rewriter = Callable[[str, Any, WriterContext], str]
Compressor = Callable[[str, WriterContext, ChapterPlan | None, Any], Mapping[str, Any]]


@dataclass(frozen=True)
class ChapterRunResult:
    chapter: int
    status: str
    draft: str | None
    plan: ChapterPlan | None
    guard: GuardReport | None
    proposal: LedgerProposal | None
    muse_candidates: tuple[MuseProposal, ...] = ()
    actor_advice: tuple[ActorAdvice, ...] = ()
    # ReaderMind is an evaluation layer. Its packet is retained for audit but
    # has no write capability and never becomes a world fact by itself.
    reader_review: Any | None = None
    committed_version: int | None = None
    error: str | None = None
    world_validation: Mapping[str, Any] | None = None
    role_trace: tuple[Mapping[str, Any], ...] = ()
    # ReaderMind's soft signal for the next planning pass. It is deliberately
    # separate from world_validation and is never committed as a fact.
    audience_profile: Mapping[str, Any] | None = None
    # Writer output diagnostics are metadata only. They do not reject a
    # naturally short chapter or pad the prose, but they make early stops and
    # transport truncation visible to the workbench.
    draft_chars: int = 0
    draft_quality: str = "empty"
    # Durable macro-memory produced after commit. It is persisted by the
    # rolling driver and intentionally has no authority over the ledger.
    compression: Mapping[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        def plain(value):
            if hasattr(value, "to_dict"):
                return value.to_dict()
            if isinstance(value, Mapping):
                return {k: plain(v) for k, v in value.items()}
            if isinstance(value, tuple):
                return [plain(v) for v in value]
            if isinstance(value, list):
                return [plain(v) for v in value]
            return value
        return plain(asdict(self))


class ProductionCoordinator:
    """Own the only write capability in the chapter pipeline."""

    def __init__(self, kb: KnowledgeBase, *, branch: str,
                 litmind: LitMindService,
                 planner: Planner, writer: Writer, binder: Binder,
                 muse: Muse | None = None, actor: Actor | None = None,
                 cast_selector: CastSelector | None = None,
                 reader: Reader | None = None,
                 rewriter: Rewriter | None = None,
                 max_review_rewrites: int = 0,
                 hard_rules: Iterable[str] = (),
                 world_engine: WorldEngine | None = None,
                 world_interface: UnifiedWorldInterface | None = None,
                 narrative_plan: BookPlan | None = None,
                 narrative_slice_provider: NarrativeSliceProvider | None = None,
                 audience_profile: Mapping[str, Any] | None = None,
                 style_profile: Mapping[str, Any] | None = None,
                 require_collaborators: bool = False,
                 require_world_engine: bool = False,
                 role_trace_provider: Callable[[], Iterable[Mapping[str, Any]]] | None = None,
                 compressor: Compressor | None = None,
                 require_plan_progress: bool = False, advisory_only: bool = False):
        self.advisory_only = advisory_only
        if not isinstance(kb, KnowledgeBase):
            raise TypeError("knowledge_base")
        if not isinstance(litmind, LitMindService):
            raise TypeError("litmind")
        self.kb = kb
        self.branch = branch
        self.litmind = litmind
        self.planner = planner
        self.writer = writer
        self.binder = binder
        self.muse = muse
        self.actor = actor
        self.cast_selector = cast_selector
        self.reader = reader
        self.rewriter = rewriter
        if type(max_review_rewrites) is not int or max_review_rewrites < 0:
            raise ValueError("max_review_rewrites")
        # ``advisory_only`` softens world-ledger conflicts.  It must not turn
        # off Writer quality checks or ReaderMind whole-chapter rewrites.
        self.max_review_rewrites = max_review_rewrites
        self.hard_rules = tuple(str(x) for x in hard_rules)
        if world_engine is not None and not isinstance(world_engine, WorldEngine):
            raise TypeError("world_engine")
        if world_interface is not None and not isinstance(world_interface, UnifiedWorldInterface):
            raise TypeError("world_interface")
        self.world_engine = world_engine
        if narrative_plan is not None and not isinstance(narrative_plan, BookPlan):
            raise TypeError("narrative_plan")
        self.narrative_plan = narrative_plan
        self.narrative_slice_provider = narrative_slice_provider
        if audience_profile is not None and not isinstance(audience_profile, Mapping):
            raise TypeError("audience_profile")
        self.audience_profile = dict(audience_profile or {})
        if style_profile is None:
            default_style = default_style_profile()
            style_profile = default_style.to_dict() if default_style else None
        self.style_profile = dict(style_profile or {})
        self.world = world_interface or UnifiedWorldInterface(
            kb, branch=branch, litmind=litmind, engine=world_engine)
        self.require_collaborators = bool(require_collaborators)
        self.require_world_engine = bool(require_world_engine)
        self.role_trace_provider = role_trace_provider
        self.compressor = compressor
        self.require_plan_progress = bool(require_plan_progress)

    def run_chapter(self, *, chapter: int, task: str, recent_text: str = "",
                    previous_chapter_text: str = "", story_base: int = 0,
                    handoff_factory: Callable | None = None,
                    allow_plan_fallback: bool = True) -> ChapterRunResult:
        """Run one chapter and atomically append only validated facts."""
        if type(chapter) is not int or chapter < 1:
            raise ValueError("chapter")
        if not isinstance(recent_text, str) or not isinstance(previous_chapter_text, str):
            raise TypeError("chapter_context_text")
        try:
            if self.require_collaborators and (self.muse is None or self.actor is None):
                raise RuntimeError("collaborator_stage_missing")
            if self.require_world_engine and self.world_engine is None:
                raise RuntimeError("world_engine_missing")
            head = self.kb.head(self.branch)
            if chapter != head + 1:
                raise ValueError("chapter_gap")
            snapshot = self.world.snapshot(chapter=head, version=head)
            if self.narrative_slice_provider is not None:
                narrative_slice = self.narrative_slice_provider(
                    chapter, snapshot, recent_text, self.audience_profile)
            else:
                narrative_slice = (self.narrative_plan.slice_for_chapter(chapter)
                                   if self.narrative_plan else None)
            author_slice = narrative_slice
            if isinstance(narrative_slice, Mapping) and "outline_preview" in narrative_slice:
                narrative_slice = {k:v for k,v in narrative_slice.items()
                                   if k not in ("outline_preview", "last_outline_decision", "previous_intent")}
            context = compile_writer_context(
                snapshot, chapter=chapter, task=task,
                recent_text=recent_text, previous_chapter_text=previous_chapter_text,
                hard_rules=self.hard_rules,
                narrative_slice=narrative_slice, audience_profile=self.audience_profile, style_profile=self.style_profile,
            )
            # MuseMind and ActorMind are proposal-only services.  They never
            # receive a write capability and their output is carried explicitly
            # into the Author and Writer contexts.  Legacy direct callers may
            # omit them for unit tests, while production entry points are strict.
            try:
                muse_candidates = tuple(self.muse(context)) if self.muse else ()
            except (RuntimeError, ValueError, TypeError):
                muse_candidates = _fallback_muse_candidates(context)
            if any(not isinstance(x, MuseProposal) for x in muse_candidates):
                raise TypeError("muse_contract")
            if self.require_collaborators and len(muse_candidates) < 2:
                raise RuntimeError("muse_output_missing")
            context = compile_writer_context(
                snapshot, chapter=chapter, task=task,
                recent_text=recent_text, previous_chapter_text=previous_chapter_text,
                hard_rules=self.hard_rules,
                muse_candidates=muse_candidates, narrative_slice=narrative_slice,
                audience_profile=self.audience_profile, style_profile=self.style_profile,
            )
            # A fresh source snapshot may contain zero entity cards. Use only
            # this chapter's approved cast as acting assignments, never facts.
            planned_cast = volume_cast(narrative_slice)
            selected_cast = planned_cast
            if not selected_cast and self.cast_selector and context.active_characters:
                try:
                    selected_cast = tuple(self.cast_selector(context) or ())
                except (RuntimeError, ValueError, TypeError):
                    selected_cast = ()
            if not selected_cast:
                selected_cast = tuple({
                    "character_id": str(x.get("id")),
                    "label": str(x.get("label", x.get("id", ""))),
                    "reason": "选角服务不可用，按近期正文自动回退",
                    "priority": "3",
                } for x in _select_actor_characters(
                    context.active_characters, recent_text, limit=4))
            context = compile_writer_context(
                snapshot, chapter=chapter, task=task,
                recent_text=recent_text, previous_chapter_text=previous_chapter_text,
                hard_rules=self.hard_rules,
                muse_candidates=muse_candidates, selected_cast=selected_cast,
                narrative_slice=narrative_slice, audience_profile=self.audience_profile, style_profile=self.style_profile,
            )
            # ActorMind gets a deterministic intent brief at this point. It is
            # not an AuthorMind plan and cannot become a fact. This preserves
            # the single final AuthorMind call while giving each actor the
            # selected route, task and cast context it needs.
            actor_brief = _actor_brief(context)
            context = compile_writer_context(
                snapshot, chapter=chapter, task=task,
                recent_text=recent_text,
                previous_chapter_text=previous_chapter_text,
                hard_rules=self.hard_rules, plan=actor_brief,
                muse_candidates=muse_candidates, selected_cast=selected_cast,
                narrative_slice=narrative_slice, audience_profile=self.audience_profile, style_profile=self.style_profile,
            )
            actor_rows = []
            if self.actor:
                # ActorMind is called once per character with that character's
                # authorized view. It never receives the global private state.
                if context.active_characters or planned_cast:
                    # A long source can leave dozens of historical character
                    # cards visible. ActorMind is most useful for characters
                    # in the current scene, so bound the proposal fan-out and
                    # prefer cards whose labels occur in the recent prose.
                    # This keeps the remote route responsive while preserving
                    # the full character ledger for AuthorMind and Binder.
                    for assignment in selected_cast:
                        ident = str(assignment["character_id"])
                        try:
                            actor_task = "根据该人物已经知道的经历、目标和处境提出行动建议。"
                            actor_context = self.world.actor_context(
                                chapter=chapter, actor=ident, task=actor_task,
                                recent_text=recent_text, previous_chapter_text=previous_chapter_text)
                            if planned_cast and not actor_context.active_characters:
                                # No globally private fallback for a first appearance.
                                person = {"id": ident, "kind": "人物", "label": assignment["label"],
                                          "components": {}, "source": "planned_cast"}
                                actor_context = replace(actor_context, active_characters=(person,),
                                                        known_entities=(), current_relations=(),
                                                        open_threads=(), character_profiles=())
                            if narrative_slice is not None:
                                actor_context = replace(
                                    actor_context, plan=actor_brief,
                                    muse_candidates=muse_candidates,
                                    selected_cast=selected_cast,
                                    narrative_slice=narrative_slice)
                            else:
                                actor_context = replace(
                                    actor_context, plan=actor_brief,
                                    muse_candidates=muse_candidates,
                                    selected_cast=selected_cast)
                            actor_rows.extend(self.actor(actor_context))
                        except (RuntimeError, ValueError, TypeError):
                            continue
                else:
                    actor_rows.extend(self.actor(replace(
                        context, plan=actor_brief,
                        muse_candidates=muse_candidates,
                        selected_cast=selected_cast)))
            actor_advice = tuple(actor_rows)
            if any(not isinstance(x, ActorAdvice) for x in actor_advice):
                raise TypeError("actor_contract")
            # A long novel can contain dozens of historical characters. Every
            # actor may be queried for an independent proposal, but AuthorMind
            # receives only a bounded handoff. Recent mentions are preferred,
            # and the remaining slots preserve stable iteration order.
            actor_advice = _select_actor_handoffs(
                actor_advice, context, limit=8)
            context = compile_writer_context(
                snapshot, chapter=chapter, task=task, recent_text=recent_text,
                previous_chapter_text=previous_chapter_text,
                hard_rules=self.hard_rules, muse_candidates=muse_candidates,
                actor_advice=actor_advice, selected_cast=selected_cast,
                narrative_slice=narrative_slice, audience_profile=self.audience_profile, style_profile=self.style_profile,
            )
            try:
                context = replace(context, narrative_slice=author_slice)
                plan = self.planner(context)
            except (RuntimeError, ValueError, TypeError):
                if not allow_plan_fallback:
                    raise
                plan = _fallback_plan(context)
            if not isinstance(plan, ChapterPlan):
                if not allow_plan_fallback:
                    raise ValueError("missing_chapter_plan")
                plan = _fallback_plan(context)
            if handoff_factory is not None and self.narrative_slice_provider is not None:
                # An urgent pre-writer meeting may have activated a new world edition.
                fresh = self.narrative_slice_provider(chapter, snapshot, recent_text, self.audience_profile)
                narrative_slice = {k:v for k,v in fresh.items()
                                   if k not in ("outline_preview", "last_outline_decision", "previous_intent")}
            # Route progress remains a production contract even when LitMind
            # runs in advisory mode. Advisory mode softens world-rule review,
            # but it must never permit a whole chapter to replay old events.
            if self.require_plan_progress:
                issues = _plan_progress_issues(plan, context)
                if issues:
                    # A missing route-accounting packet is a planning failure,
                    # not a prose failure. Give AuthorMind one explicit retry
                    # before allowing any writer call.
                    retry_context = replace(
                        context,
                        task=(context.task + "\n规划校验未通过：" + "；".join(issues) +
                              "。请重新规划并完整填写volume_progress、book_progress、"
                              "新状态变化和本章新增事件，且不得复用已完成事件。"),
                    )
                    try:
                        retry_plan = self.planner(retry_context)
                    except (RuntimeError, ValueError, TypeError):
                        retry_plan = None
                    if isinstance(retry_plan, ChapterPlan):
                        plan = retry_plan
                        issues = _plan_progress_issues(plan, context)
                    if issues:
                        return ChapterRunResult(
                            chapter, "rejected_plan", None, plan, None, None,
                            muse_candidates, actor_advice, None,
                            error="plan_progress_missing:" + "|".join(issues),
                        )
            context = compile_writer_context(
                snapshot, chapter=chapter, task=task, recent_text=recent_text,
                previous_chapter_text=previous_chapter_text,
                hard_rules=self.hard_rules, plan=plan,
                muse_candidates=muse_candidates, actor_advice=actor_advice,
                selected_cast=selected_cast,
                narrative_slice=narrative_slice, audience_profile=self.audience_profile, style_profile=self.style_profile,
            )
            guard = self.litmind.preflight(plan, context)
            if self.advisory_only:
                notes = tuple(GuardConflict("plan_progress", issue, "warning")
                              for issue in _plan_progress_issues(plan, context))
                notes += tuple(replace(c, severity="warning") for c in guard.hard_conflicts)
                if notes or guard.warnings:
                    context = replace(context, task=context.task + "\n连续性提醒，仅供参考：" +
                                      "；".join(c.message for c in notes + guard.warnings))
                guard = replace(guard, allowed=True, hard_conflicts=(), warnings=guard.warnings + notes)
            if not guard.allowed:
                return ChapterRunResult(
                    chapter, "rejected_hard", None, plan, guard, None,
                    muse_candidates, actor_advice, None,
                    error="preflight_hard_conflict",
                )
            writer_context = volume_writer_context(context)
            draft = self.writer(writer_context)
            if not isinstance(draft, str) or not draft.strip():
                raise ValueError("empty_draft")
            previous_for_repetition = previous_chapter_text
            if not previous_for_repetition and isinstance(narrative_slice, Mapping):
                ending = narrative_slice.get("previous_chapter_ending")
                if (isinstance(ending, Mapping) and
                        ending.get("chapter") == chapter - 1):
                    previous_for_repetition = str(ending.get("text", "") or "")
            repetition_issue = _draft_repetition_issue(
                draft, previous_for_repetition)
            if not repetition_issue and _cross_chapter_echo(previous_for_repetition, draft):
                repetition_issue = "cross_chapter_echo"
            if repetition_issue:
                return ChapterRunResult(
                    chapter, "rejected_repetition", draft, plan, guard, None,
                    muse_candidates, actor_advice, None,
                    error=repetition_issue,
                    audience_profile=dict(self.audience_profile),
                    draft_chars=len(draft), draft_quality=_draft_quality(draft),
                )
            # ReaderMind runs only after the complete chapter exists. It may
            # request one or more whole-chapter revisions through the explicit
            # rewriter hook. It cannot mutate the KB or bypass world checks.
            reader_review = None
            review_count = 0
            if self.reader is not None:
                while True:
                    reader_review = self.reader(draft, context)
                    requires = _review_requires_rewrite(reader_review)
                    if (not requires or self.rewriter is None or
                            review_count >= self.max_review_rewrites):
                        break
                    draft = self.rewriter(draft, reader_review, writer_context)
                    if not isinstance(draft, str) or not draft.strip():
                        raise ValueError("empty_review_rewrite")
                    review_count += 1
                self.audience_profile = _audience_profile_from_review(
                    reader_review, previous=self.audience_profile)
                history, notes = repeated_phrasing(
                    draft, self.audience_profile.get("_phrasing", ()))
                self.audience_profile["_phrasing"] = history
                self.audience_profile["avoid_repetition"] = list(dict.fromkeys(
                    notes + self.audience_profile.get("avoid_repetition", [])))[:6]
            # Postflight repair loop. A Binder/LitMind conflict is feedback to
            # the writer, not an automatic stop. Rewriting is whole-chapter,
            # then ReaderMind and BinderMind inspect the new draft again.
            while True:
                candidates = self.world.extract(draft, context)
                proposal = self.binder(draft, context, candidates)
                if not isinstance(proposal, LedgerProposal):
                    raise TypeError("ledger_contract")
                # Growth has a two-step lifecycle. Binder may only report an
                # evidence-backed ``observed_deltas`` packet. After the complete
                # chapter has passed the postflight boundary, Coordinator seals
                # that packet into ``committed_deltas`` before WorldEngine and the
                # KnowledgeBase see it. A model cannot self-certify a planned arc.
                proposal = _seal_character_growth(proposal, context)
                if self.advisory_only and proposal.hard_conflicts:
                    # Keep the prose. Quarantine disputed claims outside the fact ledger.
                    disputed = tuple(replace(c, severity="warning") for c in proposal.hard_conflicts)
                    proposal = replace(proposal, claims=(), hard_conflicts=(),
                                       warnings=proposal.warnings + disputed)
                if not proposal.hard_conflicts:
                    break
                if self.rewriter is None or review_count >= self.max_review_rewrites:
                    return ChapterRunResult(
                        chapter, "rejected_hard", draft, plan, guard, proposal,
                        muse_candidates, actor_advice, reader_review,
                        error="postflight_hard_conflict",
                    )
                repair = {
                    "rewrite_required": True,
                    "must_fix": [item.message for item in proposal.hard_conflicts],
                    "strengths": (),
                    "next_plot_demands": (),
                    "reader_questions": (),
                    "reason": "世界账本后置核验发现确定性连续性问题。保留合法文学表达，修复列出的事实冲突。",
                }
                draft = self.rewriter(draft, repair, writer_context)
                if not isinstance(draft, str) or not draft.strip():
                    raise ValueError("empty_postflight_rewrite")
                review_count += 1
                if self.reader is not None:
                    reader_review = self.reader(draft, context)
            # Evidence offsets are local to this chapter, while KnowledgeBase
            # validates audience and memory timestamps on one book-wide story
            # axis.  Preserve the old explicit override, but when callers use
            # the default zero on a non-empty branch, continue from the last
            # committed story tick instead of creating premature observations.
            effective_story_base = story_base
            if effective_story_base == 0 and head:
                effective_story_base = self.kb.story_head(self.branch)
            submission = self.world.prepare(
                chapter=chapter, draft=draft, claims=proposal.claims,
                snapshot=snapshot, story_base=effective_story_base)
            world_validation = submission.validation
            compression = None
            if self.compressor is not None:
                try:
                    compression = dict(self.compressor(draft, context, plan, reader_review) or {})
                    compression.setdefault("chapter", chapter)
                    if not str(compression.get("macro_summary", "")).strip():
                        compression["status"] = "compression_invalid"
                        compression["error"] = "missing_macro_summary"
                except Exception as exc:
                    compression = {
                        "chapter": chapter,
                        "status": "compression_failed",
                        "error": f"{type(exc).__name__}:{exc}",
                    }
                if compression.get("status") in {"compression_failed", "compression_invalid"}:
                    # Do not seal a chapter when the memory packet that the
                    # next AuthorMind pass requires is missing. This keeps
                    # KnowledgeBase and rolling memory on the same boundary.
                    return ChapterRunResult(
                        chapter, "rejected_compression", draft, plan, guard, proposal,
                        muse_candidates, actor_advice, reader_review,
                        error=str(compression.get("error", "compression_failed")),
                        world_validation=world_validation,
                        audience_profile=dict(self.audience_profile),
                        draft_chars=len(draft), draft_quality=_draft_quality(draft),
                        compression=compression,
                    )
            commit_options = {}
            if handoff_factory is not None:
                commit_options["handoff"] = handoff_factory(plan, compression, self.audience_profile)
            version = self.world.commit(
                chapter=chapter, draft=draft, submission=submission,
                expected=head, **commit_options)
            trace = tuple(self.role_trace_provider() or ()) if self.role_trace_provider else ()
            return ChapterRunResult(
                chapter, proposal.status, draft, plan, guard, proposal,
                muse_candidates, actor_advice, reader_review,
                committed_version=version, world_validation=world_validation,
                role_trace=trace, audience_profile=dict(self.audience_profile),
                draft_chars=len(draft), draft_quality=_draft_quality(draft),
                compression=compression,
            )
        except Exception as exc:
            message = f"{type(exc).__name__}:{exc}"
            retryable = any(token in message.lower() for token in (
                "qwen_http_", "provider_http_", "qwen_unreachable",
                "provider_unreachable", "timeout", "incomplete_response",
                "connectionerror"))
            return ChapterRunResult(
                chapter, "paused_retryable" if retryable else "rejected_hard",
                None, None, None, None,
                (), (), None,
                error=message,
                role_trace=(tuple(self.role_trace_provider() or ())
                            if self.role_trace_provider else ()),
            )


def _draft_quality(text: str | None) -> str:
    """Classify Writer output without imposing a fixed chapter length."""
    count = len(text.strip()) if isinstance(text, str) else 0
    if count == 0:
        return "empty"
    if count < 1000:
        return "very_short"
    if count < 2500:
        return "short"
    if count < 4500:
        return "compact"
    if count <= 7000:
        return "chapter_range"
    return "long"


def _draft_repetition_issue(draft: str, previous: str) -> str:
    """Reject a chapter that is effectively a replay of its predecessor.

    This is deliberately a coarse chapter-level safeguard. Literary echoes
    remain allowed, while an exact or near-exact full chapter cannot enter the
    ledger and poison every following compression packet.
    """
    if not isinstance(draft, str) or not isinstance(previous, str):
        return ""
    left = re.sub(r"\s+", "", draft).strip()
    right = re.sub(r"\s+", "", previous).strip()
    if len(left) < 1200 or len(right) < 1200:
        return ""
    if left == right:
        return "duplicate_chapter_exact"
    ratio = difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()
    if ratio >= 0.96:
        return f"duplicate_chapter_similarity:{ratio:.4f}"
    return ""


def _review_requires_rewrite(review: Any) -> bool:
    """Read the review contract without coupling Coordinator to one model.

    ReaderMind implementations may return the canonical ``ReaderReview``
    dataclass or a JSON mapping. Only an explicit truthy request is actionable.
    Scores and prose feedback remain advisory, so a slow or experimental scene
    is never rejected merely because a reader score is low.
    """
    if review is None:
        return False
    if isinstance(review, Mapping):
        return bool(review.get("requires_rewrite", review.get("rewrite_required", False)))
    for name in ("requires_rewrite", "rewrite_required"):
        value = getattr(review, name, None)
        if value is not None:
            return bool(value)
    return False


def _audience_profile_from_review(review: Any, *, previous: Mapping[str, Any]) -> dict[str, Any]:
    """Turn ReaderMind feedback into a soft next-chapter audience packet."""
    profile = dict(previous or {})
    if review is None:
        return profile
    if isinstance(review, Mapping):
        demands = review.get("next_plot_demands", review.get("reader_demands", ()))
        questions = review.get("reader_questions", review.get("questions", ()))
        strengths = review.get("strengths", review.get("keep", ()))
        novelty = review.get("novelty", review.get("novelty_score"))
        boredom = review.get("boredom_risk", review.get("boredom"))
    else:
        demands = getattr(review, "next_plot_demands", ())
        questions = getattr(review, "reader_questions", ())
        strengths = getattr(review, "strengths", ())
        novelty = getattr(review, "novelty", None)
        boredom = getattr(review, "boredom_risk", None)
    def clean(value):
        if isinstance(value, str):
            return [value] if value.strip() else []
        if isinstance(value, (list, tuple)):
            return [str(x) for x in value if str(x).strip()][:8]
        return []
    def field(row, name, default=None):
        return row.get(name, default) if isinstance(row, Mapping) else getattr(row, name, default)
    profile["revision_notes"] = clean(field(review, "must_fix"))[:4]
    profile["emotion_beats"] = [
        {"scene": str(field(x, "scene", ""))[:60], "emotion": str(field(x, "emotion", ""))[:40],
         "intensity": field(x, "intensity"), "grounded": bool(field(x, "evidence"))}
        for x in (field(review, "emotional_curve", ()) or ())[-6:]]
    profile["current_expectations"] = clean(demands)
    profile["open_questions"] = clean(questions)
    profile["preferred_focus"] = clean(strengths)
    if novelty is not None:
        profile["novelty"] = float(novelty)
    profile["avoid_repetition"] = [
        x for x in profile["revision_notes"] if re.search("重复|雷同|复述|套话|单调", x)]
    if boredom is not None and float(boredom) >= 0.55 and not profile["avoid_repetition"]:
        profile["avoid_repetition"] = ["减少重复场景"]
    return profile


def _select_actor_handoffs(advice: tuple[ActorAdvice, ...],
                           context: WriterContext, *, limit: int) -> tuple[ActorAdvice, ...]:
    if len(advice) <= limit:
        return advice
    recent = str(context.recent_text)
    labels = {
        str(item.get("id")): str(item.get("label", ""))
        for item in context.active_characters if isinstance(item, Mapping)
    }
    ids = []
    for item in context.active_characters:
        ident = str(item.get("id"))
        label = labels.get(ident, "")
        if ident and label and label in recent and ident not in ids:
            ids.append(ident)
    for item in advice:
        if item.character_id not in ids:
            ids.append(item.character_id)
    selected = set(ids[:limit])
    return tuple(item for item in advice if item.character_id in selected)[:limit]


def _select_actor_characters(characters: tuple[Mapping[str, Any], ...],
                             recent_text: str, *, limit: int) -> tuple[Mapping[str, Any], ...]:
    """Choose a bounded, scene-relevant ActorMind fan-out.

    The canonical snapshot remains complete. This only controls which
    character-local proposals are requested for one chapter. Explicitly
    mentioned names win, then the newest cards by their component timestamps,
    with stable input order as the final tie-breaker.
    """
    if len(characters) <= limit:
        return characters
    recent = str(recent_text)
    def score(row):
        label = str(row.get("label", "")) if isinstance(row, Mapping) else ""
        components = row.get("components", {}) if isinstance(row, Mapping) else {}
        stamps = [item.get("as_of", -1) for item in components.values()
                  if isinstance(item, Mapping) and isinstance(item.get("as_of"), int)] 
        return (bool(label and label in recent), max(stamps, default=-1))
    ranked = sorted(enumerate(characters), key=lambda pair: score(pair[1]), reverse=True)
    return tuple(row for _, row in ranked[:limit])


def _fallback_muse_candidates(context: WriterContext) -> tuple[MuseProposal, ...]:
    """Keep the pipeline structurally valid when MuseMind is unavailable."""
    task = str(context.task).strip() or "推进当前故事"
    return (
        MuseProposal("fallback_1", task, "维持当前冲突并推进后果", "稳健推进"),
        MuseProposal("fallback_2", task, "展开人物选择造成的后果", "角色驱动"),
    )


def _plan_progress_issues(plan: ChapterPlan, context: WriterContext) -> list[str]:
    """Deterministically check route accounting before prose generation.

    The model may phrase a goal freely, but it must expose enough structured
    evidence for the host to distinguish a new chapter from a replay. This is
    deliberately a gate only when ``require_plan_progress`` is enabled, so
    small unit-test pipelines can still exercise the older contract.
    """
    route = context.narrative_slice if isinstance(context.narrative_slice, Mapping) else {}
    if not route:
        return []
    issues: list[str] = []
    target = route.get("chapter_target")
    # A deliberate detour must not be retried for missing the original scene.
    # Progress and repetition checks below still apply to the actual plan.
    changed = ("outline_cursor" in route and
               plan.outline_decision.get("action") in ("insert", "adapt", "merge", "skip"))
    if isinstance(target, Mapping) and not changed:
        target_objective = str(target.get("objective", "")).strip()
        target_events = tuple(str(x).strip() for x in target.get("required_events", ())
                              if str(x).strip())
        target_cast = tuple(x for x in target.get("cast", ()) if isinstance(x, Mapping))
        target_anchor = str(target.get("scene_anchor", "")).strip()

        def overlap(left: str, right: str) -> float:
            """Small semantic guard tolerant of AuthorMind paraphrases."""
            a = re.sub(r"[\s，。！？、：；,.!?;:（）()\"'“”‘’]", "", left)
            b = re.sub(r"[\s，。！？、：；,.!?;:（）()\"'“”‘’]", "", right)
            if not a or not b:
                return 0.0
            if a in b or b in a:
                return 1.0
            grams_a = {a[i:i + 2] for i in range(max(0, len(a) - 1))}
            grams_b = {b[i:i + 2] for i in range(max(0, len(b) - 1))}
            if not grams_a or not grams_b:
                return 0.0
            return len(grams_a & grams_b) / min(len(grams_a), len(grams_b))

        if target_objective and overlap(target_objective, plan.objective) < 0.2:
            issues.append("本章目标偏离卷级章纲")
        if target_events:
            planned = tuple(str(x) for x in plan.used_events if str(x).strip())
            missing = [event for event in target_events
                       if not any(overlap(event, candidate) >= 0.2
                                  for candidate in planned)]
            if missing:
                issues.append("章纲事件未被逐章计划承接:" + "、".join(missing[:2]))
        if target_cast:
            selected_ids = {str(x.get("character_id", x.get("id", "")))
                            for x in plan.selected_cast if isinstance(x, Mapping)}
            selected_ids.discard("")
            missing_cast = [str(x.get("character_id", x.get("label", "")))
                            for x in target_cast
                            if str(x.get("character_id", x.get("id", ""))) not in selected_ids]
            if missing_cast:
                issues.append("章纲核心人物未进入逐章计划:" + "、".join(missing_cast[:2]))
        if target_anchor and issues:
            plan_text = " ".join((plan.objective, *(beat.trigger + beat.action + beat.consequence
                                                    for beat in plan.beats)))
            # A scene anchor is a soft route signal.  Chinese plans often
            # paraphrase a place as a nearby action or sensory detail.  Only
            # block it when the plan already diverges in its objective/event/
            # cast contract, so a valid paraphrase cannot be rejected solely
            # because it omits the anchor's exact wording.
            if overlap(target_anchor, plan_text) < 0.2 and any(
                    marker in "".join(issues)
                    for marker in ("偏离卷级章纲", "章纲事件", "核心人物")):
                issues.append("场景锚点偏离卷级章纲")
    if not str(plan.volume_progress).strip():
        issues.append("缺少卷级推进说明")
    if not str(plan.book_progress).strip():
        issues.append("缺少全书推进说明")
    if not plan.new_state_changes:
        issues.append("缺少新的宏观状态变化")
    if not plan.used_events:
        issues.append("缺少本章事件登记")
    if route.get("is_volume_start") and not any(
            marker in str(plan.book_progress) for marker in ("全书", "终局", "完结", "结局", "最终")):
        issues.append("新卷开篇没有说明本卷与全书终局的关系")
    completed = route.get("completed_chapters", ())
    prior_events = []
    prior_state_changes = []
    prior_objectives = []
    if isinstance(completed, (list, tuple)):
        for row in completed:
            if not isinstance(row, Mapping):
                continue
            prior_events.extend(str(x) for x in row.get("used_events", ()) if str(x).strip())
            prior_state_changes.extend(
                str(x) for x in row.get("new_state_changes", ()) if str(x).strip()
            )
            objective = str(row.get("objective", "")).strip()
            if objective:
                prior_objectives.append(objective)
    registry = route.get("repetition_registry")
    if isinstance(registry, Mapping):
        prior_events.extend(
            str(x) for x in registry.get("used_events", ())
            if str(x).strip()
        )
        prior_state_changes.extend(
            str(x) for x in registry.get("used_state_changes", ())
            if str(x).strip()
        )
    # The first continuation chapter also has a source-volume boundary.  The
    # boundary's events are observations of the entire source volume, rather
    # than a generated route ledger.  Do not compare every historical source
    # sentence with AuthorMind's compact ``used_events`` list.  That caused a
    # false rejection when a planner repeated a background fact such as “被绑
    # 架并关押”, even though the chapter's beats continued after the terminal
    # hospital state.  The explicit ``forbidden_replays`` check below remains
    # strict for the actual terminal events that must never be replayed.
    def compact(value: str) -> str:
        return re.sub(r"[\s，。！？、：；,.!?;:（）()\"'“”‘’]", "", str(value))
    # A continuing mechanism or cost can legitimately be mentioned again in
    # a later chapter. Treating one recurring state as a full chapter replay
    # made the unattended runner regenerate the same plan indefinitely. Keep
    # this gate for a true replay by rejecting only when every registered
    # event is old. In advisory mode this only informs the writer.
    repeated_events = 0
    for event in plan.used_events:
        current = compact(event)
        if current and any(current == compact(old) or
                           (len(current) >= 8 and (current in compact(old) or compact(old) in current))
                           for old in prior_events):
            repeated_events += 1
    if repeated_events >= max(1, (len(plan.used_events) * 3 + 3) // 4):
        issues.append("重复已登记事件:" + str(plan.used_events[0]))
    repeated_changes = 0
    for change in plan.new_state_changes:
        current = compact(change)
        if current and any(current == compact(old) or
                           (len(current) >= 8 and
                            (current in compact(old) or compact(old) in current))
                           for old in prior_state_changes):
            repeated_changes += 1
    if plan.new_state_changes and repeated_changes >= max(
            1, (len(plan.new_state_changes) * 3 + 3) // 4):
        issues.append("重复已登记状态变化:" + str(plan.new_state_changes[0]))
    boundary = route.get("source_boundary")
    if isinstance(boundary, Mapping):
        boundary_chapter = boundary.get("chapter")
        if (isinstance(boundary_chapter, int) and
                context.chapter == boundary_chapter + 1):
            # The source boundary is a hard chronological floor for the first
            # continuation chapter. A plan that treats one of these completed
            # climax beats as a new event must be regenerated before prose.
            forbidden = tuple(str(x) for x in boundary.get("forbidden_replays", ())
                              if str(x).strip())
            for event in plan.used_events:
                matched = next((term for term in forbidden if term in str(event)), None)
                if matched:
                    issues.append("回退到原文终态事件:" + matched)
                    break
    objective = compact(plan.objective)
    if objective and prior_objectives:
        last = compact(prior_objectives[-1])
        if len(objective) >= 10 and len(last) >= 10:
            overlap = sum(1 for token in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9]+", objective)
                          if token in last)
            tokens = max(1, len(re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9]+", objective)))
            if overlap / tokens >= 0.8:
                issues.append("本章目标与上一章高度重复")
    return issues


def _fallback_plan(context: WriterContext) -> ChapterPlan:
    """Minimal causal plan used only after an AuthorMind format failure."""
    route = context.muse_candidates[0].route_id if context.muse_candidates else ""
    decisions = tuple({
        "character_id": str(item.character_id),
        "decision": "adapt",
        "reason": "AuthorMind暂时不可用，由主笔结合角色建议调整",
    } for item in context.actor_advice)
    return ChapterPlan(
        objective=str(context.task)[:180] or "推进剧情",
        beats=(
            PlanBeat("fallback_1", "当前局势", "人物做出选择", "新的阻力", "局势发生变化"),
            PlanBeat("fallback_2", "选择的后果", "人物应对阻力", "信息或行动受限", "人物承担行动的代价"),
        ),
        muse_options=tuple(x.to_dict() for x in context.muse_candidates),
        actor_advice=tuple(x.to_dict() for x in context.actor_advice),
        selected_route_id=route,
        actor_decisions=decisions,
        character_growth=tuple({
            "character_id": item.character_id,
            "planned_growth": item.planned_growth,
            "required_experience": item.required_experience,
        } for item in context.actor_advice if item.planned_growth),
        selected_cast=tuple(context.selected_cast),
    )


def _actor_brief(context: WriterContext) -> ChapterPlan:
    """Build a non-authoritative action brief for ActorMind.

    ActorMind should see the current task and selected Muse route, but asking
    AuthorMind a second time solely to manufacture this packet adds latency
    and makes the role trace misleading. The brief is intentionally marked by
    its generic beat and is never sent to LitMind or WriterMind as the final
    chapter plan.
    """
    route = next((item for item in context.muse_candidates
                  if item.route_id == str(
                      context.selected_cast[0].get("route_id", "")
                      if context.selected_cast and isinstance(context.selected_cast[0], Mapping)
                      else "")), None)
    if route is None and context.muse_candidates:
        route = context.muse_candidates[0]
    objective = str(context.task).strip() or "推进当前剧情"
    if route is not None:
        objective = f"{objective}。参考已选创意路线：{route.premise}"
    return ChapterPlan(
        objective=objective[:180],
        beats=(PlanBeat("actor_brief", "本章开始", "根据目标采取行动",
                        "人物处境与既有规则", "行动将产生可追踪后果"),),
        selected_cast=tuple(context.selected_cast),
        selected_route_id=route.route_id if route is not None else "",
    )


def _seal_character_growth(proposal: LedgerProposal,
                           context: WriterContext) -> LedgerProposal:
    """Promote observed character deltas only at the chapter commit boundary.

    The function is deliberately pure. It does not touch the database and it
    keeps all ordinary claims byte-for-byte unchanged. Existing committed
    deltas come from the canonical snapshot. New deltas come only from a
    Binder claim whose evidence will still be checked by WorldEngine and
    KnowledgeBase in the next steps.
    """
    profiles = {
        str(item.get("character_id")): item.get("arc", {})
        for item in context.character_profiles
        if isinstance(item, Mapping)
    }

    def as_list(value):
        if value is None or value == "":
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, (list, tuple)):
            return list(value)
        return [value]

    def append_unique(target, values):
        for value in values:
            if value not in target:
                target.append(value)
        return target

    def planned_for(subject):
        """Collect the current chapter's intended growth for one character."""
        rows = []
        plan = context.plan
        if plan is not None:
            for item in getattr(plan, "character_growth", ()):
                if not isinstance(item, Mapping):
                    continue
                if str(item.get("character_id", item.get("id", ""))) != str(subject):
                    continue
                value = (item.get("planned_growth") or item.get("growth") or
                         item.get("description") or item.get("target"))
                if value:
                    rows.append(str(value))
                relation = item.get("planned_relationship_change") or item.get("relationship_change")
                if relation:
                    rows.append(str(relation))
        for advice in context.actor_advice:
            if str(advice.character_id) != str(subject):
                continue
            for value in (advice.planned_growth, advice.planned_relationship_change):
                if value:
                    rows.append(str(value))
        return rows

    def resolution(planned, observed):
        """Record plan execution without allowing the plan to become fact."""
        observed_text = "；".join(str(x) for x in observed).strip()
        if not observed_text:
            return [{"planned": item, "status": "deferred"} for item in planned]
        result = []
        observed_tokens = set(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{2,}", observed_text))
        for item in planned:
            item_text = str(item)
            item_tokens = set(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{2,}", item_text))
            overlap = item_text in observed_text or bool(item_tokens & observed_tokens)
            result.append({"planned": item_text,
                           "status": "fulfilled" if overlap else "partial"})
        return result

    changed = False
    claims = []
    for claim in proposal.claims:
        if claim.key != "arc_state" or claim.kind != "component":
            claims.append(claim)
            continue
        if not isinstance(claim.value, Mapping):
            claims.append(claim)
            continue
        old = profiles.get(claim.subject, {})
        if not isinstance(old, Mapping):
            old = {}
        packet = dict(claim.value)
        observed = as_list(packet.get("observed_deltas"))
        prior_committed = as_list(old.get("committed_deltas"))
        prior_planned = as_list(old.get("planned_deltas"))
        current_planned = planned_for(claim.subject)
        planned = append_unique(prior_planned, current_planned)
        # A model-supplied committed field has no authority. Only the prior
        # canonical committed history plus this claim's observed evidence may
        # enter the new committed list.
        committed = append_unique(prior_committed, observed)
        packet["observed_deltas"] = observed
        packet["committed_deltas"] = committed
        if planned:
            packet["planned_deltas"] = planned
            packet["growth_resolution"] = resolution(current_planned, observed)
        if packet != claim.value:
            changed = True
            claim = replace(claim, value=packet)
        claims.append(claim)
    if not changed:
        return proposal
    return replace(proposal, claims=tuple(claims))

