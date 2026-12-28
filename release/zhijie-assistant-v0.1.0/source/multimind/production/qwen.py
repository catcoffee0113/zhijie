"""Qwen adapters for the production contracts.

The adapter keeps model prompts compact and converts all model output into
strict Python contracts before the coordinator can use it.
"""
from __future__ import annotations

import math
from contextlib import contextmanager
from contextvars import ContextVar

import json
import re
from difflib import SequenceMatcher
from collections.abc import Mapping
from typing import Any

from ..reading198 import choices, obj, pack
from ..long205.reading import short
from ..muse_profile import route_prompt
from .reading_support import closing_observation, handoff_state, locate, source_identities, volume_cast
from .context import chapter_tail, execution_plan_view, prompt_context
from .style import author_scene_style, planning_preference
from .contracts import (
    ActorAdvice, ChapterPlan, CandidateEvidence, EvidenceSpan, GuardConflict,
    GuardReport, LedgerClaim, LedgerProposal, MuseProposal, PlanBeat,
    ReaderEmotionPoint, ReaderReview, WriterContext,
)
from .narrative import BookFoundation, BookPlan, VolumePlan, PlannedChapter, outline_step


_original_pass = ContextVar("original_single_pass", default=False)


@contextmanager
def original_single_pass():
    """Opt in for one V4 call tree. Never change the shared continuation client."""
    token = _original_pass.set(True)
    try:
        yield
    finally:
        _original_pass.reset(token)


def _writer_repetition(text: str) -> bool:
    """Detect obvious long-form loops without judging ordinary repetition.

    A repeated word or a recurring catchphrase is valid prose.  Exact repeated
    paragraphs or dialogue lines appearing three times are a generation loop,
    especially when they occupy a material part of the draft.
    """
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    if len(paragraphs) >= 8:
        counts = {}
        for paragraph in paragraphs:
            if len(paragraph) >= 24:
                counts[paragraph] = counts.get(paragraph, 0) + 1
        repeated = sum(count - 1 for count in counts.values() if count >= 3)
        if repeated >= 2 or repeated / max(1, len(paragraphs)) >= 0.12:
            return True
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    counts = {}
    for line in lines:
        if len(line) >= 18:
            counts[line] = counts.get(line, 0) + 1
    return any(count >= 4 for count in counts.values())


def _cross_chapter_echo(previous: str, current: str) -> bool:
    """Detect a new chapter that echoes the preceding chapter verbatim.

    Carrying one sentence or a short image across a chapter boundary is valid.
    Copying a long prefix is a generation failure, even when every repeated
    paragraph is unique inside the new draft. This check is deliberately based
    on the immediate previous chapter only and never edits prose silently.
    """
    if not isinstance(previous, str) or not isinstance(current, str):
        return False
    old = re.sub(r"\s+", "", previous)
    new = re.sub(r"\s+", "", current)
    if len(old) < 500 or len(new) < 500:
        return False
    prefix = 0
    for left, right in zip(old, new):
        if left != right:
            break
        prefix += 1
    if prefix >= 1500 or (prefix >= 900 and prefix / min(len(old), len(new)) >= 0.25):
        return True
    old_paras = [re.sub(r"\s+", "", p) for p in re.split(r"\n\s*\n+", previous) if p.strip()]
    new_paras = [re.sub(r"\s+", "", p) for p in re.split(r"\n\s*\n+", current) if p.strip()]
    if old_paras and new_paras:
        # A common failure is copying the predecessor's final paragraph as
        # the successor's opening.  The old check only compared both chapter
        # prefixes, so it missed this boundary echo when the chapters had
        # different openings.  A paragraph of this size is more than a valid
        # one-sentence carryover and should trigger a whole-chapter retry.
        tail = old_paras[-1]
        first = new_paras[0]
        if len(tail) >= 80 and first.startswith(tail):
            return True
    if len(old_paras) >= 2 and len(new_paras) >= 2:
        same = sum(a == b and len(a) >= 120 for a, b in zip(old_paras[:4], new_paras[:4]))
        if same >= 2:
            return True
    return SequenceMatcher(None, old[:2400], new[:2400]).ratio() >= 0.78


def _previous_chapter_for_echo(context: WriterContext) -> str:
    """Return the predecessor available to the Writer quality gate.

    Production volume rolling now passes the complete immediately preceding
    chapter.  The fallback accepts old packets containing a bounded ending so
    archived contexts can still be diagnosed, but new requests do not create
    that duplicate field.
    """
    direct = str(getattr(context, "previous_chapter_text", "") or "").strip()
    if direct:
        return direct
    route = context.narrative_slice if isinstance(context.narrative_slice, Mapping) else {}
    ending = route.get("previous_chapter_ending")
    if isinstance(ending, Mapping) and ending.get("chapter") == context.chapter - 1:
        return str(ending.get("text", "") or "")
    return ""


def _writer_machine_style(text: str) -> bool:
    """Flag explanatory template prose that replaces concrete narration.

    These phrases are not forbidden in isolation.  A draft is retried only
    when several of them occur together or when a sentence joins a first-
    person conclusion with a generic obligation/consequence formula.
    """
    templates = (
        "我知道", "我明白", "我们必须", "我们已经没有退路",
        "否则等待我们的", "从这一刻起", "这意味着", "命运",
        "无尽的压迫", "某种微妙的变化", "眼中闪过一丝坚定",
        "心中升起一股希望", "我下定决心",
    )
    hits = sum(text.count(item) for item in templates)
    if hits >= 4:
        return True
    for sentence in re.split(r"[。！？!?]\s*", text):
        if ("我知道" in sentence or "我们必须" in sentence) and \
                ("否则" in sentence or "这意味着" in sentence or "没有退路" in sentence):
            return True
    return False


PLAN_SCHEMA = obj(
    objective=short(180),
    beats=dict(type="array", minItems=2, maxItems=6, items=obj(
        id=short(20), trigger=short(120), action=short(160),
        obstacle=short(120), consequence=short(160))),
    character_goals=dict(type="array", maxItems=8, items=dict(type="object")),
    character_growth=dict(type="array", maxItems=8, items=dict(type="object")),
    relationship_changes=dict(type="array", maxItems=8, items=short(220)),
    ending_question=short(180),
    hard_constraints=dict(type="array", maxItems=12, items=short(160)),
    inspiration_notes=dict(type="array", maxItems=6, items=short(160)),
    selected_route_id=short(80),
    selected_cast=dict(type="array", maxItems=8, items=dict(type="object")),
    actor_decisions=dict(type="array", maxItems=12, items=obj(
        character_id=short(100), decision=choices("adopt", "adapt", "decline"),
        reason=short(240))),
    volume_progress=short(260),
    book_progress=short(260),
    resolved_threads=dict(type="array", maxItems=8, items=short(220)),
    advanced_threads=dict(type="array", maxItems=8, items=short(220)),
    new_state_changes=dict(type="array", minItems=1, maxItems=8, items=short(220)),
    used_events=dict(type="array", minItems=1, maxItems=8, items=short(220)),
    repetition_risk=short(260),
)

# The historical DeepSeek volume chain produced a usable causal outline
# before WriterMind saw the chapter. Keep the legacy short plan for callers
# outside production, but require five to eight ordered beats in the volume
# route. Purpose and constraint make each beat executable and stop AuthorMind
# from collapsing a whole chapter into two abstract exchanges.
_VOLUME_BEAT_SCHEMA = obj(
    id=short(20), purpose=short(120), trigger=short(120), action=short(160),
    obstacle=short(120), constraint=short(120), consequence=short(160),
)

# Preserve the internal ChapterPlan API while keeping history and intent distinct in model I/O.
VOLUME_CHAPTER_SCHEMA = obj(**{
    ("planned_events" if key == "used_events" else key): value
    for key, value in PLAN_SCHEMA["properties"].items()
    if key != "ending_question"
})
VOLUME_CHAPTER_SCHEMA["properties"]["beats"] = dict(
    type="array", minItems=5, maxItems=8, items=_VOLUME_BEAT_SCHEMA)
DYNAMIC_CHAPTER_SCHEMA = obj(
    outline_decision=obj(last_action_quote=short(60), knowledge_gap=short(150),
                         missed_actions=short(160), new_development=short(160), reason=short(220),
                         action=choices("follow", "adapt", "insert", "merge", "skip"),
                         revision=short(180), opening_action=short(140), carry_forward=short(220)),
    **VOLUME_CHAPTER_SCHEMA["properties"])
# The expanded 5–8 beat JSON exceeded the old 2,600-token allowance before
# progress fields could be returned. This is a ceiling, not a length target.
VOLUME_PLAN_TOKENS = 6144

_WORLD_REQUEST_SCHEMA_ITEM = obj(
    trigger_id=short(64),
    target_chapter=dict(type="integer", minimum=1, maximum=100000),
    target_outline_id=short(64),
    question=short(260),
    required_for=short(220),
    references=dict(type="array", minItems=0, maxItems=8, items=short(64)),
    fallback=short(220),
)

CHAPTER_MUSE_SCHEMA = obj(candidates=dict(type="array", minItems=2, maxItems=2, items=obj(
    premise=short(130), novelty=short(100), emotional_direction=short(60), reader_payoff=short(80))))


_CLAIM = obj(
    subject=short(100), kind=choices("component", "entity", "relation"),
    key=short(100), value=dict(), quote=short(120),
    audience=dict(type="array", items=short(100)), reader=dict(type="boolean"),
    materiality=choices("major", "continuity"),
    epistemic=choices("fact", "creative", "hypothesis"),
)

# Optional fields preserve older providers' objective-only payloads.
_CLAIM["properties"].update(
    memory_observer=short(100), memory_speaker=short(100),
    memory_mode=choices("亲历","相信","听闻","怀疑","推测","意图","梦境","撤回","待核"))
LEDGER_SCHEMA = obj(
    hard_conflicts=dict(type="array", items=short(240)),
    warnings=dict(type="array", items=short(240)),
    claims=dict(type="array", maxItems=4, items=_CLAIM),
)

MUSE_SCHEMA = obj(
    candidates=dict(type="array", minItems=2, maxItems=4, items=obj(
        route_id=short(24), premise=short(220),
        emotional_direction=short(160), novelty=short(160),
        risks=dict(type="array", maxItems=4, items=short(120)),
        reader_payoff=short(180), world_impact=short(220),
        creative_assets=dict(type="array", maxItems=6, items=obj(
            kind=short(40), name=short(100), purpose=short(180),
            constraints=dict(type="array", maxItems=5, items=short(140)),
            dependencies=dict(type="array", maxItems=5, items=short(140)),
            introduction_hint=short(180))))),
)

COMPRESSION_SCHEMA = obj(
    ending_quote=short(100), ending_state=short(300),
    macro_summary=short(1200),
    events=dict(type="array", maxItems=6, items=short(240)),
    state_changes=dict(type="array", maxItems=6, items=short(240)),
    causal_consequences=dict(type="array", maxItems=6, items=short(240)),
    open_threads=dict(type="array", maxItems=6, items=short(240)),
    new_entities=dict(type="array", maxItems=6, items=short(160)),
    resolved_threads=dict(type="array", maxItems=6, items=short(220)),
    repetition_keys=dict(type="array", maxItems=5, items=short(160)),
)

ACTOR_SCHEMA = obj(
    advice=dict(type="array", maxItems=12, items=obj(
        character_id=short(100), knows=dict(type="array", maxItems=8, items=short(160)),
        goal=short(180), fear=short(180), proposed_action=short(220),
        constraint=short(180), possible_deviation=short(220),
        planned_growth=short(220), planned_relationship_change=short(220),
        required_experience=short(220), emotional_trajectory=short(180),
        arc_stage=short(120))),
)

CAST_SCHEMA = obj(
    selected_characters=dict(type="array", maxItems=8, items=obj(
        character_id=short(100), reason=short(220), priority=dict(type="integer", minimum=1, maximum=5))),
)

_PLANNED_CHAPTER_SCHEMA = obj(
    number=dict(type="integer", minimum=1),
    objective=short(180),
    required_events=dict(type="array", maxItems=8, items=short(220)),
    route_constraints=dict(type="array", maxItems=8, items=short(180)),
    cast=dict(type="array", maxItems=8, items=obj(
        character_id=short(100), role=short(80), action=short(180))),
    pov_character=short(100),
    character_goals=dict(type="array", maxItems=8, items=dict(type="object")),
    relationship_changes=dict(type="array", maxItems=6, items=short(180)),
    scene_anchor=short(100),
)

_VOLUME_PLAN_SCHEMA = obj(
    volume_id=short(40), title=short(160), purpose=short(220),
    start_chapter=dict(type="integer", minimum=1),
    end_chapter=dict(type="integer", minimum=1),
    central_conflict=short(260),
    turning_points=dict(type="array", maxItems=8, items=short(220)),
    character_arcs=dict(type="array", maxItems=12, items=dict(type="object")),
    # Volume rolling creates chapter plans just in time.  A book plan may
    # therefore carry an empty chapter table instead of forcing AuthorMind to
    # serialize dozens of stale chapter directives in one response.
    chapters=dict(type="array", minItems=0, maxItems=80, items=_PLANNED_CHAPTER_SCHEMA),
)

_ROLLING_VOLUME_OUTLINE_SCHEMA = obj(
    chapters=dict(type="array", minItems=1, maxItems=40,
                  items=_PLANNED_CHAPTER_SCHEMA),
)

BOOK_PLAN_SCHEMA = obj(
    title=short(160), world_rules=dict(type="array", maxItems=24, items=short(220)),
    ending=short(300), volumes=dict(type="array", minItems=1, maxItems=12,
        items=_VOLUME_PLAN_SCHEMA),
)

FOUNDATION_SCHEMA = obj(
    title=short(160),
    world_overview=short(900),
    world_rules=dict(type="array", minItems=3, maxItems=16, items=short(220)),
    proposed_rules=dict(type="array", maxItems=8, items=short(220)),
    ending=short(500),
    main_conflict=short(500),
    character_growth=dict(type="array", maxItems=8, items=obj(
        character_id=short(100), current_state=short(220), target=short(220),
        turning_experience=short(220), relationship_arc=short(220))),
    foreshadowing=dict(type="array", maxItems=12, items=obj(
        id=short(60), setup=short(260), expected_payoff=short(260),
        participants=dict(type="array", maxItems=8, items=short(100)),
        priority=choices("high", "medium", "low"))),
    key_entities=dict(type="array", maxItems=16, items=obj(
        id=short(100), label=short(120), kind=short(40), role=short(220))),
    themes=dict(type="array", maxItems=6, items=short(160)),
    selected_route_id=short(80),
    author_rationale=short(700),
)

READER_REVIEW_SCHEMA = obj(
    emotional_curve=dict(type="array", maxItems=16, items=obj(
        scene=short(120), emotion=short(80), intensity=dict(type="number", minimum=0, maximum=1),
        quote=short(100))),
    engagement=dict(type="number", minimum=0, maximum=1),
    novelty=dict(type="number", minimum=0, maximum=1),
    boredom_risk=dict(type="number", minimum=0, maximum=1),
    confusion_risk=dict(type="number", minimum=0, maximum=1),
    reader_questions=dict(type="array", maxItems=8, items=short(220)),
    must_fix=dict(type="array", maxItems=8, items=short(260)),
    strengths=dict(type="array", maxItems=8, items=short(220)),
    next_plot_demands=dict(type="array", maxItems=8, items=short(220)),
    rewrite_required=dict(type="boolean"),
)

WORLD_PREFLIGHT_SCHEMA = obj(
    allowed=dict(type="boolean"),
    hard_conflicts=dict(type="array", maxItems=12, items=short(240)),
    warnings=dict(type="array", maxItems=12, items=short(240)),
    repairs=dict(type="array", maxItems=12, items=short(240)),
)

SOURCE_READING_SCHEMA = obj(
    summary=short(1200),
    # A postscript/epilogue is part of the source's terminal state.  It must
    # not be treated as an editorial note or skipped when a chapter contains
    # a heading such as "后记" after the apparent climax.
    postscript_present=dict(type="boolean"),
    postscript_summary=short(1400),
    terminal_state=short(1400),
    characters=dict(type="array", maxItems=24, items=short(140)),
    events=dict(type="array", maxItems=24, items=short(220)),
    state_changes=dict(type="array", maxItems=24, items=short(220)),
    causal_links=dict(type="array", maxItems=24, items=short(220)),
    rules=dict(type="array", maxItems=16, items=short(220)),
    open_threads=dict(type="array", maxItems=16, items=short(220)),
    reader_demands=dict(type="array", maxItems=8, items=short(180)),
)
# The terminal fields are optional at the model boundary because the host
# deterministically derives them from the literal source heading and excerpt.
# This keeps older/local Qwen checkpoints compatible while still exposing the
# fields when a model supplies a useful interpretation.
SOURCE_READING_SCHEMA["required"] = [
    "summary", "characters", "events", "state_changes", "causal_links",
    "rules", "open_threads", "reader_demands",
]


# MuseMind is allowed to invent new material, but the vocabulary is kept
# explicit so that a creative proposal can be routed to the correct card type
# later. Unknown labels remain visible as "其他" instead of being mistaken for
# a person, place, or hard world rule.
_ASSET_KIND_ALIASES = {
    "角色": "人物", "人物": "人物", "character": "人物", "person": "人物",
    "地点": "地点", "场所": "地点", "location": "地点",
    "势力": "势力", "组织": "势力", "faction": "势力", "organization": "势力",
    "道具": "道具", "物品": "道具", "item": "道具", "artifact": "道具",
    "功法": "功法", "修炼功法": "功法", "technique": "功法",
    "技能": "技能", "法术": "技能", "skill": "技能",
    "规则": "规则", "世界规则": "规则", "rule": "规则",
    "事件": "事件", "event": "事件", "伏笔": "伏笔", "foreshadow": "伏笔",
}
_ASSET_KINDS = frozenset({"人物", "地点", "势力", "道具", "功法", "技能", "规则", "事件", "伏笔", "其他"})


def _normalize_asset(item: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize MuseMind's creative asset packet without committing it."""
    row = dict(item)
    raw_kind = str(row.get("kind", row.get("type", "其他"))).strip().lower()
    kind = _ASSET_KIND_ALIASES.get(raw_kind, raw_kind)
    if kind not in _ASSET_KINDS:
        kind = "其他"
    constraints = row.get("constraints", ())
    dependencies = row.get("dependencies", ())
    if isinstance(constraints, str):
        constraints = (constraints,)
    if not isinstance(constraints, (list, tuple)):
        constraints = ()
    if isinstance(dependencies, str):
        dependencies = (dependencies,)
    if not isinstance(dependencies, (list, tuple)):
        dependencies = ()
    return {
        "kind": kind,
        "name": str(row.get("name", row.get("label", ""))).strip(),
        "purpose": str(row.get("purpose", row.get("function", ""))).strip(),
        "constraints": tuple(str(x) for x in constraints if str(x).strip()),
        "dependencies": tuple(str(x) for x in dependencies if str(x).strip()),
        "introduction_hint": str(row.get("introduction_hint", row.get("intro", ""))).strip(),
    }


def _route_fingerprint(row: MuseProposal) -> str:
    assets = ";".join(
        f"{item.get('kind', '')}:{item.get('name', '')}:{item.get('purpose', '')}"
        for item in row.creative_assets
    )
    return "|".join((row.premise, row.novelty, row.world_impact, row.reader_payoff, assets))


def _candidate_diversity(rows: tuple[MuseProposal, ...]) -> int:
    """Return the number of meaningfully distinct route clusters."""
    clusters: list[str] = []
    for row in rows:
        current = re.sub(r"[\s，。！？、；：:,.!?\-—_]+", "", _route_fingerprint(row)).lower()
        if not current:
            continue
        if not any(SequenceMatcher(None, current, prior).ratio() >= 0.72 for prior in clusters):
            clusters.append(current)
    return len(clusters)


def _candidate_asset_diversity(rows: tuple[MuseProposal, ...]) -> int:
    """Count distinct creative asset kinds used by MuseMind routes."""
    kinds = set()
    for row in rows:
        for asset in row.creative_assets:
            kind = str(asset.get("kind", "")).strip()
            if kind:
                kinds.add(kind)
    return len(kinds)


_LONG_TERM_MARKERS = (
    "线索", "秘密", "身份", "真相", "证据", "伏笔", "回收", "关系", "冲突",
    "规则", "药物", "控制", "威胁", "承诺", "目标", "契约", "调查", "追查",
    "隐瞒", "后果", "代价", "限制", "权力", "组织",
)
_ORDINARY_FORESHADOW = re.compile(
    r"(愤怒|无助|耐心|吃饭|喝水|燕窝|饮食|泡茶|走进|离开|拿起|放下|穿.{0,8}装|服装|普通对话|一次性|日常动作|练习|训练动作)"
)


def _normalize_foreshadowing(rows: Any) -> tuple[dict[str, Any], ...]:
    """Keep only recoverable, cross-chapter foreshadowing and merge repeats."""
    if isinstance(rows, Mapping) or isinstance(rows, (str, bytes)):
        return ()
    result: list[dict[str, Any]] = []
    for item in rows or ():
        if not isinstance(item, Mapping):
            continue
        row = dict(item)
        setup = str(row.get("setup", "")).strip()
        payoff = str(row.get("expected_payoff", row.get("payoff", ""))).strip()
        if not setup or not payoff:
            continue
        combined = setup + " " + payoff
        if _ORDINARY_FORESHADOW.search(combined) and not any(marker in combined for marker in _LONG_TERM_MARKERS):
            continue
        if (_ORDINARY_FORESHADOW.search(setup) and
                not any(marker in setup for marker in _LONG_TERM_MARKERS)):
            # A generic payoff often contains the word "冲突" even when the
            # setup is only clothing, food, or another scene detail.
            continue
        normalized = re.sub(r"[\s，。！？、；：:,.!?\-—_]+", "", payoff).lower()
        duplicate = False
        for existing in result:
            old = re.sub(r"[\s，。！？、；：:,.!?\-—_]+", "", str(existing.get("expected_payoff", ""))).lower()
            if normalized and old and (normalized == old or SequenceMatcher(None, normalized, old).ratio() >= 0.84):
                duplicate = True
                old_priority = {"high": 3, "medium": 2, "low": 1}.get(str(existing.get("priority", "medium")), 2)
                new_priority = {"high": 3, "medium": 2, "low": 1}.get(str(row.get("priority", "medium")), 2)
                if new_priority > old_priority:
                    result[result.index(existing)] = row
                break
        if not duplicate:
            result.append(row)
        if len(result) >= 12:
            break
    return tuple(result)


_STATE_RULE_MARKERS = re.compile(
    r"(主角|人物|他表现|她表现|愤怒|无助|耐心|成长|情绪|心理|心里|感到|决定|选择|行动|对话|说服|担心|害怕|投入|保护)"
)
_STABLE_RULE_MARKERS = re.compile(
    r"(必须|只能|不得|不能|条件|代价|机制|规则|制度|法律|契约|药物|换身|控制|证据链|时间线|身份|权限|资源|组织|继承|触发|限制|记忆|知情|认主|世界)"
)


def _classify_world_rules(raw_rules: Any, proposed_rules: Any = ()) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Separate stable world constraints from character behavior or ideas."""
    accepted: list[str] = []
    proposed: list[str] = []
    raw_values = [raw_rules] if isinstance(raw_rules, str) else raw_rules if isinstance(raw_rules, (list, tuple)) else ()
    proposed_values = [proposed_rules] if isinstance(proposed_rules, str) else proposed_rules if isinstance(proposed_rules, (list, tuple)) else ()
    for value in proposed_values:
        value = str(value).strip()
        if value and not any(SequenceMatcher(None, value, old).ratio() >= 0.88 for old in proposed):
            proposed.append(value)
    for value in raw_values:
        value = str(value)
        value = value.strip()
        if not value:
            continue
        is_state = bool(_STATE_RULE_MARKERS.search(value))
        is_stable = bool(_STABLE_RULE_MARKERS.search(value))
        # A rule that starts from a character's behavior is never promoted to
        # a global constraint, even when it contains words such as "必须" or
        # "不能". Those belong to character_growth or a pending proposal.
        character_lead = bool(re.match(r"^(主角|人物|他|她|某人)", value))
        target = proposed if (is_state and (character_lead or not is_stable)) else accepted
        if target is accepted:
            if not any(SequenceMatcher(None, value, old).ratio() >= 0.88 for old in accepted):
                accepted.append(value)
        elif not any(SequenceMatcher(None, value, old).ratio() >= 0.88 for old in proposed):
            proposed.append(value)
    return tuple(accepted), tuple(proposed)


def normalize_claim_kind(kind: str, value: Any, known_entity_ids: set[str]) -> str:
    """Keep relation edges strict while accepting narrative state claims.

    A ledger ``relation`` is an edge whose value must be an existing entity
    identifier.  Verifier models often use the same label for a prose state
    such as ``"提出实战测试"``.  Such a claim remains useful as a component
    update and should not make an otherwise valid chapter fail commit.
    """
    if kind != "relation":
        return kind
    return "relation" if str(value) in known_entity_ids else "component"


_ARC_KEYS = frozenset({
    "arc_state", "arc", "character_growth", "growth", "人物成长", "成长状态",
})
_ARC_FIELDS = frozenset({
    "stage", "target", "planned_deltas", "observed_deltas", "committed_deltas",
    "unresolved_tension", "growth_resolution", "actor_profile", "life_summary",
    "deltas", "changes",
})


def _is_arc_claim(key: str, value: Any, subject_kind: str) -> bool:
    """Recognize an explicit character-growth packet from Binder output.

    Growth is restricted to character component claims. A generic state value
    on a place or object must remain an ordinary component and must not create
    a character arc accidentally.
    """
    if subject_kind != "人物":
        return False
    normalized = str(key).strip().lower()
    if str(key).strip() in _ARC_KEYS or normalized in _ARC_KEYS:
        return True
    return isinstance(value, Mapping) and bool(_ARC_FIELDS.intersection(value))


def _normalize_arc_value(value: Any) -> dict[str, Any]:
    """Normalize compatible model spellings into the versioned arc packet.

    ``observed_deltas`` is the only transition that a Binder may derive from
    the chapter. ``committed_deltas`` is intentionally left empty here. The
    read-side context promotes observed deltas only after the chapter has
    passed WorldEngine and KnowledgeBase commit.
    """
    if not isinstance(value, Mapping):
        return {"observed_deltas": [str(value)]} if value not in (None, "") else {}
    result = {str(k): v for k, v in value.items()
              if str(k) in {"stage", "target", "planned_deltas", "observed_deltas",
                            "committed_deltas", "unresolved_tension", "growth_resolution",
                            "actor_profile", "life_summary"}}
    observed = result.get("observed_deltas")
    if observed in (None, (), [], ""):
        observed = value.get("deltas", value.get("changes", ()))
    if isinstance(observed, str):
        observed = [observed] if observed.strip() else []
    elif not isinstance(observed, (list, tuple)):
        observed = [observed] if observed is not None else []
    result["observed_deltas"] = list(observed)
    # Do not let a model mark a proposed change committed before the ledger
    # accepts its evidence. Existing committed history is merged by the
    # Coordinator with the new observed packet.
    result["committed_deltas"] = []
    for name in ("planned_deltas", "unresolved_tension"):
        value = result.get(name, ())
        if isinstance(value, str):
            result[name] = [value] if value.strip() else []
        elif not isinstance(value, (list, tuple)):
            result[name] = [value] if value is not None else []
        else:
            result[name] = list(value)
    return result


def _serial_assignment(payload):
    """Describe the real position in the volume without disclosing future plans."""
    route = payload.get("narrative_slice") or {}
    if route.get("mode") != "volume_rolling":
        return ""
    volume = route.get("volume_target") or {}
    chapter = payload["chapter"]
    vol = re.fullmatch(r"vol_(\d+)", str(volume.get("volume_id", "")))
    position = (f"第{int(vol[1])}卷" if vol else "") + f"第{chapter}章"
    end = volume.get("end_chapter")
    if isinstance(end, int) and chapter == end:
        scope = "本章是卷末，按本章事件完成应有的收束。是否完结只看作者本章安排。"
    elif isinstance(end, int) and chapter < end:
        scope = f"本卷计划写到第{end}章。现在是普通更新，后面还有{end-chapter}章。"
    else:
        scope = "只写作者安排给本章的事件。"
    return (f"你是长篇连载小说的职业写手。现在写{position}。{scope}"
            "章节是连载的分页。写人物连续生活中的这段经历。"
            "完成本章应发生的事即可，人物可以还在交谈、办事或犹豫，情绪可以延续到下一页。"
            "人物的成长藏在这次选择里，让读者自己看出来。\n")


def _author_start(context, route):
    """Reconcile the planned scene against the last committed action, after the target."""
    history = route.get("compressed_history") or ()
    latest = history[-1] if history else route.get("previous_outcome") or route.get("source_boundary") or {}
    anchor = {"chapter": context.chapter - 1}
    if latest.get("chapter") in (None, context.chapter - 1):
        state = latest.get("ending_state") or latest.get("terminal_state")
        if state:
            anchor["ending_state"] = state
    tail = chapter_tail(context.previous_chapter_text or "")
    if tail:
        anchor["last_excerpt"] = tail
    if len(anchor) == 1:
        return ""
    return ("\n本章实际起点（已发生，原文优先于摘要和预定场景）：" + pack(anchor)
            + "\n第一拍的trigger只写前章末尾已证实的最后动作、地点、在场者和联络状态，未知细节留空。"
            "区分叙述者亲耳听到、物件实际记录和人物自行推测的内容。"
            "卷纲、演员或灵感里的新消息、新证据只可在本章action中首次出现，写清获得经过。"
            "区分正在途中与已经抵达、打算会面与已经同场。前章未抵达时，第一拍action先写途中发生的新动作和到达过程。"
            "先据此改编与现状冲突的场景，再写后续各拍。已离场的人不能凭空当面接话，"
            "可以借新线索改用远程联络、转向其他人，确需重逢就写清新原因及抵达过程。"
            "已完成的卷纲事件改写成它带来的新后果。让各拍的目的、行动和事件登记采用调整后的场景。")


def _writing_materials(payload):
    if (payload.get("narrative_slice") or {}).get("mode") == "volume_rolling":
        style = payload.get("style_profile") or {}
        if style.get("scene"):
            data = {k:v for k,v in payload.items() if k not in ("previous_chapter_text","style_profile")}
            craft = {k:v for k,v in style.items() if k != "exemplars"}
            return (pack(data) + "\n本章语言风格 style_profile（只管写法）：" + pack(craft)
                    + "\n独立示范，示例仅看节奏、分段和话外音。不要移用人名、台词、物件和事件。\n"
                    + "\n".join(style["exemplars"]) + "\n示范结束。回到本书人物和当前事件。")
        return pack({k: v for k, v in payload.items() if k != "previous_chapter_text"})
    return pack(payload)


def _opening_instruction(payload):
    route = payload.get("narrative_slice") or {}
    if route.get("mode") != "volume_rolling":
        return ""
    text = payload.get("previous_chapter_text")
    if not text:
        return f"\n从第{payload['chapter'] - 1}章已发生的结果往下写，写出行动的新后果。"
    opening = (payload.get("plan") or {}).get("opening_action")
    return (f"\n紧接第{payload['chapter'] - 1}章。下方是已发表的最后一段原文，仅作事实依据。\n"
            + pack({"previous_chapter_text": text})
            + (f"\n作者安排的开场动作（尚未发生，第一段请把它写出来）：{opening}" if opening else "")
            + "\n从最后动作之后开始正文。第一段留在原文末尾同一地点、同一时刻，"
            "只写当时在场的人接下来实际做的事或接话。别重复原句、心理总结和比喻。"
            "章纲里的下一场戏尚未发生。若要换地点或换对话对象，先写清如何动身、抵达、遇见或取得联系，"
            "再展开交涉。原文优先于章纲。直接续写。")


class QwenProductionClient:
    """Use the existing role router while enforcing the production contracts."""

    def __init__(self, roles, *, prefix: str = "production",
                 require_collaboration: bool = False, advisory_only: bool = False,
                 project_corrections=(), author_style=None):
        self.author_style = author_style
        self.project_corrections = tuple(
            row["fact"].strip() for row in project_corrections
            if isinstance(row, Mapping) and isinstance(row.get("fact"), str)
            and row["fact"].strip())
        self.advisory_only = advisory_only
        self.roles = roles
        self.muse_seed = getattr(roles, "spec", {}).get("muse_seed")
        self.prefix = prefix
        self._counter = 0
        self.require_collaboration = bool(require_collaboration)
        # This is deliberately observable. A production run must be able to
        # prove that MuseMind and ActorMind supplied handoff material instead
        # of merely naming those roles in a prompt.
        self.role_trace: list[dict[str, str]] = []

    def _id(self, suffix: str) -> str:
        self._counter += 1
        return f"{self.prefix}.{self._counter}.{suffix}"

    def _with_corrections(self, role, prompt):
        if not self.project_corrections or role not in {"author", "muse", "actor", "writer"}:
            return prompt
        return ("本项目已核对的人物事实与创作边界（优先于冲突的摘要、旧计划和建议）：\n"
                + "\n".join(self.project_corrections)
                + "\n只约束相关人物，不要求登场或复述。人物只按自身已知信息行动。\n" + prompt)

    def _ask(self, role: str, request_id: str, prompt: str, schema, limit):
        if role == "muse" and self.muse_seed is not None:
            # The cluster response cache includes request_id, but not sampling options.
            request_id = f"muse-v1-{self.muse_seed}.{request_id}"
        prompt = self._with_corrections(role, prompt)
        try:
            result = self.roles.ask(role, request_id, prompt, schema, limit)
        except ValueError as exc:
            # Some OpenAI-compatible endpoints stop a structured response at
            # the token cap. Retry once with an explicit compact-JSON reminder.
            # This is a whole-role retry, never a partial prose continuation.
            if str(exc) != "incomplete_response" or (getattr(self, "single_pass", False) or _original_pass.get()):
                raise
            retry_id = request_id + ".retry"
            result = self.roles.ask(
                role, retry_id,
                prompt + "\nReturn complete valid JSON now. Do not explain.",
                schema, limit)
            request_id = retry_id
        self.role_trace.append({"role": role, "request_id": request_id})
        return result

    def _ask_text(self, role: str, request_id: str, prompt: str, limit: int) -> str:
        """Use a plain-text provider channel for long-form prose."""
        prompt = self._with_corrections(role, prompt)
        ask_text = getattr(self.roles, "ask_text", None)
        if not callable(ask_text):
            # Test doubles and older local adapters may only expose the
            # structured channel. Keep them compatible without changing the
            # real production route, which still uses plain text for prose.
            raw = self.roles.ask(
                role, request_id, prompt, obj(正文=dict(type="string")), limit)
            if isinstance(raw, Mapping):
                return str(raw.get("正文", raw.get("text", "")))
            raise RuntimeError("writer_text_channel_unavailable")
        result = ask_text(role, request_id, prompt, limit)
        self.role_trace.append({"role": role, "request_id": request_id})
        return str(result)

    def muse(self, context: WriterContext) -> tuple[MuseProposal, ...]:
        """Ask the explicitly routed MuseMind for alternatives.

        This call is intentionally before AuthorMind.  It is visible in the
        request trace and its output is passed to the author as proposals only.
        """
        if (context.narrative_slice or {}).get("mode") == "chapter_ideas":
            n = context.chapter
            route = context.narrative_slice
            brief = route.get("brief") or route.get("chapter_target")
            # The author provides a different causal question per chapter. Never prime
            # the model by pasting the other chapters' candidate prose into the prompt.
            focus = {
                "本卷方向":route.get("direction") or (route.get("volume_target") or {}).get("purpose"),
                "已知事实":route.get("confirmed") or (route.get("compressed_history") or [{}])[-1],
                "接续的计划结果（从其后开始）":route.get("entry"),
                "规则":context.hard_rules, "读者期待":context.audience_profile,
                "前后章节各自负责的问题":route.get("neighbours",{}),
                "本章任务":brief,
            }
            prompt = (
                f"你是MuseMind。只构思第{n}章，用两个不同的行动方案连接本章起点与后果。"
                "在不改变主线结果的前提下，至少一个方案给出有个性的互动或反差，如嘴硬、会错意、"
                "小动作暴露关心。明确成年、自愿且关系合适时可设计双关和试探，胁迫与亲属关系不作暧昧。"
                "方案一从当事人的主动选择出发，方案二让另一位相关人物带着自己的目标出手，"
                "改变实现途径和代价。人物、行动对象、阻力至少有两项不同。"
                "只构思本章任务中的具体问题，不提前解决后章问题。不要复述历史背景或上章情节。"
                "premise直接写谁做什么导致什么，novelty写独有的局势变化。不得靠临时添加能力完成任务。"
                "提议不代表已发生事实。只返回JSON。\n" + pack(focus))
            response = self._ask("muse", self._id(f"chapter-muse-{n}"), prompt, CHAPTER_MUSE_SCHEMA, 850)
            ideas = tuple(MuseProposal(route_id=f"c{n}-{i}", premise=str(item["premise"]).strip(),
                          novelty=str(item.get("novelty","")), reader_payoff=str(item.get("reader_payoff","")),
                          emotional_direction=str(item.get("emotional_direction","")))
                          for i,item in enumerate(response.get("candidates",()),1)
                          if isinstance(item,Mapping) and str(item.get("premise","")).strip())
            if len(ideas)<2:
                raise ValueError("incomplete_chapter_muse_response")
            return ideas
        scope = "muse"
        if self.muse_seed is not None:
            volume = (context.narrative_slice or {}).get("mode") == "volume_outline"
            scope = "volume-muse" if volume else "book-muse"
            prompt = route_prompt(self.muse_seed, context.chapter if volume else None)
        else:
            prompt = (
                "你是MuseMind，只提供创作候选，不写正文，不声明事实。基于当前世界状态、"
                "读者期待和长期路线提出3条彼此真正不同的全书/分卷路线。三条路线必须分别采用"
                "不同的路线轴，至少覆盖以下三种中的三种：直接反抗线、外部结盟或调查线、身份"
                "反转或资源博弈线、关系决裂或牺牲线。每条路线必须改变主角目标、主要冲突、"
                "失败代价、情绪方向和长期走向，不能只是换一种说法。每条路线至少提出一种"
                "creative_assets中的新资产，优先轮换新人物、新地点、新势力、新道具、新功法、"
                "新技能、新规则、新冲突或新伏笔。creative_assets.kind只能使用人物、地点、势力、"
                "道具、功法、技能、规则、事件、伏笔。每个资产说明name、purpose、constraints、"
                "dependencies和introduction_hint。候选只能作为提议，绝不能写入已发生事实。\n"
            )
        prompt += pack(prompt_context(context, role="muse"))
        raw = self._ask("muse", self._id(scope), prompt, MUSE_SCHEMA, 2600)
        rows = raw.get("candidates", raw.get("muse_candidates", ()))
        # DeepSeek Flash may use its own concise route vocabulary even when
        # the requested schema names the fields as ``candidates``. Preserve
        # that valid proposal packet instead of treating it as a failed call.
        if not rows:
            rows = raw.get("routes", raw.get("ideas", ()))
        normalized = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            route_id = row.get("route_id", row.get("id", row.get("name", f"candidate_{index + 1}")))
            premise = row.get("premise", row.get("label", row.get("summary", "")))
            emotion = row.get("emotional_direction", row.get("emotion_direction", row.get("ending", "")))
            novelty = row.get("novelty", row.get("innovation_point", row.get("key_turns", "")))
            risks = row.get("risks", row.get("risk", ()))
            assets = row.get("creative_assets", row.get("world_expansions",
                            row.get("new_entities", ())))
            if isinstance(assets, Mapping):
                assets = [assets]
            if not isinstance(assets, (list, tuple)):
                assets = []
            clean_assets = tuple(_normalize_asset(item) for item in assets if isinstance(item, Mapping))
            if isinstance(risks, str):
                risks = (risks,)
            if not str(premise).strip():
                continue
            normalized.append(MuseProposal(
                route_id=str(route_id), premise=str(premise),
                emotional_direction=str(emotion), novelty=str(novelty),
                risks=tuple(str(x) for x in risks),
                creative_assets=clean_assets,
                reader_payoff=str(row.get("reader_payoff", row.get("payoff", ""))),
                world_impact=str(row.get("world_impact", row.get("setting_impact", ""))))
            )
        result = tuple(normalized)
        if len(result) < 2:
            raise ValueError("muse_contract_too_few_candidates")
        # Deterministic local decoding often collapses every route to the
        # highest-probability premise. Give MuseMind one explicit divergence
        # retry before accepting the packet. Existing distinct proposals are
        # untouched, so this remains compatible with lightweight test routers.
        needs_diversity = _candidate_diversity(result) < min(2, len(result))
        needs_asset_diversity = len(result) >= 3 and _candidate_asset_diversity(result) < 2
        # Muse diversity is a planning prerequisite, not a LitMind hard gate.
        # Keep the retry active in advisory production runs as well, otherwise
        # deterministic decoding can collapse every chapter to one route.
        if (needs_diversity or needs_asset_diversity) and not (getattr(self, "single_pass", False) or _original_pass.get()):
            if self.muse_seed is not None:
                retry_prompt = prompt + (
                    "\n上一组过于相似。换掉冲突的起因和最后获益的人，使用不同类型的资产，"
                    "为每条设计不同的失败代价。不要沿用这些设想：" +
                    pack([row.premise[:80] for row in result]))
            else:
                retry_prompt = prompt + (
                    "\n上一次候选过于相似，必须重新输出至少三条差异明显的路线。"
                    "路线A只能走直接反抗，路线B只能走外部结盟或调查，路线C只能走身份反转"
                    "或资源博弈。三条路线的主角目标、失败代价、主要冲突、创意资产和章末/长期"
                    "方向都必须不同。三条路线的creative_assets至少使用两种不同kind，"
                    "不能把同一个道具复制给所有路线。不要复述上一版。")
            retry_raw = self._ask("muse", self._id(scope + "-diversity-retry"),
                                  retry_prompt, MUSE_SCHEMA, 2800)
            retry_rows = retry_raw.get("candidates", retry_raw.get("routes", retry_raw.get("ideas", ())))
            retry_normalized = []
            for index, row in enumerate(retry_rows if isinstance(retry_rows, (list, tuple)) else ()):
                if not isinstance(row, Mapping):
                    continue
                premise = str(row.get("premise", row.get("label", row.get("summary", "")))).strip()
                if not premise:
                    continue
                assets = row.get("creative_assets", row.get("world_expansions", row.get("new_entities", ())))
                if isinstance(assets, Mapping):
                    assets = [assets]
                if not isinstance(assets, (list, tuple)):
                    assets = ()
                risks = row.get("risks", row.get("risk", ()))
                if isinstance(risks, str):
                    risks = (risks,)
                retry_normalized.append(MuseProposal(
                    route_id=str(row.get("route_id", row.get("id", f"candidate_{index + 1}"))),
                    premise=premise,
                    emotional_direction=str(row.get("emotional_direction", row.get("emotion_direction", row.get("ending", "")))),
                    novelty=str(row.get("novelty", row.get("innovation_point", row.get("key_turns", "")))),
                    risks=tuple(str(x) for x in risks),
                    creative_assets=tuple(_normalize_asset(x) for x in assets if isinstance(x, Mapping)),
                    reader_payoff=str(row.get("reader_payoff", row.get("payoff", ""))),
                    world_impact=str(row.get("world_impact", row.get("setting_impact", ""))),
                ))
            retry_rows = tuple(retry_normalized)
            old_score = (_candidate_diversity(result), _candidate_asset_diversity(result))
            new_score = (_candidate_diversity(retry_rows), _candidate_asset_diversity(retry_rows))
            if len(retry_rows) >= 2 and new_score > old_score:
                result = tuple(retry_normalized)
        return result

    def read_source(self, source_text: str, *, prior: Mapping[str, Any] | None = None,
                    request_id: str | None = None) -> dict[str, Any]:
        """Read one original chapter in initialization mode.

        This is deliberately separate from ``review``. It produces an
        unverified compression packet. BinderMind and WorldEngine decide what
        can become canonical state later.
        """
        if not isinstance(source_text, str) or not source_text.strip():
            raise ValueError("source_text")
        postscript_match = re.search(r"(?m)^\s*后记\s*$", source_text)
        postscript_text = source_text[postscript_match.end():].strip() if postscript_match else ""
        # Make the boundary explicit in the model input.  The original text is
        # preserved verbatim for the KB, while this display wrapper prevents a
        # postscript after an apparent climax from being mistaken for metadata.
        reader_text = source_text
        if postscript_match:
            before = source_text[:postscript_match.start()].rstrip()
            reader_text = (
                before + "\n\n【原文后记：这是第一卷原文的一部分，必须阅读，"
                "它决定第一卷真正终点，不是注释，也不是下一卷内容】\n"
                + postscript_text + "\n【第一卷原文结束】"
            )
        prompt = (
            "你是ReaderMind的原文初始化阅读模式。按章节顺序阅读完整原文，输出压缩包，"
            "不要续写，不要把推测当事实，不要省略会影响后文的宏观事件。保留人物、"
            "关系、状态变化、因果、世界规则、时间线线索、未决伏笔和读者期待。"
            "通读到章末再概括。称谓按说话者判断，不能把叙述者和其父亲混同。"
            "优先检查身世、亲属、组织创立者、股权和权力归属，出场短的身份揭示也要写入。"
            "区分本人、转述和梦境，不确定的身份不推断。不要让食物、气味等道具挤掉长期关系。"
            "遇到性剥削、性暴力、胁迫、控制或其他敏感内容时，只做非露骨的事实摘要，"
            "但必须保留实施者、受影响人物、强制关系、心理与现实后果、证据线索和未决冲突，"
            "不能因为避免露骨描写而删除核心事件或把它改写成普通互动。"
            "这份输出只是未验证观察，不能直接写入世界账本。\n"
            "请严格做宏观压缩，不要复述原文。summary控制在350字以内，characters最多8项，"
            "events、state_changes、causal_links各最多8项，rules、open_threads、reader_demands"
            "各最多5项，每项只写一句关键事实。优先保留会影响后续剧情的身份、关系、伤势、"
            "目标、线索、规则和未决冲突。\n"
            "如果原文出现‘后记’、‘尾声’、‘终章后记’或类似标题，必须把它视为原文"
            "的一部分。postscript_present必须为true，postscript_summary必须概括其中的"
            "终局状态，terminal_state必须写明后记结束时人物、地点、伤势、关系和第一卷"
            "是否完结。续写起点必须位于后记之后，不能从后记前的车祸、战斗或昏迷处重新开始。\n"
            "上一章压缩观察：\n" + pack(prior or {}) +
            "\n本章原文：\n" + reader_text
        )
        # Source reading is a macro-state handoff.  Keep the response compact
        # while leaving enough room for long chapters with several event and
        # thread fields.  This avoids a truncated JSON response and its costly
        # retry cycle.
        raw = self._ask("reader", request_id or self._id("source-read"),
                        prompt, SOURCE_READING_SCHEMA, 3000)
        result = {}
        for key in ("characters", "events", "state_changes", "causal_links",
                    "rules", "open_threads", "reader_demands"):
            value = raw.get(key, ())
            if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
                raise TypeError("source_reader_" + key)
            result[key] = [str(item) for item in value if str(item).strip()]
        result["summary"] = str(raw.get("summary", "")).strip()
        for identity in source_identities(source_text):
            if identity not in result["summary"]:
                result["summary"] = result["summary"].rstrip("。") + "。" + identity + "。"
            if identity not in result["state_changes"]:
                result["state_changes"].append(identity)
        # These fields are both model-facing and deterministic.  The exact
        # excerpt is retained so a later source-boundary builder can recover
        # the terminal section even if a model omits it from its summary.
        result["postscript_present"] = bool(postscript_match)
        result["postscript_summary"] = str(raw.get("postscript_summary", "")).strip() if postscript_match else ""
        result["terminal_state"] = str(raw.get("terminal_state", "")).strip()
        result["postscript_excerpt"] = postscript_text
        if postscript_text and not result["postscript_summary"]:
            result["postscript_summary"] = "原文包含后记，后记末尾状态见postscript_excerpt，续写必须从后记之后开始。"
        if postscript_text and not result["terminal_state"]:
            result["terminal_state"] = "第一卷终局以后记末尾为准，不得回到后记前的车祸或昏迷状态。"
        return result

    def compress_chapter(self, draft: str, context: WriterContext | None = None,
                         plan: ChapterPlan | None = None,
                         reader_review: ReaderReview | None = None) -> dict[str, Any]:
        """Create the durable macro-memory packet after a chapter commit.

        This is intentionally a separate ReaderMind call from the literary
        review.  Review scores answer whether a chapter is enjoyable.  This
        packet answers what happened and what must remain available to the
        next AuthorMind pass.  It is advisory memory, so it never writes the
        KnowledgeBase or turns a hypothesis into a fact.
        """
        if not isinstance(draft, str) or not draft.strip():
            raise ValueError("compression_draft")
        # Compression is an evidence pass over the completed prose.  Keep the
        # legacy arguments in the public signature for callers and adapters,
        # but never expose AuthorMind's plan or ReaderMind's expectations here.
        # Feeding either packet to the compressor lets it restate intended
        # beats as if they were events that actually appeared in the draft.
        prompt = (
            "你是ReaderMind的章节压缩器。先确认终点，再通读全章，按场景先后梳理。"
            "【结尾定位，后文会在原位置出现一次】" + closing_observation(draft) + "\n"

            "ending_quote逐字复制结尾定位中的短句，只供核验。ending_state用第三人称概括最后的实际动作和直接结果，"
            "不摘抄段落、对白、宣言或比喻。events按发生顺序排列，最后一项写到最后的实际动作。"
            "不要罗列人物、地点或疑问。注意方向词，进入某处深处与离开该处相反。"
            "人物已离场则不能仍在场，传话人和被提及者要分清。切换场景后不得沿用前一地点，"
            "无法确认的地点留空。末尾新发生的动作及结果须同时进入macro_summary。"
            "各列表只保留最重要的1至4项，避免重复和罗列。只记录正文确实发生的事件、"
            "状态变化、因果后果、已解决和未解决线索、章末状态以及新实体。不要续写，"
            "不要把章纲计划、读者愿望、人物猜测或未来可能性写成已经发生的事实。"
            "性剥削、胁迫、控制等敏感内容只做非露骨的事实摘要，但保留实施者、受影响人物、"
            "强制关系、现实后果和未决冲突。macro_summary必须是一段能接入长篇时间线的完整摘要。"
            "逐件核对谁做了什么、作用于谁、谁在调查或阻止。换行动人时重写姓名，"
            "不要让前一句的主语接管另一人的行为。持有样本、调查手段或寻找解救办法，"
            "都不能单独证明该人物实施了伤害。实施者不明时只写已知处境。"
            "macro_summary与events中的行动人和受影响者须逐项对应，均以正文为准。"
            "repetition_keys用于登记本章已经使用过的关键事件、场景功能和动作模式，供后续去重。"
            "不要参考章纲、人物计划、读者期待或任何外部摘要。输出严格JSON。"
            "如果正文没有写到某件事，就不要在摘要中补写它。无直接证据的推断放进open_threads。\n完整正文：\n" + draft

        )
        raw = self._ask("reader", self._id("compress"), prompt, COMPRESSION_SCHEMA, 3000)
        def strings(*names):
            for name in names:
                value = raw.get(name)
                if isinstance(value, str):
                    return [value] if value.strip() else []
                if isinstance(value, (list, tuple)):
                    return [str(x).strip() for x in value if str(x).strip()]
            return []
        anchor = locate(draft, {"quote": raw.get("ending_quote")})
        # The quote is evidence for this pass only. Do not feed a copy of the
        # prose into the next chapter when the quote cannot be verified.
        anchored = bool(anchor and len(anchor.quote) >= 4 and
                        anchor.end >= len(draft.rstrip()) - min(450, len(draft) // 4))
        ending = handoff_state(dict(raw, ending_anchor_verified=anchored), draft)
        summary = str(raw.get("macro_summary", raw.get("summary", "")) or "").strip()
        if not summary or re.fullmatch(r"[0-9TZ:+. -]+", summary):
            summary = "；".join(strings("events", "key_events")[:6])
        return {
            "ending_anchor_verified": anchored,
            "macro_summary": summary,
            "events": strings("events", "key_events"),
            "state_changes": strings("state_changes", "new_state_changes"),
            "causal_consequences": strings("causal_consequences", "consequences"),
            "open_threads": strings("open_threads", "unresolved_threads"),
            "ending_state": ending,
            "new_entities": strings("new_entities", "entities"),
            "resolved_threads": strings("resolved_threads", "closed_threads"),
            "repetition_keys": strings("repetition_keys", "used_events"),
        }

    def plan(self, context: WriterContext) -> ChapterPlan:
        volume_rolling = (
            isinstance(context.narrative_slice, Mapping)
            and context.narrative_slice.get("mode") == "volume_rolling"
        )
        route_instruction = (
            "把chapter_target当作尚未落实的路线。以卷目标为方向，允许改动时间、场景、人物出入和本章任务。"
            "如与实际前章冲突，以已提交事实为准，承接前章最后状态产生新后果，避免复演已完成事件。"
            if volume_rolling else
            "narrative_slice.chapter_target是总作者已经为本章预留的路线，必须优先执行其中的"
            "objective、required_events、route_constraints和ending_question。它是本章目标，不是上一章摘要。"
            "先检查completed_chapters和compressed_history，确认上一章已经完成的事件，再把chapter_target"
            "推进到下一步，承接上一章末尾，若预设路线与正文冲突，按实际结局调整。"
        )
        event_field = "planned_events" if volume_rolling else "used_events"
        world = prompt_context(context, role="author")
        target = {}
        raw_slice = context.narrative_slice if isinstance(context.narrative_slice, Mapping) else {}
        enable_world_requests = bool(
            getattr(self, "original_world_requests", False)
            or raw_slice.get("allow_world_requests")
        )
        relevant_triggers = ()
        if isinstance(world.get("narrative_slice"), Mapping):
            ns_copy = dict(world["narrative_slice"])
            ns_copy.pop("allow_world_requests", None)
            relevant_triggers = tuple(ns_copy.pop("relevant_triggers", ()) or ())
            if isinstance(ns_copy.get("book_foundation"), Mapping):
                bf_copy = dict(ns_copy["book_foundation"])
                bf_copy.pop("undisclosed_rules", None)
                bf_copy.pop("writer_world_overview", None)
                ns_copy["book_foundation"] = bf_copy
            world["narrative_slice"] = ns_copy
        dynamic = volume_rolling and "outline_cursor" in world["narrative_slice"]
        if volume_rolling:
            # Put the live assignment after the evidence, exactly once. Previously
            # the old prose and repeated advice followed and obscured the task.
            route = world["narrative_slice"]
            target = route.pop("chapter_target", {}) or {}
            prior = route.pop("previous_intent", {})
            route.pop("last_outline_decision", None)
            route.pop("audience_profile", None)
            for key in ("muse_candidates","actor_advice","audience_profile"):
                world.pop(key, None)
        prompt = (
            "你是长篇网络小说的作者和章节规划者。只规划本章，不写正文。"
            "建立一条完整的因果链，让剧情推进、人物选择和冲突后果成立。"
            "这些是创作目标，不是逐场景填表。普通细节保留给主笔自由发挥。\n"
            "MuseMind候选只是创意提议，请选择或改造其中一条，不得把候选直接当成已发生事实。\n"
            "必须明确本章实际登场人物，并为发生人物变化的人物填写character_growth。"
            "character_growth只写本章计划推动的成长，relationship_changes只写本章计划推动的关系变化。"
            "这些字段都是待正文验证的执行计划，不能写成已经发生的事实。\n"
            "必须填写volume_progress和book_progress，分别说明本章如何推进当前卷目标与全书完结目标。"
            f"必须填写new_state_changes和{event_field}，每项都要是本章将产生的新的宏观状态变化或事件，"
            "不能把上一章已经完成的事件换一种说法重复。resolved_threads和advanced_threads要引用本章"
            "实际处理的旧线索。repetition_risk要指出本章最容易复写的场景、动作或对话模式。"
            "如果narrative_slice包含source_boundary，它是原文卷末的时间锚点。必须从该终态之后规划，"
            "不得把source_boundary中的已完成事件列为本章新事件。"
            + route_instruction
            + "若没有新的宏观状态变化，必须重新规划，不能用训练、闲聊或同一冲突的再次表演冒充推进。\n"
            "如果narrative_slice.is_volume_start为true，本章还必须说明本卷目标如何服务于book_ending，"
            "不能把新卷写成与全书终局无关的独立故事。\n"
            + "MuseMind候选（仅供选择，不是事实）：\n"
            + pack([x.to_dict() for x in context.muse_candidates])
            + "\nReaderMind当前读者期待（软约束，不是事实）：\n"
            + pack({k:v for k,v in (context.audience_profile or {}).items() if not k.startswith("_")})
            + "\nActorMind人物建议（仅供参考，不是事实）：\n"
            + pack([x.to_dict() for x in context.actor_advice])
            + "\n当前世界上下文：\n" + pack(world)
        )
        if volume_rolling:
            prompt += (
                "\nalready_happened是历史。planned_events只列本章首次引发的事件。"
                "已有关系与情绪可以延续，无需再次转变。"
                "本章必须返回5至8个按时间和因果顺序排列的情节点，不能只返回两个大段。"
                "五个节点足以完成任务时就结束列表。每个节点都从上一步已改变的条件出发，"
                "同一行动和同一结果只安排一次，不能换个编号或动机再演一遍。"
                "每个情节点必须同时填写purpose、trigger、action、obstacle、constraint、consequence。"
                "purpose说明人物此刻要达成什么，trigger说明为什么进入该节点，action是具体行动，"
                "obstacle是现场阻力，constraint说明人物不能越过的权限、知识、代价或关系边界，"
                "consequence必须改变下一节点的条件。至少形成三次‘行动—阻力—后果’递进，"
                "最后一个节点与前面一样，purpose只写人物此刻自己的打算，consequence只写行动造成的实际变化。"
                "本章的事情可以就此办完。若还有困难，保留真实处境即可。不要为收尾另加一个节点。"
                "所有字段只描述故事内的事，勿写创作意图、读者反应、主题、预告或收笔方式。"
                "普通对话和心理描写留给WriterMind，"
                "章纲不要写成散文，也不要把多个情节点合并成一句抽象总结。"
            )
            if target:
                prompt += (
                    f"\n本次只规划正文第{context.chapter}章。以下是待处理的原卷纲条目 chapter_target：\n"
                    + pack(target)
                    + "\n前章正文和历史登记均已发生。前章留下的局面只作起点，必要时用第一个行动完成转场。"
                    "人物建议和读者期待若复述了旧事或违背route_constraints，明确舍弃冲突部分。"
                    "objective写本次实际任务。仅将本次决定执行的事件具体化为人物行为、阻力和可观察后果，"
                    "分别用planned_events登记与beats相同的主体和关键动作。"
                    "区分人物的真实目的、让别人相信的假象和最终发生的事实，三者在各字段中要能相互解释。"
                    "在beats中交代人物进出场、物件去向和知情依据。成长、全书及分卷进度只供内部追踪。"
                    "收在最后一次行动的直接结果上。"
                )
            if dynamic:
                if prior:
                    prompt += ("\n前章原定意图（仅供对照，未必发生）：\n" + pack(prior))
                prompt += (
                    "\n你可以临场改纲。outline_cursor是原纲条目号，与正文章号独立。outline_preview仅供预览后续三条，"
                    "演员和灵感建议都不能证明人物已经到场。请先填写outline_decision。"
                    "last_action_quote从last_excerpt逐字摘录最近的可观察动作，取不含引号的连续8至20字。"
                    "knowledge_gap只据前章正文写明末场谁亲历、其他角色各自还不知道什么，哪些结果连读者也无法确认。"
                    "先对照前章实际正文与前章原定意图。missed_actions只列前章proposed_actions中实际未发生的行动，没有就留空。"
                    "new_development写成稿新增的转折会怎样影响接下来的故事。"
                    "revision说明如何处理missed_actions，哪些仍值得保留、延后、改写或放弃，本章如何接住新转折。"
                    "carry_forward只写本章结束后预计仍值得保留的待办和重提条件，合并旧待办；没有就填空字符串。"
                    "这些均属作者笔记。没有偏移就正常推进，不为改纲制造新矛盾。"
                    "允许主笔选择叙事视角。视角改变不等于其他人已经知道新情况，安排他们发现线索的过程。"
                    "当意外发展改变了后续条件，优先让它在本章行动和后果中生效，不为补齐旧计划重演或倒叙补写。"
                    "opening_action写紧跟前章的第一件新事，可从现场的变化或另一处人物能感知的异常写起。"
                    "约定、预计和意向仍未落实，先写两人如何兑现或变卦。reason简述实际处境与预定任务之间还差哪一步，再选action。"
                    "follow 顺着当前条目推进一条。adapt 改编当前条目的地点、手段或参与者，达成目的后推进一条。"
                    "insert 当前条目的前提尚未成立，先围绕缺失条件写有实质后果的过渡章，保留原条目待下次处理。"
                    "上一次插章的结果已经成立就继续向前，不能重复铺垫。"
                    "merge 当前和下一条紧密相连，同章落实两条。skip 前文确已完成当前条，说明已完成的事实，本章直接写下一条。"
                    "没有下一条时只选follow、adapt或insert。正文计划只列本次真正要写的事。"
                    "已离场、未抵达或缺少联络时，优先考虑insert。不得为了追赶预定场面把未发生的事塞进trigger。"
                )
            preference = author_scene_style(self.author_style, target)
            if preference:
                prompt += ("\n作者创作偏好（按需取舍，前章事实优先，不进入世界状态）："
                           + pack(preference)
                           + "\n把选用的写法落实在人物行动和后果里。成稿已改变局面时，优先承接成稿。")
            prompt += _author_start(context, route)
            if dynamic:
                prompt += ("\n前章的叙述视角只决定读者知道什么。末场未出现的人物即使就在附近，也不能默认目击、听见或理解了现场。"
                           "通告、判断和角色猜测只证明有人这样说过，未描写的实际结果保持未知。"
                           "第一拍action从opening_action开始，trigger只能使用摘录能证实的处境。"
                           "换视角后，先写新人物从哪里得到什么有限信息，再让他据此行动。"
                           "若原纲前提还差多个步骤，选insert，允许本章完全不写原定冲突。"
                           "本章只需推进一个实质变化。人物需通过具体行动获得线索，不要把上章随身物品当成遗留证据。")
        base_plan_schema = DYNAMIC_CHAPTER_SCHEMA if dynamic else (VOLUME_CHAPTER_SCHEMA if volume_rolling else PLAN_SCHEMA)
        if enable_world_requests:
            preview_window = list((world.get("narrative_slice") or {}).get("outline_preview", ()))[:3]
            prompt += (
                "\n【原创按需扩世请求（world_requests）】仅当当前章或后续三条预留章纲确需尚未定义的世界机制、"
                "跨章地方制度或关键设定缺口时，才在world_requests中发起创世扩世申请。"
                "普通微小配角、路人、日常物件和单场细节留给主笔与正文Binder，不得为此申请开会；"
                "无需扩世时world_requests必须返回空数组[]。"
                "\n相关扩展触发项与当前加后三条章纲窗口：\n"
                + pack({
                    "relevant_triggers": list(relevant_triggers),
                    "current_outline": target,
                    "next_three_outlines": preview_window,
                })
            )
            plan_schema = {
                **base_plan_schema,
                "properties": {
                    **base_plan_schema["properties"],
                    "world_requests": dict(
                        type="array",
                        minItems=0,
                        maxItems=4,
                        items=_WORLD_REQUEST_SCHEMA_ITEM,
                    ),
                },
                "required": [*base_plan_schema["required"], "world_requests"],
            }
        else:
            plan_schema = base_plan_schema
        raw = self._ask("author", self._id("plan"), prompt, plan_schema,
                        VOLUME_PLAN_TOKENS if volume_rolling else 2600)
        if volume_rolling and "planned_events" in raw:
            raw = dict(raw, used_events=raw["planned_events"])
        # Some compatible Qwen endpoints honor the semantic schema while
        # choosing a nested ``chapter_plan`` shape. Normalize that response
        # into the canonical ChapterPlan contract before any world check.
        if "objective" not in raw or "beats" not in raw:
            nested = raw.get("chapter_plan", raw)
            chain = nested.get("causal_chain", ()) if isinstance(nested, dict) else ()
            beats = []
            for index, item in enumerate(chain):
                if not isinstance(item, dict):
                    continue
                beats.append({
                    "id": str(item.get("id", f"beat_{index + 1}")),
                    "purpose": str(item.get("purpose", item.get("goal", item.get("目的", "推动本节点")))),
                    "trigger": str(item.get("trigger", item.get("event", "开始"))),
                    "action": str(item.get("action", item.get("description", "推进"))),
                    "obstacle": str(item.get("obstacle", "未知阻力")),
                    "constraint": str(item.get("constraint", item.get("boundary", "保持既有边界"))),
                    "consequence": str(item.get("consequence", item.get("character_state", "状态变化"))),
                })
            if not beats:
                beats = [{"id": "beat_1", "purpose": "推进主线", "trigger": "开始",
                          "action": str(nested.get("core_conflict", "推进")),
                          "obstacle": "未知阻力", "constraint": "保持既有边界",
                          "consequence": "产生新的状态变化"}]
            arcs = nested.get("character_arcs", {})
            goals = nested.get("character_goals", ())
            if isinstance(arcs, dict) and not goals:
                goals = [{"character_id": str(k), "goal": str(v)} for k, v in arcs.items()]
            decisions = nested.get("actor_decisions", ())
            if not decisions and context.actor_advice:
                decisions = tuple({
                    "character_id": str(item.character_id),
                    "decision": "adapt",
                    "reason": "兼容端点未返回单独决定，保留ActorMind建议并交由主笔调整",
                } for item in context.actor_advice)
            raw = {
                "outline_decision": nested.get("outline_decision", raw.get("outline_decision")),
                "objective": str(nested.get("objective", nested.get("core_conflict", nested.get("title", "推进剧情")))),
                "beats": beats,
                "character_goals": tuple(goals) if isinstance(goals, (list, tuple)) else (),
                "ending_question": str(nested.get("ending_question", nested.get("cliffhanger", ""))),
                "hard_constraints": tuple(nested.get("hard_constraints", ())),
                "inspiration_notes": tuple(nested.get("inspiration_notes", nested.get("world_state_changes", ()))),
                "character_growth": tuple(nested.get("character_growth", nested.get("growth_plan", ()))),
                "relationship_changes": tuple(nested.get("relationship_changes", nested.get("relationship_plan", ()))),
                "selected_route_id": str(nested.get(
                    "selected_route_id",
                    nested.get("selected_route",
                              nested.get("selected_muse_route", "")))),
                "selected_cast": tuple(nested.get("selected_cast",
                                                   nested.get("cast", ()))),
                "actor_decisions": tuple(decisions),
                "volume_progress": str(nested.get("volume_progress", nested.get("volume_goal_progress", ""))),
                "book_progress": str(nested.get("book_progress", nested.get("book_goal_progress", ""))),
                "resolved_threads": tuple(nested.get("resolved_threads", ())),
                "advanced_threads": tuple(nested.get("advanced_threads", nested.get("advanced_plot_threads", ()))),
                "new_state_changes": tuple(nested.get("new_state_changes", nested.get("state_changes", ()))),
                "used_events": tuple(nested.get("planned_events", nested.get("used_events", nested.get("events", ())))),
                "repetition_risk": str(nested.get("repetition_risk", "")),
                "world_requests": tuple(nested.get("world_requests", raw.get("world_requests", ()))),
            }
        # Normalize both the canonical and compatible nested forms into the
        # richer causal-beat contract. Legacy non-volume callers may omit the
        # two additional fields, so they receive harmless defaults.
        normalized_beats = []
        for index, item in enumerate(raw.get("beats", ())):
            if not isinstance(item, Mapping):
                continue
            normalized_beats.append({
                "id": str(item.get("id", f"beat_{index + 1}")),
                "purpose": str(item.get("purpose", item.get("goal", item.get("目的", "推动本节点")))),
                "trigger": str(item.get("trigger", item.get("event", "开始"))),
                "action": str(item.get("action", item.get("description", "推进"))),
                "obstacle": str(item.get("obstacle", "未知阻力")),
                "constraint": str(item.get("constraint", item.get("boundary", "保持既有边界"))),
                "consequence": str(item.get("consequence", item.get("character_state", "状态变化"))),
            })
        if volume_rolling and len(normalized_beats) < 5:
            retry_raw = self._ask(
                "author", self._id("plan-causal-retry"),
                prompt + "\n上一版章纲只有" + str(len(normalized_beats)) +
                "个情节点，不能作为可写章纲。请重新返回5至8个有顺序的情节点，"
                "每个都完整填写purpose、trigger、action、obstacle、constraint、consequence。",
                plan_schema, VOLUME_PLAN_TOKENS)
            if "planned_events" in retry_raw:
                retry_raw = dict(retry_raw, used_events=retry_raw["planned_events"])
            raw = dict(raw, **retry_raw)
            normalized_beats = []
            for index, item in enumerate(raw.get("beats", ())):
                if not isinstance(item, Mapping):
                    continue
                normalized_beats.append({
                    "id": str(item.get("id", f"beat_{index + 1}")),
                    "purpose": str(item.get("purpose", item.get("goal", "推动本节点"))),
                    "trigger": str(item.get("trigger", item.get("event", "开始"))),
                    "action": str(item.get("action", item.get("description", "推进"))),
                    "obstacle": str(item.get("obstacle", "未知阻力")),
                    "constraint": str(item.get("constraint", item.get("boundary", "保持既有边界"))),
                    "consequence": str(item.get("consequence", item.get("character_state", "状态变化"))),
                })
            if len(normalized_beats) < 5:
                raise ValueError("incomplete_volume_chapter_plan")
        raw["beats"] = normalized_beats
        # A small Author model may omit one of the bounded Actor handoffs or
        # return a malformed decision for a minor character. Preserve the
        # proposal while making the handoff contract explicit. Missing rows
        # default to ``adapt`` and remain visible in the audit trace.
        decisions = []
        seen_decisions = set()
        for item in raw.get("actor_decisions", ()):
            if not isinstance(item, dict):
                continue
            character_id = str(item.get("character_id", ""))
            if not character_id or character_id in seen_decisions:
                continue
            decision = str(item.get("decision", "adapt"))
            if decision not in {"adopt", "adapt", "decline"}:
                decision = "adapt"
            decisions.append({
                "character_id": character_id, "decision": decision,
                "reason": str(item.get("reason", "由主笔结合章纲调整")) or "由主笔结合章纲调整",
            })
            seen_decisions.add(character_id)
        for item in context.actor_advice:
            character_id = str(item.character_id)
            if character_id not in seen_decisions:
                decisions.append({
                    "character_id": character_id, "decision": "adapt",
                    "reason": "保留演员建议，由主笔结合章纲调整",
                })
                seen_decisions.add(character_id)
        def _string_tuple(value):
            if isinstance(value, (str, bytes)):
                text = str(value).strip()
                return (text,) if text else ()
            if not isinstance(value, (list, tuple)):
                text = str(value).strip() if value is not None else ""
                return (text,) if text else ()
            result = []
            for item in value:
                if isinstance(item, dict):
                    item = item.get("text", item.get("note", item.get("description", item)))
                text = str(item).strip()
                if text:
                    result.append(text)
            return tuple(result)

        # Remote AuthorMind may wrap notes as objects. Normalize them before
        # constructing the strict ChapterPlan contract.
        raw["hard_constraints"] = _string_tuple(raw.get("hard_constraints", ()))
        raw["inspiration_notes"] = _string_tuple(raw.get("inspiration_notes", ()))
        growth = raw.get("character_growth", ())
        if isinstance(growth, Mapping):
            growth = tuple({"character_id": str(k), "planned_growth": v}
                           for k, v in growth.items())
        elif isinstance(growth, (str, bytes)) or not isinstance(growth, (list, tuple)):
            growth = (growth,) if growth else ()
        raw["character_growth"] = tuple(x for x in growth if isinstance(x, Mapping))
        raw["relationship_changes"] = _string_tuple(raw.get("relationship_changes", ()))
        raw["resolved_threads"] = _string_tuple(raw.get("resolved_threads", ()))
        raw["advanced_threads"] = _string_tuple(raw.get("advanced_threads", ()))
        raw["new_state_changes"] = _string_tuple(raw.get("new_state_changes", ()))
        raw["used_events"] = _string_tuple(raw.get("used_events", ()))
        raw["volume_progress"] = str(raw.get("volume_progress", "")).strip()
        raw["book_progress"] = str(raw.get("book_progress", "")).strip()
        raw["repetition_risk"] = str(raw.get("repetition_risk", "")).strip()
        selected_route_id = str(raw.get("selected_route_id", "")).strip()
        available_routes = tuple(str(x.route_id) for x in context.muse_candidates)
        if not selected_route_id and available_routes:
            # Compatible Author endpoints occasionally omit the route field
            # even though MuseMind candidates were supplied. Bind the plan to
            # the first explicit proposal so the contract remains auditable.
            selected_route_id = available_routes[0]
        if selected_route_id not in available_routes and available_routes:
            # Accept labels such as "candidate 1" while preserving the stable
            # canonical route ID in the handoff.
            digits = "".join(ch for ch in selected_route_id if ch.isdigit())
            if digits and 1 <= int(digits) <= len(available_routes):
                selected_route_id = available_routes[int(digits) - 1]
            else:
                selected_route_id = available_routes[0]
        decision = {}
        if dynamic:
            decision = outline_step(raw.get("outline_decision"), route["outline_cursor"],
                                    route["outline_cursor"] + len(route.get("outline_preview", ())))
            if decision.get("last_action_quote","") not in chapter_tail(context.previous_chapter_text or ""):
                decision["last_action_quote"] = ""
        parsed_world_requests = ()
        if enable_world_requests:
            raw_reqs = raw.get("world_requests", ())
            if isinstance(raw_reqs, (list, tuple)):
                vol_id = str(((raw_slice.get("volume_target") or {}).get("volume_id")) or "")
                outline_window = [target, *list((world.get("narrative_slice") or {}).get("outline_preview", ()))]
                by_num = {
                    int(item["number"]): str(item.get("outline_id", ""))
                    for item in outline_window
                    if isinstance(item, Mapping) and str(item.get("number", "")).isdigit()
                }
                by_oid = {
                    str(item["outline_id"]): int(item["number"])
                    for item in outline_window
                    if isinstance(item, Mapping) and item.get("outline_id") and str(item.get("number", "")).isdigit()
                }
                norm_reqs = []
                for req in raw_reqs[:4]:
                    if not isinstance(req, Mapping):
                        continue
                    q_text = str(req.get("question", "")).strip()
                    if not q_text:
                        continue
                    raw_oid = str(req.get("target_outline_id", "")).strip()
                    t_chap = int(req["target_chapter"]) if str(req.get("target_chapter", "")).isdigit() else context.chapter
                    if raw_oid in by_oid:
                        t_chap = by_oid[raw_oid]
                    elif t_chap in by_num and by_num[t_chap]:
                        raw_oid = by_num[t_chap]
                    refs = req.get("references", ())
                    clean_refs = [str(r).strip() for r in (refs if isinstance(refs, (list, tuple)) else ()) if str(r).strip()]
                    norm_reqs.append({
                        "trigger_id": str(req.get("trigger_id", "")).strip() or "ad_hoc_trigger",
                        "source_chapter": context.chapter,
                        "target_chapter": t_chap,
                        "volume_id": vol_id,
                        "target_outline_id": raw_oid or (f"{vol_id}.ch.{t_chap:03d}" if vol_id else f"ch.{t_chap:03d}"),
                        "question": q_text,
                        "required_for": str(req.get("required_for", "")).strip() or f"第{t_chap}章",
                        "references": clean_refs,
                        "fallback": str(req.get("fallback", "")).strip() or "按已知边界保守处理",
                    })
                parsed_world_requests = tuple(norm_reqs)
        return ChapterPlan(
            raw["objective"], tuple(PlanBeat(**beat) for beat in raw["beats"]),
            tuple(raw.get("character_goals", ())), "" if volume_rolling else raw.get("ending_question", ""),
            tuple(raw.get("hard_constraints", ())),
            tuple(raw.get("inspiration_notes", ())),
            muse_options=tuple(x.to_dict() for x in context.muse_candidates),
            actor_advice=tuple(x.to_dict() for x in context.actor_advice),
            selected_route_id=selected_route_id,
            actor_decisions=tuple(decisions),
            character_growth=tuple(raw.get("character_growth", ())),
            relationship_changes=tuple(raw.get("relationship_changes", ())),
            selected_cast=tuple(context.selected_cast),
            volume_progress=raw.get("volume_progress", ""),
            book_progress=raw.get("book_progress", ""),
            resolved_threads=tuple(raw.get("resolved_threads", ())),
            advanced_threads=tuple(raw.get("advanced_threads", ())),
            new_state_changes=tuple(raw.get("new_state_changes", ())),
            used_events=tuple(raw.get("used_events", ())),
            repetition_risk=raw.get("repetition_risk", ""),
            outline_decision=decision,
            world_requests=parsed_world_requests,
        )

    def select_cast(self, context: WriterContext, *, limit: int = 6) -> tuple[dict[str, str], ...]:
        """Let AuthorMind choose the chapter cast before ActorMind runs.

        Historical cards are available for reference, but only selected
        characters receive actor calls. The result is a proposal packet and
        cannot mutate the world ledger.
        """
        prompt = (
            "你是AuthorMind的选角阶段。只选择本章真正需要出场或直接影响事件的人物。"
            "已经谢幕、仅在远期记忆中出现、与本章无关的人物不要选择。最多选择"
            f"{limit}人。只输出JSON，不写章纲和正文。\n" +
            pack(prompt_context(context, role="author")))
        raw = self._ask("author", self._id("cast"), prompt, CAST_SCHEMA, 1400)
        rows = raw.get("selected_characters", ())
        if isinstance(rows, (str, bytes)) or not isinstance(rows, (list, tuple)):
            raise TypeError("cast_selection")
        known = {str(x.get("id")): x for x in context.active_characters
                 if isinstance(x, Mapping)}
        result = []
        for row in rows[:limit]:
            if not isinstance(row, Mapping):
                continue
            ident = str(row.get("character_id", row.get("id", ""))).strip()
            if ident not in known or any(x["character_id"] == ident for x in result):
                continue
            result.append({"character_id": ident,
                           "label": str(known[ident].get("label", ident)),
                           "reason": str(row.get("reason", "本章直接参与事件")),
                           "priority": str(row.get("priority", 3))})
        return tuple(result)

    def plan_book(self, prompt: str, *, request_id: str = "book-plan") -> BookPlan:
        """Create the hierarchical book/volume/chapter route once.

        This is an authorial plan packet. It is stored separately from factual
        KnowledgeBase events and is later supplied to the WorldEngine as route
        constraints.
        """
        raw = self._ask(
            "author", request_id,
            "你是整本长篇小说的总作者。先构思世界观、终局和全书路线，"
            "再拆分分卷目标。当前系统采用卷级滚动，禁止一次生成逐章大纲，"
            "每个volume的chapters必须输出空数组[]，分卷路线确定后将另行展开当前整卷章纲，卷长按情节需要自行决定。"
            "计划事件是待发生意图，不是已发生事实。"
            "只输出严格JSON，不写正文。\n" + planning_preference(self) + str(prompt),
            BOOK_PLAN_SCHEMA, 6000)
        def chapter_number(value, default=0):
            if isinstance(value, bool):
                return default
            try:
                return int(value)
            except (TypeError, ValueError):
                match = re.search(r"\d+", str(value or ""))
                return int(match.group()) if match else default

        volumes = []
        for index, item in enumerate(raw.get("volumes", ())):
            if not isinstance(item, Mapping):
                continue
            chapters = []
            chapter_rows = item.get("chapters", item.get("chapter_outline",
                               item.get("chapter_plans", ())))
            for row in chapter_rows:
                if not isinstance(row, Mapping):
                    continue
                number = chapter_number(row.get("number", row.get("chapter",
                                            row.get("chapter_id", 0))))
                events = row.get("required_events", row.get("events", ()))
                if isinstance(events, str):
                    events = (events,)
                objective = row.get("objective", row.get("goal", row.get("title", "")))
                if not objective and events:
                    objective = str(events[0]) if isinstance(events, (list, tuple)) else str(events)
                chapters.append(PlannedChapter(
                    number or (len(chapters) + 1),
                    str(objective or "推进分卷主线"),
                    events,
                    row.get("route_constraints", row.get("constraints", ())),
                    str(row.get("ending_question", "")),
                    row.get("cast", row.get("characters", ())),
                    str(row.get("pov_character", row.get("pov", ""))),
                    row.get("character_goals", row.get("goals", ())),
                    row.get("relationship_changes", row.get("relationships", ()))))
            start = chapter_number(item.get("start_chapter", item.get("start",
                                  min((x.number for x in chapters), default=1))),
                                  min((x.number for x in chapters), default=1))
            end = chapter_number(item.get("end_chapter", item.get("end",
                                max((x.number for x in chapters), default=start))),
                                max((x.number for x in chapters), default=start))
            volumes.append(VolumePlan(
                str(item.get("volume_id", f"volume_{index + 1}")),
                str(item.get("title", f"第{index + 1}卷")),
                str(item.get("purpose", "推进主线")), start, end,
                str(item.get("central_conflict", "")),
                item.get("turning_points", ()), tuple(item.get("character_arcs", ())),
                tuple(chapters)))
        return BookPlan(str(raw.get("title", "未命名长篇")),
                        tuple(raw.get("world_rules", ())),
                        str(raw.get("ending", "")), tuple(volumes))

    def plan_volume(self, *, foundation: Mapping[str, Any], volume: Mapping[str, Any],
                    completed: list[Mapping[str, Any]] = (),
                    request_id: str = "volume-outline") -> tuple[PlannedChapter, ...]:
        """Create and persist the complete chapter route for one volume."""
        start = int(volume.get("start_chapter", 1))
        end = int(volume.get("end_chapter", start))
        prompt = (
            "你是长篇网文主笔。请一次性规划当前整卷的全部章节，不能只规划下一章。"
            f"当前卷章节范围是第{start}章至第{end}章，必须逐章返回完整列表。"
            "每章必须有唯一目标、至少一个新事件、明确状态变化和人物行动。允许事情当章解决，收笔留给主笔。"
            "相邻章节不得复述同一事件，卷末高潮必须留到后段。"
            "已完成章节只用于避开重复，不能把已发生事件重新列为新事件。只返回JSON。\n"
            "全书基础：" + json.dumps(dict(foundation), ensure_ascii=False) +
            "\n当前卷：" + json.dumps(dict(volume), ensure_ascii=False) +
            "\n已完成章节：" + json.dumps(list(completed)[-12:], ensure_ascii=False)
        )
        raw = self._ask("author", request_id, prompt,
                        _ROLLING_VOLUME_OUTLINE_SCHEMA, 6000)
        rows = raw.get("chapters", ()) if isinstance(raw, Mapping) else ()
        by_number = {}
        for row in rows if isinstance(rows, (list, tuple)) else ():
            if not isinstance(row, Mapping):
                continue
            try:
                number = int(row.get("number", row.get("chapter")))
                by_number[number] = PlannedChapter(
                    number, str(row.get("objective", "")).strip(),
                    row.get("required_events", row.get("events", ())),
                    row.get("route_constraints", row.get("constraints", ())),
                    str(row.get("ending_question", "")),
                    row.get("cast", row.get("characters", ())),
                    str(row.get("pov_character", row.get("pov", ""))),
                    row.get("character_goals", row.get("goals", ())),
                    row.get("relationship_changes", row.get("relationships", ())),
                )
            except (TypeError, ValueError):
                continue
        if any(n not in by_number for n in range(start, end + 1)):
            raise ValueError("volume_outline_incomplete")
        return tuple(by_number[n] for n in range(start, end + 1))

    def build_foundation(self, prompt: str, muse_candidates=(), *,
                         request_id: str = "book-foundation") -> BookFoundation:
        """Have AuthorMind consolidate MuseMind options into a book base.

        The prompt is expected to contain the ReaderMind-compressed source
        state for a sequel or an original premise.  It deliberately asks for
        goals and rules, never for chapter prose or future events as facts.
        """
        candidates = tuple(muse_candidates)
        candidate_rows = [x.to_dict() if hasattr(x, "to_dict") else dict(x)
                          for x in candidates]
        # MuseMind may return a rich proposal packet. AuthorMind needs the
        # route distinctions and asset headers, not every explanatory sentence
        # from the retry. Compact this handoff before it enters the long
        # foundation prompt. The full proposals remain available in
        # ``muse_options`` for audit and later planning.
        compact_candidates = []
        for row in candidate_rows[:4]:
            if not isinstance(row, Mapping):
                continue
            assets = []
            for asset in row.get("creative_assets", ()):
                if not isinstance(asset, Mapping):
                    continue
                assets.append({
                    "kind": str(asset.get("kind", "其他"))[:20],
                    "name": str(asset.get("name", ""))[:80],
                    "purpose": str(asset.get("purpose", ""))[:120],
                    "constraints": [str(x)[:80] for x in asset.get("constraints", ())][:3],
                })
                if self.muse_seed is not None:
                    assets[-1].update(dependencies=list(asset.get("dependencies", ()))[:2],
                                      introduction_hint=str(asset.get("introduction_hint", ""))[:120])
            compact_candidates.append({
                "route_id": str(row.get("route_id", ""))[:40],
                "premise": str(row.get("premise", ""))[:180],
                "emotional_direction": str(row.get("emotional_direction", ""))[:120],
                "novelty": str(row.get("novelty", ""))[:120],
                "risks": [str(x)[:100] for x in row.get("risks", ())][:3],
                "reader_payoff": str(row.get("reader_payoff", ""))[:140],
                "world_impact": str(row.get("world_impact", ""))[:160],
                "creative_assets": assets[:3],
            })
        source_prompt = str(prompt)
        # The source is already a ReaderMind compression packet. Keep its
        # leading task/overview and trailing open-thread/rule sections while
        # bounding the author handoff. This avoids an 8B context overflow when
        # the reading layer contains dozens of cards.
        if len(source_prompt) > 48000:
            source_prompt = (source_prompt[:30000] +
                             "\n[中间的重复卡片已由ReaderMind压缩，勿据此补造事实]\n" +
                             source_prompt[-18000:])
        prompt = (
            "你是整本长篇的总作者。根据已确认的原作阅读状态和MuseMind候选，"
            "建立续写或原创所需的全书创作基座。先理解原作世界，再确定世界观基础、"
            "最终完结目标、主线冲突、核心人物成长方向、必须回收的长期伏笔和不可违反的世界规则。"
            "不要编造原作已经发生的事实。原作状态优先，MuseMind只能提出创意，"
            "请在selected_route_id中选择或融合一条路线。世界规则要能用于后续WorldEngine检查。"
            "character_growth是长期目标，foreshadowing是待回收登记，不能当成已经发生。"
            "world_rules只允许写跨章节稳定成立的机制和约束，例如换身、药物、证据链、身份"
            "权限、社会制度、资源限制、时间或超自然机制。人物情绪、普通动作、一次性对话、"
            "人物决定、人物成长和场景结果不得写进world_rules，应该分别写入character_growth、"
            "foreshadowing或待确认的proposed_rules。无法从原作确认的未来设定必须标记为提议，"
            "不能伪装成原作事实。foreshadowing只保留跨章节可回收、与主线或人物成长相关的"
            "线索、秘密、身份、关系、规则和长期冲突，普通动作不得登记。"
            "key_entities只能使用输入中已有的实体，除非明确标记为续写新增候选。"
            "只返回完整JSON，不写正文、分卷或章节。各字段使用短句，避免同义重复。"
            "为保证完整返回，world_rules保留3至8条，character_growth保留不超过6人，"
            "foreshadowing保留6至10条高价值伏笔，key_entities保留不超过12个。\n"
            "MuseMind候选（已压缩，仅作路线选择）：\n" + pack(compact_candidates) + "\n" + source_prompt
        )
        if self.muse_seed is not None:
            prompt += ("\n比较各条候选的因果、代价与原作依据，自主选择最有长线潜力的一条。"
                       "在author_rationale说明选择、保留的创意与首次铺垫，未证实机制仅列入"
                       "proposed_rules。未选路线不要混入既有世界。")
        raw = self._ask("author", request_id, prompt, FOUNDATION_SCHEMA, 4200)
        def rows(name):
            value = raw.get(name, ())
            if isinstance(value, Mapping):
                return tuple(dict(v, character_id=str(k)) if isinstance(v, Mapping)
                             else {"character_id": str(k), "value": v}
                             for k, v in value.items())
            if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
                return ()
            return tuple(x for x in value if isinstance(x, Mapping))
        route = str(raw.get("selected_route_id", "")).strip()
        available = tuple(str(x.get("route_id", "")) for x in candidate_rows
                          if isinstance(x, Mapping))
        if available and route not in available:
            digits = "".join(ch for ch in route if ch.isdigit())
            route = available[int(digits) - 1] if digits.isdigit() and 1 <= int(digits) <= len(available) else available[0]
        world_rules, proposed_rules = _classify_world_rules(
            raw.get("world_rules", ()), raw.get("proposed_rules", ()))
        return BookFoundation(
            title=str(raw.get("title", "未命名作品")),
            world_overview=str(raw.get("world_overview", "")),
            world_rules=world_rules,
            ending=str(raw.get("ending", "")),
            main_conflict=str(raw.get("main_conflict", "")),
            character_growth=rows("character_growth"),
            foreshadowing=_normalize_foreshadowing(raw.get("foreshadowing", ())),
            key_entities=rows("key_entities"),
            themes=tuple(str(x) for x in raw.get("themes", ()) if str(x).strip()),
            selected_route_id=route,
            muse_options=tuple(candidate_rows),
            author_rationale=str(raw.get("author_rationale", "")),
            proposed_rules=proposed_rules,
        )

    def actor(self, context: WriterContext, plan: ChapterPlan | None = None) -> tuple[ActorAdvice, ...]:
        prompt = (
            "你是ActorMind，负责维护授权人物的连续生命线。只分析授权人物。"
            "读取该人物的完整经历摘要、稳定性格、当前状态、已知信息、目标、恐惧、关系、"
            "成长阶段和未解决矛盾，再提出本章行动方案。不要替作者写正文，不要改变世界状态，"
            "不要读取人物不可知的秘密。请明确区分已提交状态、planned成长和本章可能发生的变化。"
            "planned只代表建议，observed必须来自正文，committed只能来自知识库。"
            "除了行动限制，还要填写可能偏离、计划成长、关系变化、所需经历和情绪轨迹。\n" + pack({"context": prompt_context(context, role="actor"),
                                                "plan": execution_plan_view(plan) if plan and not context.private_view else None})
        )
        schema = ACTOR_SCHEMA
        if context.actor_id and ((context.narrative_slice or {}).get("chapter_briefs") or
                                 (context.narrative_slice or {}).get("mode") == "volume_rolling"):
            # Each volume-planning call is for one actor, not one entry per
            # chapter (or per member of the cast). Keep all growth fields.
            entry = ACTOR_SCHEMA["properties"]["advice"]["items"]
            item = dict(entry, properties={**entry["properties"],
                        "character_id":{"type":"string","enum":[str(context.actor_id)]}})
            schema = obj(advice=dict(type="array", minItems=1, maxItems=1, items=item))
            prompt += ("\n只返回该授权人物的一条综合建议，按交接顺序写行动与成长。"
                       "每个字段一两句，knows最多三项。角色未出场时说明行动限制，不虚构在场。")
            route = context.narrative_slice or {}
            target = route.get("chapter_target") or {}
            if route.get("mode") == "volume_rolling" and target and not context.private_view:
                assignment = [row for row in target.get("cast", ())
                              if row.get("character_id") == context.actor_id]
                prompt += (f"\n只为第{context.chapter}章的{context.actor_id}提出下一步行动。"
                           "前章动作已结束，不能把旧建议或读者的回顾当本章目标。以下任务只供创作，"
                           "不得提前转为人物知道的事实。按此人的立场写眼前想办的一件事和行动边界。\n"
                           + pack(dict(role=assignment, objective=target.get("objective"),
                                       constraints=target.get("route_constraints"))))
        raw = self._ask("actor", self._id("actor"), prompt, schema, 2600)
        allowed = ({context.actor_id} if context.actor_id else
                   {str(item.get("id")) for item in context.active_characters})
        aliases = {}
        for item in context.active_characters:
            if isinstance(item, Mapping):
                ident = str(item.get("id", ""))
                label = str(item.get("label", ""))
                if ident and label:
                    aliases[label] = ident
                    # Reading cards often carry an internal hash as id while
                    # the model answers with the visible character name. Keep
                    # aliases from the card and accept a visible-name
                    # substring match during normalization.
                    for alias in item.get("aliases", ()) if isinstance(item.get("aliases", ()), (list, tuple)) else ():
                        aliases[str(alias)] = ident
        rows = raw.get("advice", raw.get("actor_advice", ()))
        # Compatible remote endpoints sometimes return one rich character
        # packet instead of the canonical ``advice`` array. Normalize that
        # packet without discarding its evidence fields.
        if not rows and isinstance(raw, Mapping) and (
                raw.get("actor_id") or raw.get("character_label")):
            analysis = raw.get("analysis", raw)
            if not isinstance(analysis, Mapping):
                analysis = raw
            actions = raw.get("suggested_actions", raw.get("action_suggestions", ()))
            if isinstance(actions, Mapping):
                actions = [actions]
            if not isinstance(actions, (list, tuple)):
                actions = [actions] if actions else []
            action_text = "；".join(
                str(item.get("description", item.get("action", item)))
                if isinstance(item, Mapping) else str(item)
                for item in actions[:4])
            rows = [{
                "character_id": raw.get("actor_id", raw.get("character_label", "")),
                "knows": analysis.get("known_facts", analysis.get("current_state_summary", ())),
                "goal": analysis.get("current_goals", analysis.get("goals", "")),
                "fear": analysis.get("current_fears", analysis.get("fears", "")),
                "proposed_action": action_text,
                "constraint": analysis.get("limitations", analysis.get("constraints", "")),
                "possible_deviation": analysis.get("possible_deviation", analysis.get("alternatives", "")),
                "planned_growth": analysis.get("planned_growth", analysis.get("growth_direction", "")),
                "planned_relationship_change": analysis.get(
                    "planned_relationship_change", analysis.get("relationship_change", "")),
                "required_experience": analysis.get("required_experience", analysis.get("required_event", "")),
                "emotional_trajectory": analysis.get("emotional_trajectory", analysis.get("emotion", "")),
                "arc_stage": analysis.get("arc_stage", analysis.get("stage", "")),
            }]
        result_rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            requested_id = str(row.get("character_id", ""))
            normalized_id = aliases.get(requested_id, requested_id)
            if normalized_id not in allowed and requested_id:
                for label, ident in aliases.items():
                    if requested_id in str(label) or str(label) in requested_id:
                        normalized_id = ident
                        break
            if normalized_id not in allowed:
                continue
            known = row.get("knows", row.get("known_facts", ()))
            goals = row.get("goal", row.get("goals", ""))
            fears = row.get("fear", row.get("fears", ""))
            actions = row.get("proposed_action", row.get("possible_actions", ""))
            constraints = row.get("constraint", row.get("constraints", ""))
            possible_deviation = row.get("possible_deviation", row.get("deviation", ""))
            planned_growth = row.get("planned_growth", row.get("growth_direction", ""))
            planned_relationship_change = row.get(
                "planned_relationship_change", row.get("relationship_change", ""))
            required_experience = row.get("required_experience", row.get("required_event", ""))
            emotional_trajectory = row.get("emotional_trajectory", row.get("emotion", ""))
            arc_stage = row.get("arc_stage", row.get("stage", ""))
            def text_value(value):
                if isinstance(value, (list, tuple)):
                    return "；".join(str(x) for x in value)
                return str(value or "")
            result_rows.append(ActorAdvice(
                character_id=normalized_id,
                knows=tuple(str(x) for x in known) if isinstance(known, (list, tuple)) else (str(known),) if known else (),
                goal=text_value(goals), fear=text_value(fears),
                proposed_action=text_value(actions), constraint=text_value(constraints),
                possible_deviation=text_value(possible_deviation),
                planned_growth=text_value(planned_growth),
                planned_relationship_change=text_value(planned_relationship_change),
                required_experience=text_value(required_experience),
                emotional_trajectory=text_value(emotional_trajectory),
                arc_stage=text_value(arc_stage)))
        return tuple(result_rows)

    def write(self, context: WriterContext) -> str:
        def natural_cut(value: str, limit: int = 7000) -> str:
            """Keep a long local completion at a readable sentence boundary."""
            if len(value) <= limit:
                return value.strip()
            head = value[:limit]
            positions = [head.rfind(mark) for mark in ("。", "！", "？", "\n\n")]
            cut = max(positions)
            return (head[:cut + 1] if cut >= 1200 else head).strip()

        volume_rolling = (
            isinstance(context.narrative_slice, Mapping)
            and context.narrative_slice.get("mode") == "volume_rolling"
        )
        route_instruction = (
            "按本章计划写，人物建议和读者反馈只用于拿捏语气、反应和节奏。"
            "人物离开现场后再次发言要有返回或联络的过程。物品与人的去向要衔接。"
            if volume_rolling else
            "narrative_slice.chapter_target是本章的正式路线目标，以最终章纲和前章正文为准，参考其objective和required_events，"
            "其ending_question仅供参考。chapter_target不是上一章内容，不能把上一章已经完成的动作改写成当前章。"
        )
        handoff = (
            "recent_text是压缩时间线，previous_outcome是已发生的状态变化。"
            "以本章章纲和执行计划beats为依据，让行动产生本章特有的后果。"
            if volume_rolling else
            "previous_chapter_text是紧邻上一章的完整正文，recent_text是压缩时间线。"
            "承接上一章结尾，不复写旧事件。落实章纲里的volume_progress、book_progress、new_state_changes和used_events。"
        )
        payload = prompt_context(context, role="writer")
        closing = ((payload.get("style_profile") or {}).get("closing") or
                   "本章事情办到位就自然停笔。收束方式由你决定。") if volume_rolling else None
        prompt = (
            _serial_assignment(payload)
            + "直接写本次更新的正文，不写标题、提纲或说明。通常约3500至6000字，"
            "篇幅随事情自然展开。让人看见人物如何把事情办成或办砸，写足交涉、误判、付出的代价和事后的反应。"
            "叙述跟着人物打算走，写他怎么盘算、吃瘪、改口和补救。一个反应可以独立成段，长短交替。"
            "篇幅用来展开人物周旋，动作直接写，少用连串比喻和感官描写。"
            "你可以自主选择叙事人称与视角，保持人物口吻，转场时让读者认清谁在何处。写法参考style_profile，示例仅看节奏，不移用其中的物件、事件和句子。"
            "接住前章处境，直接展开本章的新事件。"
            + handoff + route_instruction + "\n" + _writing_materials(payload)
        ) if closing else (
            "你是长篇网络小说主笔。一次写出完整章节正文。"
            "剧情推进、人物行动和冲突后果优先。允许训练、对话、过渡、"
            "日常片段和适度重复。通常写成约3500至6000个汉字的网文整章。"
            "完成本章目标并写清场景后果后，在正文末尾单独输出【本章完】并立即停止。"
            "在正文少于3000个汉字前不得输出【本章完】或结束生成。"
            "不要为了达到数字而重复，也不要无故提前结束。"
            "不要输出标题、提纲、摘要、解释、JSON或控制词。不要因为完成一个局部动作就提前结束，"
            "应完成章级目标后自然停笔。普通文学表达完全由你决定。\n"
            "文风与展开要求：这是网文正文，不是章纲摘要或剧情报告。"
            "正文必须有正常的叙事段落，不能写成对白脚本。整章对白占比控制在35%以内，"
            "任意连续两段对白后必须插入叙述段。至少写出5个包含环境、动作、心理或即时后果的叙事段落，"
            "每个叙事段落展开至少80个汉字。人物说话必须服务于行动和冲突，不能用重复问答填充篇幅。"
            "把每个关键事件落到具体场景中，写清人物所处的时间地点、可见动作、对白、"
            "心理反应和动作造成的即时后果。场景之间要有自然转场，人物要通过说话和行动推进情节。"
            "禁止用作者旁白替人物下结论或解释主题。少写‘我知道’‘我们必须’‘否则’‘从这一刻起’、"
            "‘这意味着’‘某种变化’‘眼中闪过一丝坚定’等模板句。不要写‘他们将不再……而是……’、"
            "‘这不是……而是……’式总结。需要表达决心时，必须让人物通过具体动作、物件、选择和当场后果表现，"
            "不要在场景末尾用一句抽象宣言概括接下来要做什么。"
            "不要连续使用‘他意识到’‘他开始’‘他决定’来概括剧情，禁止把多个事件压缩成几句总结。"
            "章纲只作为后台路线，不能照抄章纲句子；不要在只完成一个局部动作时提前收束。"
            "完成章级目标后自然收场，输出【本章完】后停止，不要继续无限扩写。\n"
            + handoff + route_instruction
            + "正文至少出现一个能改变后续局势的宏观结果。若只是同一地点的再次争执、同一线索的重复揭示、"
            "或把上一章的动作换词重写，视为失败。\n"
            "结合audience_profile的情绪节奏与具体意见，避开近期用过的开头和收尾，不把反馈写入故事。"
            "如果输入包含style_profile，按场景选用其中的互动、留白与节奏技法，不要逐项套用。"
            "样例只用于学习文风，不能复制原句、人物、剧情或事实。\n"
            "章纲中的人物成长和关系变化是本章执行目标。请在正文中自然表现，"
            "但保留人物选择的具体表现空间。只有正文实际写出的变化才会进入后续世界状态。\n"
            + _writing_materials(payload)
        )
        # Prose uses a plain-text channel. Wrapping a 3,000-6,000 character
        # chapter in JSON causes some economical gateways to hit the envelope
        # boundary even when the prose itself is complete.
        # Leave enough room for a 4,500-character Chinese chapter while
        # avoiding an unbounded generation that gets cut off by max_tokens.
        # Do not impose an artificial short chapter cap. The server context
        # remains the hard boundary and the prose prompt provides the natural
        # chapter stopping condition.
        # 9k completion tokens leaves room for a normal 3.5k-6k Chinese
        # web-fiction chapter while preventing an abnormal continuation from
        # occupying the local GPU for many minutes.
        def compose(task, instructions):
            # Keep the scene ending after the long handoff on every prose call,
            # including retries. Never cut the last paragraph programmatically.
            if closing:
                instructions += "\n收笔时，" + closing + "另起一行输出【本章完】后立即停止。"
            result = self._ask_text("writer", self._id(task), instructions + _opening_instruction(payload), 9000)
            return result.replace("【本章完】", "").strip()

        text = compose("write", prompt)
        if text.startswith("{"):
            try:
                decoded = json.loads(text)
                if isinstance(decoded, dict):
                    text = str(decoded.get("正文", decoded.get("text", text))).strip()
            except (TypeError, json.JSONDecodeError):
                pass
        if _original_pass.get():
            if not text:
                raise ValueError("empty_original_draft")
            return text
        # Strict full-chapter retry belongs to the rolling production route.
        # Legacy staged/unit callers intentionally use short prose fixtures
        # to test role wiring and must not trigger a second writer request.
        if text and len(text) < 2000 and context.narrative_slice is not None:
            # A plain-text local route can emit an early scene ending even
            # though the chapter objective is unfinished. Retry the whole
            # chapter once. This is a fresh complete generation, never prose
            # stitching or paragraph continuation.
            retry_prompt = prompt + (
                "\n上一版只有" + str(len(text)) + "个汉字，属于未完成的短场景，不能作为整章。"
                "请从头重写完整章节。正文至少3000个汉字，通常控制在3500至6000字。"
                "必须包含多个正常叙事段落，不能连续用对白构成正文。"
                "完成章级目标后输出【本章完】并立即停止。"
                "必须完成章纲中的主要事件、人物选择和冲突后果，"
                "在完成这些内容前不要自然停笔。允许加入必要的对白、过渡、日常细节和人物反应，"
                "但不要重复同一段，也不要输出提纲、解释或JSON。只返回连续小说正文。")
            text = compose("write-length-retry", retry_prompt)
            if text.startswith("{"):
                try:
                    decoded = json.loads(text)
                    if isinstance(decoded, dict):
                        text = str(decoded.get("正文", decoded.get("text", text))).strip()
                except (TypeError, json.JSONDecodeError):
                    pass
        # A long output can still be unusable when the model repeats one
        # dialogue block.  Detect exact paragraph/line loops before ReaderMind
        # and spend one whole-chapter retry on a fresh narrative path.
        if text and _writer_repetition(text):
            retry_prompt = prompt + (
                "\n上一版出现了明显的重复对白或重复段落，不能保留。请从头重写整章，"
                "改用至少三个不同场景，让叙述段落承担环境、动作、心理和因果推进。"
                "连续对白不得超过两段，禁止复述上一版句子，正文至少3000个汉字。"
                "只输出新的连续小说正文。")
            text = compose("write-repetition-retry", retry_prompt)
        if text and not volume_rolling and _writer_machine_style(text):
            retry_prompt = prompt + (
                "\n上一版存在明显的模型总结腔。请从头重写整章，不要使用抽象宣言或作者式解释。"
                "禁止把‘我知道、我们必须、否则、从这一刻起、这意味着、没有退路’串成结论。"
                "把决心改写为可见的动作、对话中的具体信息、环境阻碍和立即产生的后果。"
                "每个场景必须发生具体事件，结尾用正在发生的动作或新信息收束。"
                "只输出连续小说正文，不输出说明。")
            text = compose("write-natural-retry", retry_prompt)
        if text and _cross_chapter_echo(_previous_chapter_for_echo(context), text):
            retry_prompt = prompt + (
                "\n上一版把上一章正文大段复制到了本章，属于严重的跨章节回声。"
                "必须从上一章最后一个动作之后继续，不能重写、复述或复制上一章开头。"
                "先改变场景中的即时条件，再推进本章章纲事件。上一章原文只用于理解人物和未完成动作，"
                "不得把其中任何连续段落原样输出。请从头返回新的完整章节正文。")
            text = compose("write-cross-chapter-retry", retry_prompt)
            if _cross_chapter_echo(_previous_chapter_for_echo(context), text):
                raise ValueError("cross_chapter_echo_after_retry")
        # Short output is reported by Coordinator as a diagnostic. Do not
        # silently issue a second chapter request here. A natural stopping
        # point is a Writer decision, and a retry would duplicate a complete
        # chapter call while making role traces misleading.
        if not text:
            # A few compatible endpoints answer the first structured prose
            # request with an empty JSON array even though the same model can
            # write normally. Retry once with an English field and an explicit
            # no-explanation instruction. This is still one chapter-level
            # generation, never paragraph stitching or reviewer rewriting.
            retry_prompt = prompt + (
                "\n上一次没有返回正文。现在直接写出完整章节，只返回小说正文，"
                "不要返回空数组、JSON、提纲或解释。")
            text = compose("write-retry", retry_prompt)
        if not text:
            raise ValueError("empty_writer_output")
        return text if self.advisory_only else natural_cut(text)

    def rewrite(self, draft: str, review: ReaderReview | dict[str, Any],
                context: WriterContext) -> str:
        """Rewrite one complete chapter from ReaderMind feedback.

        This is intentionally a full-chapter call. The old draft is supplied
        as material, while world facts, the final chapter plan and character
        action packets remain authoritative. ReaderMind can request changes to
        pacing or novelty, but it cannot create facts or write the ledger.
        """
        if not isinstance(draft, str) or not draft.strip():
            raise ValueError("draft")
        if not isinstance(context, WriterContext):
            raise TypeError("context")
        packet = review.to_dict() if hasattr(review, "to_dict") else review
        payload = prompt_context(context, role="writer")
        if (payload.get("narrative_slice") or {}).get("mode") == "volume_rolling":
            materials = "本章写作资料：\n" + _writing_materials(payload)
        else:
            materials = (
                "最终章纲：\n" + pack(context.plan.to_dict() if context.plan else {}) +
                "\n人物行动条件：\n" + pack([x.to_dict() for x in context.actor_advice]) +
                "\n固定文风：\n" + pack(payload.get("style_profile", {}))
            )
        prompt = (
            _serial_assignment(payload)
            + "你是长篇网络小说主笔。请根据ReaderMind的整章反馈，重写完整章节。"
            "保留已经发生的事实、人物身份、时间线、章纲目标和确实未解决的事情。收笔方式由你决定。"
            "只处理ReaderMind提出的节奏、重复、无聊、困惑和新意问题。"
            "不能把ReaderMind的猜测写成事实，不能输出提纲、解释或分段控制词。"
            "必须一次返回完整正文，正文可以自然停笔。\n" + materials +
            "\nReaderMind反馈：\n" + pack(packet) +
            "\n本章待重写草稿：\n" + draft
        )
        if (payload.get("style_profile") or {}).get("closing"):
            prompt += "\n" + payload["style_profile"]["closing"]
        opening = _opening_instruction(payload)
        raw = self._ask("writer", self._id("rewrite"), prompt + opening,
                        obj(正文=dict(type="string")), 7500)
        text = str(raw.get("正文", raw.get("text", ""))).strip()
        if not text:
            retry = self._ask(
                "writer", self._id("rewrite-retry"),
                prompt + "\n上一响应为空。现在只返回包含完整正文的JSON对象。" + opening,
                obj(text=dict(type="string")), 7500)
            text = str(retry.get("正文", retry.get("text", ""))).strip()
        if not text:
            raise ValueError("empty_rewrite_output")
        return text

    def review(self, draft: str, context: WriterContext, *, recent_text: str = "") -> ReaderReview:
        """Evaluate a complete chapter from a reader perspective.

        The review is deliberately proposal-only. It can request a whole
        chapter rewrite, but it cannot write facts, change the plan, or mutate
        the KnowledgeBase. Evidence spans are retained only when they match
        the supplied draft exactly.
        """
        if not isinstance(draft, str) or not draft.strip():
            raise ValueError("draft")
        if not isinstance(context, WriterContext):
            raise TypeError("context")
        prompt = (
            "你是ReaderMind，负责判断完整章节是否有吸引力、新意和情绪推进。"
            "只评价读者体验，不核验世界事实，不写正文，不修改人物卡。"
            "请比较最近章节，指出重复、无聊、困惑和吸引人的地方。平静收场也可以成立，不要求每章都有悬念。"
            "情绪曲线必须按场景给出，"
            "并逐字复制当前正文中唯一的一小段连续文字作quote，不要改写。所有评分和intensity在0到1之间。"
            "留意连续使用的开头、收尾和关系桥段，写入must_fix。指出读者想看的具体互动、幽默、"
            "人物反应和情绪落差。低新意或节奏问题只能提出整章修改建议，"
            "不要把个人偏好写成硬逻辑错误。输出严格JSON。\n"
            "当前章纲：\n" + pack(execution_plan_view(context.plan) if context.plan else {}) +
            "\n最近章节：\n" + str(recent_text)[-4000:] +
            "\n当前完整正文：\n" + draft
        )
        raw = self._ask("reader", self._id("review"), prompt,
                        READER_REVIEW_SCHEMA, 3000)
        curve = []
        rows = raw.get("emotional_curve", raw.get("emotion_curve", ()))
        if isinstance(rows, (str, bytes)) or not isinstance(rows, (list, tuple)):
            rows = ()
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                scene = str(row.get("scene", row.get("label", "场景")))
                emotion = str(row.get("emotion", row.get("feeling", "未知")))
                intensity = float(row.get("intensity", row.get("score", 0.0)))
                if 1 < intensity <= 10:
                    intensity /= 10
                evidence = locate(draft, row)
                curve.append(ReaderEmotionPoint(scene, emotion, intensity, evidence))
            except (TypeError, ValueError):
                continue
        def score(*names):
            for name in names:
                if name in raw:
                    try:
                        value = float(raw[name])
                        # Reader prompts often use a 0-10 rubric while the
                        # production contract stores normalized 0-1 scores.
                        # Normalize that rubric and make malformed model
                        # values non-blocking for the chapter pipeline.
                        if value > 1.0 and value <= 10.0:
                            value /= 10.0
                        if not math.isfinite(value):
                            return 0.0
                        return max(0.0, min(1.0, value))
                    except (TypeError, ValueError):
                        pass
            return 0.0
        def strings(*names):
            for name in names:
                value = raw.get(name)
                if isinstance(value, (list, tuple)):
                    return tuple(str(x) for x in value if str(x).strip())
                if isinstance(value, str) and value.strip():
                    return (value,)
            return ()
        return ReaderReview(
            emotional_curve=tuple(curve),
            engagement=score("engagement", "engagement_score"),
            novelty=score("novelty", "novelty_score"),
            boredom_risk=score("boredom_risk", "boredom"),
            confusion_risk=score("confusion_risk", "confusion"),
            reader_questions=strings("reader_questions", "questions"),
            must_fix=strings("must_fix", "revision_requests"),
            strengths=strings("strengths", "keep"),
            next_plot_demands=strings("next_plot_demands", "reader_demands", "next_expectations"),
            rewrite_required=bool(raw.get("rewrite_required", raw.get("needs_rewrite", False))),
        )

    def reader_review(self, draft: str, context: WriterContext, *, recent_text: str = "") -> ReaderReview:
        """Explicit alias used by Coordinator integrations."""
        return self.review(draft, context, recent_text=recent_text)

    def world_preflight(self, plan: ChapterPlan, context: WriterContext) -> GuardReport:
        """Use a separate Qwen call as the world-state guard.

        This call receives the approved AuthorMind plan and the canonical
        world view. It may report hard continuity conflicts or warnings, but
        it cannot create a route, alter the plan, or write the KnowledgeBase.
        """
        prompt = (
            "你是LitMind-Qwen世界状态核验器。只检查章纲是否违反已经确认的人物、物品、"
            "地点、关系、时间轴和世界规则，并说明章纲成立后必须更新的状态。不要提出新剧情，"
            "不要改写章纲，不要评价文笔。身份、归属、时间倒退、知情越权和硬规则破坏才是"
            "hard_conflicts，普通文学选择只能是warnings。输出严格JSON。\n"
            "当前世界：\n" + pack(prompt_context(context, role="litmind") if plan.outline_decision else context.to_dict()) +
            "\nAuthorMind章纲：\n" + pack(execution_plan_view(plan))
        )
        raw = self._ask("verifier", self._id("world-preflight"), prompt,
                        WORLD_PREFLIGHT_SCHEMA, 2200)
        hard = tuple(GuardConflict("qwen_world_hard", str(x), "hard")
                     for x in raw.get("hard_conflicts", ()))
        warnings = tuple(GuardConflict("qwen_world_warning", str(x), "warning")
                         for x in raw.get("warnings", ()))
        repairs = tuple(str(x) for x in raw.get("repairs", ()))
        allowed = bool(raw.get("allowed", not hard)) and not hard
        return GuardReport(allowed, hard, warnings, repairs)

    def bind(self, draft: str, context: WriterContext,
             candidates: tuple[CandidateEvidence, ...]) -> LedgerProposal:
        def clean_state(value):
            if isinstance(value, dict):
                return {k: clean_state(v) for k, v in value.items() if k != "as_of"}
            if isinstance(value, (tuple, list)):
                return [clean_state(v) for v in value]
            return value

        undisclosed_for_ledger = set()
        if isinstance(context.narrative_slice, Mapping):
            bf_ledger = context.narrative_slice.get("book_foundation")
            if isinstance(bf_ledger, Mapping):
                undisclosed_for_ledger = {str(r) for r in bf_ledger.get("undisclosed_rules", ())}
        ledger_rules = (
            tuple(r for r in context.hard_rules if str(r) not in undisclosed_for_ledger)
            if undisclosed_for_ledger else context.hard_rules
        )
        cast = volume_cast(context.narrative_slice, mentioned_in=draft)
        ledger_context = {
            "姓名对照（不代表在场）": [(x["character_id"], x["label"]) for x in cast],
            "章节": context.chapter,
            "分支": context.snapshot_branch,
            "当前人物": [
                {"id": item.get("id"), "label": item.get("label")}
                for item in context.active_characters
            ],
            "当前关系": clean_state(context.current_relations),
            "开放线索": clean_state(context.open_threads),
            "世界硬规则": ledger_rules,
        }
        prompt = (
            "你是世界账本绑定器。阅读完整正文、当前世界上下文和LitMind候选。"
            "若原文明确写出角色相信、听闻、怀疑或撤回，用kind=component、epistemic=fact填写认知行为，"
            "memory_observer填人物id，memory_mode填认知类别，听闻可填memory_speaker。"
            "subject/key/value填所指对象和内容，绝不另作客观断言。普通事实省略所有memory字段。"
            "只记录正文中确实发生且可能影响后文的事实。每条claim的quote必须从正文逐字复制一小段连续且唯一的短句，尽量含主语。"
            "本章结尾定位（原文末段，下面会在原位置再次出现）：" + closing_observation(draft, 420) + "\n"
            "先看结尾再回顾本章，按对后文影响选出已生效的决定、身份或关系变化、重要线索、"
            "行动结果和人物成长。只记录对下一章有用的结果，优先选择LitMind给出的可靠引文。"
            "不要提交普通细节、表情和气氛。不要把人物猜测当作现实结果。"
            "value概括成简洁的新状态，quote提供连续原句。不要把整个段落复制成value。"
            "当前人物列表中的id是已知实体的首选标识。正文中首次直接出现、且确实参与本章"
            "事件的新人物、事物或地点，可以在claims中先用kind=entity建立实体卡，key必须是人物、"
            "事物或地点，value填写该实体的名称，subject填写同一个稳定id。后续claim可以引用"
            "这个新id。不要把未在正文中出现的名字写入账本。audience只填写已知或同一批entity"
            "claim中建立的人物id。不要使用旧章节编号、E1.1.1或as_of数字作为subject、key、value"
            "或正文偏移。materiality只能选continuity或major。动机、命令和实际行动要区分。"
            "人物成长必须单独使用key=arc_state的component claim，value为对象，可包含stage、"
            "target、observed_deltas和unresolved_tension。observed_deltas只能填写本章正文直接"
            "显示的变化，不能把AuthorMind的计划或人物猜测写成已发生。不要填写committed_deltas，"
            "它只有在本章通过WorldEngine并提交KnowledgeBase后才由下一章读取为已确认成长。"
            "如果本章没有明确成长，不要为了凑字段创建arc_state。\n"
            "硬冲突只填写身份、时间线、物品归属、知情越权和已确认世界规则破坏。"
            "文笔、篇幅、场景形式和普通重复只能写入warnings。\n"
            "epistemic必须取fact、creative或hypothesis。fact表示正文明确发生且有直接证据的事实，"
            "creative表示作者在本章提出但没有原文依据的新设定或新创意，hypothesis表示正文暗示、"
            "人物猜测或尚未证实的因果。creative和hypothesis可以保留供下一章审阅，但绝不能写入世界账本。"
            "只有fact且materiality为major或continuity的claim允许提交。\n"
            "最多提交4条最重要claim，优先剧情推进、人物状态、关系、关键线索和章末问题。"
            "必须在输出上限前返回完整JSON，普通细节直接省略。\n"
            "状态和行动一律kind=component。key用location、decision、status、arc_state等，"
            "例如确认失去继承权是状态变化，手指发抖和看了一眼没有长期意义。指令不等于已执行，"
            "气氛和修辞不能当人物属性。只记录在场知情者，不能确定则audience留空。"
            "不要计算字符位置或时间，程序将定位引文。无法确认精确引文时不要填写claim。\n"
            + pack(dict(正文=draft, 上下文=ledger_context,
                        LitMind候选=[{"quote":x.span.quote,"action":x.action} for x in candidates]))
            + "\n只写对后文有影响的结果。先从最后场景的状态变化开始，若没有可确认的变化则列表留空。"

        )
        # BinderMind has its own evidence-binding role. Verifier is reserved
        # for world preflight and must not silently perform ledger extraction.
        try:
            raw = self._ask("binder", self._id("bind"), prompt,
                            LEDGER_SCHEMA, 1400)
        except AssertionError as exc:
            # Older local test routers exposed the ledger role as
            # ``verifier``.  Keep that adapter compatible while production
            # routers continue to use the explicit BinderMind route.
            if str(exc).strip().lower() not in {"binder", "unexpected role binder"}:
                raise
            raw = self._ask("verifier", self._id("bind-legacy"), prompt,
                            LEDGER_SCHEMA, 1400)
        # BinderMind sometimes labels ordinary emotional or relationship
        # developments as ``hard_conflicts``. They are valid literary changes
        # and must not stop a chapter. Keep hard status for continuity facts
        # only, while recording the downgraded items as warnings for review.
        continuity_markers = ("身份", "时间线", "时间倒退", "物品归属", "世界规则",
                              "规则破坏", "知情越权", "越权", "已死亡", "年龄不符",
                              "地点矛盾", "归属矛盾", "不存在")
        downgraded = []
        retained = []
        for value in raw.get("hard_conflicts", ()):
            message = str(value)
            if any(marker in message for marker in continuity_markers):
                retained.append(GuardConflict("ledger_hard", message, "hard"))
            else:
                downgraded.append(GuardConflict("ledger_warning", message, "warning"))
        hard = tuple(retained)
        warnings = tuple(downgraded) + tuple(GuardConflict("ledger_warning", str(x), "warning")
                                             for x in raw.get("warnings", ()))
        claims = []
        known_rows = tuple(context.known_entities) or tuple(context.active_characters)
        known = {
            str(item.get("id")): str(item.get("id"))
            for item in known_rows
        }
        known.update({
            str(item.get("label")): str(item.get("id"))
            for item in known_rows
        })
        known_kinds = {
            str(item.get("id")): str(item.get("kind", ""))
            for item in known_rows
        }
        rows = [row for row in raw.get("claims", ()) if isinstance(row, dict)]

        # Materialize identities only on first literal mention. Planned actions,
        # traits and relationships never become facts through this path.
        created = {}
        labels = {str(item.get("id")): str(item.get("label")) for item in known_rows}

        def warn(code, message):
            nonlocal warnings
            warnings += (GuardConflict(code, message, "warning"),)

        def register(ident, label, category, span, visible):
            if ident in known or label in known or not label or label not in span.quote:
                return
            if not ident or re.search(r"\s|:event:|\*", ident + label):
                return
            known[ident] = known[label] = ident
            known_kinds[ident], labels[ident] = category, label
            created[ident] = span
            claims.append(LedgerClaim(
                evidence=span, subject=ident, key=category, value=label, kind="entity",
                audience=(ident,) if category == "人物" else (), reader=visible))

        # If a name occurs inside the first assertion, register it at that
        # assertion's span so WorldEngine creates the card before the update.
        spans = [span for row in rows if (span := locate(draft, row)) is not None]
        for person in cast:
            ident, label = person["character_id"], person["label"]
            if label in known:
                known.setdefault(ident, known[label])
                continue
            start = draft.find(label)
            if start >= 0 and not re.fullmatch(r"[A-Za-z]+\d+", label):
                name = EvidenceSpan(start, start + len(label), label)
                enclosing = [x for x in spans if x.start <= start and name.end <= x.end]
                first = min(enclosing, key=lambda x: (x.start, x.end), default=name)
                register(ident, label, "人物", first, True)

        def available(ident, span):
            first = created.get(ident)
            return not first or (first.start <= span.start and first.end <= span.end)

        def declaration(row):
            return row.get("kind") == "entity" and str(row.get("key")) in {"人物","事物","地点"}

        seen = set()
        for row in sorted(rows, key=lambda item: not declaration(item)):
            span = locate(draft, row)
            if span is None:
                warn("invalid_evidence", "引文缺失、重复或与正文不符，未写入")
                continue
            raw_subject = str(row.get("subject") or "").strip()
            kind = str(row.get("kind", "component"))
            key = str(row.get("key") or "").strip()
            value = row.get("value")
            # Some compact Qwen endpoints echo evidence metadata inside value.
            # Strip that envelope before it reaches WorldEngine. Preserve arc
            # packets, otherwise choose the narrative state field only.
            if isinstance(value, Mapping) and str(row.get("key")) != "arc_state":
                for field in ("state", "status", "description", "summary", "result", "value"):
                    candidate = value.get(field)
                    if isinstance(candidate, (str, int, float, bool, list, tuple, dict)):
                        value = candidate
                        break
                else:
                    value = {str(k): v for k, v in value.items()
                             if k not in {"materiality", "quote", "start", "end", "story", "until"}}
            materiality = row.get("materiality", "major")
            epistemic = row.get("epistemic", "fact")
            if (not key or re.search(r"\s", key) or kind not in {"entity","component","relation"}
                    or materiality not in ("major","continuity","ordinary")
                    or epistemic not in ("fact","creative","hypothesis")):
                warn("invalid_claim", "无效字段，已隔离")
                continue
            if any(row.get(k) for k in ("memory_observer","memory_mode","memory_speaker")):
                observer = known.get(str(row.get("memory_observer")))
                speaker = known.get(str(row.get("memory_speaker"))) if row.get("memory_speaker") else None
                subject = known.get(raw_subject)
                mode = row.get("memory_mode")
                if (not subject or not available(subject, span) or kind != "component"
                        or mode not in _CLAIM["properties"]["memory_mode"]["enum"]
                        or known_kinds.get(observer) != "人物" or not available(observer, span)
                        or (row.get("memory_speaker") and
                            (known_kinds.get(speaker) != "人物" or not available(speaker, span)))):
                    warn("invalid_memory", "认知主体或来源不明确，未提交")
                    continue
                claims.append(LedgerClaim(evidence=span, subject=subject, key=key, value=value,
                              memory_observer=observer, memory_mode=mode, memory_only=True,
                              memory_speaker=speaker, materiality=materiality, epistemic=epistemic))
                continue
            if declaration(row):
                if (epistemic != "fact" or materiality == "ordinary" or not isinstance(value, str)
                        or not value.strip() or value.strip() not in span.quote):
                    warn("unconfirmed_entity", "新卡缺少直接事实依据")
                    continue
                register(raw_subject or value.strip(), value.strip(), key, span, bool(row.get("reader")))
                continue
            raw_subject = known.get(raw_subject)
            if not raw_subject or not available(raw_subject, span):
                warn("unknown_claim_entity", "主体尚未在本条证据前建卡")
                continue
            if kind == "entity":
                # Old adapters mislabeled attributes as entities. Require direct
                # attribution before accepting such a repair.
                if key not in {"action","statement","position","location","decision","emotional_state",
                               "knowledge","state","goal","status","动作","状态","位置", *_ARC_KEYS}:
                    warn("invalid_entity_kind", "无法判断属性含义，已隔离")
                    continue
                if labels[raw_subject] not in span.quote:
                    warn("unattributed_claim", "错误分类的属性缺少主体引文")
                    continue
                kind = "component"
            if (key in {"entity","environment","sensory"} or value is None or value == ""
                    or (key == "action" and value == span.quote and len(span.quote) > 25)):

                warn("invalid_attribute", "空值或环境描写不写入人物状态")
                continue
            if kind == "relation":
                target = known.get(str(value))
                if target and not available(target, span):
                    warn("unconfirmed_relation", "关系目标尚未建卡")
                    continue
                value = target or value
                kind = normalize_claim_kind(kind, value, set(known.values()))
            if _is_arc_claim(key, value, known_kinds.get(raw_subject, "")):
                kind, key = "component", "arc_state"
                value = _normalize_arc_value(value)
                if not value["observed_deltas"]:
                    warn("unobserved_growth", "没有实际变化的成长建议不更新人物卡")
                    continue
            audience = []
            for item in row.get("audience") or ():
                mapped = known.get(str(item))
                if (mapped and available(mapped, span) and known_kinds.get(mapped) == "人物"
                        and mapped not in audience):
                    audience.append(mapped)
            if materiality != "ordinary" and epistemic == "fact":
                token = (span.end, kind, raw_subject, key, str(value) if kind == "relation" else "")
                if token in seen:
                    warn("duplicate_claim", "同一位置同一属性的重复断言已隔离")
                    continue
                seen.add(token)
            # Book-wide story time comes from verified spans via build_entries.
            claims.append(LedgerClaim(
                evidence=span, subject=raw_subject, key=key, value=value,
                kind=kind, audience=tuple(audience), reader=bool(row.get("reader", False)),
                materiality=materiality, epistemic=epistemic))
        if (context.narrative_slice or {}).get("mode") == "volume_rolling" and not any(
                   c.kind != "entity" and c.epistemic == "fact"
                   and c.materiality != "ordinary" for c in claims):
            warn("no_state_update", "本章无可核实的状态变化，仅保留正文、摘要及有证据的新卡")
        return LedgerProposal(tuple(claims), tuple(candidates), hard, warnings)
