"""Strict JSON schemas for Genesis V4 incremental discussion, compilation and deltas.

All schemas routed through ``Genesis._ask`` conform strictly to ``studio._check``:
only ``object``, ``array``, ``string`` (non-empty) and ``integer`` (bounded) are
used, and every ``object`` requires an exact key set match. Optional items are
modeled via ``minItems=0`` arrays.
"""
from __future__ import annotations

from .studio import _array, choices, obj, short
from .objects import OPS


# ---------------------------------------------------------------------------
# M1: Per-issue incremental genesis discussion schemas
# ---------------------------------------------------------------------------

ISSUE_MUSE_SCHEMA = obj(
    options=_array(
        obj(
            option_id=short(48),
            kind=choices("exclusive_route", "compatible_detail"),
            premise=short(280),
            conditions=short(220),
            cost=short(220),
            observable_sign=short(240),
            without_protagonists=short(260),
        ),
        2,
        4,
    )
)

ISSUE_ACTOR_SCHEMA = obj(
    perspectives=_array(
        obj(
            ref_id=short(48),
            party=short(80),
            livelihood_or_stake=short(220),
            likely_action=short(240),
            loophole_or_counterexample=short(260),
            loss_borne=short(220),
        ),
        2,
        4,
    )
)

ISSUE_READER_SCHEMA = obj(
    feedback=obj(
        ref_id=short(48),
        desired_scene=short(260),
        manual_risk=short(240),
        missing_for_choice=short(260),
    )
)

CHANGE_SCOPES = (
    "world_overview",
    "world_rules",
    "world_foundation",
    "world_axes",
    "core_mechanisms",
    "resource_system",
    "institutions",
    "world_conflicts",
    "protagonist_links",
    "character_growth",
    "final_goal",
    "main_conflict",
    "foreshadowing",
    "tag_directions",
    "initial_volumes",
    "opening_region",
    "starting_humanities",
    "initial_cast",
    "reveal_plan",
    "local_constraint",
)

DECISION_CHANGE_ITEM = obj(
    change_id=short(64),
    scope=choices(*CHANGE_SCOPES),
    target_key=short(80),
    summary=short(360),
    details=_array(obj(k=short(64), v=short(360)), 0, 10),
    source_refs=_array(short(64), 1, 8),
)

BLOCKING_QUESTION_ITEM = obj(
    question_id=short(64),
    question=short(260),
    target_object=short(80),
    conflict_condition=short(180),
    decision_needed=short(180),
    urgency=choices(
        "foundation_blocker",
        "opening_blocker",
        "scene_detail",
        "distant_future",
    ),
    needed_for=short(180),
    trigger_condition=short(220),
)

DEFERRED_TOPIC_ITEM = obj(
    topic_id=short(64),
    topic=short(240),
    trigger_condition=short(240),
    needed_for=short(180),
)

AUTHOR_DECISION_SCHEMA = obj(
    accepted_refs=_array(short(64), 1, 8),
    rejected_notes=_array(obj(ref_id=short(64), reason=short(220)), 0, 6),
    response_to=_array(short(64), 1, 8),
    rationale=short(360),
    changes=_array(DECISION_CHANGE_ITEM, 1, 12),
    consequences=_array(short(260), 1, 6),
    blocking_questions=_array(BLOCKING_QUESTION_ITEM, 0, 5),
    deferred=_array(DEFERRED_TOPIC_ITEM, 0, 6),
    resolved_ids=_array(short(64), 0, 8),
)


# ---------------------------------------------------------------------------
# M2: Pre-adoption 3-packet Binder compilation schemas
# ---------------------------------------------------------------------------

ATTR_PAIR = obj(name=short(48), value=short(120))

METHOD_STEP_SCHEMA = obj(
    op=choices(*OPS),
    side=choices("self", "target"),
    field=short(48),
    value=short(120),
)

COMPILER_TYPES_METHODS_SCHEMA = obj(
    types=_array(
        obj(
            name=short(48),
            base=short(48),
            attributes=_array(ATTR_PAIR, 0, 12),
            source_ref=short(64),
        ),
        0,
        10,
    ),
    methods=_array(
        obj(
            owner=short(48),
            name=short(48),
            target=short(48),
            scope=choices("local", "remote"),
            steps=_array(METHOD_STEP_SCHEMA, 1, 8),
            source_ref=short(64),
        ),
        0,
        10,
    ),
    text_rules=_array(
        obj(
            rule_id=short(64),
            content=short(260),
            reason=short(180),
            source_ref=short(64),
        ),
        0,
        12,
    ),
)

COMPILER_INSTANCES_RELATIONS_SCHEMA = obj(
    entities=_array(
        obj(
            id=short(48),
            label=short(80),
            kind=choices("人物", "地点", "事物"),
            class_name=short(48),
            description=short(220),
            attributes=_array(ATTR_PAIR, 0, 12),
            source_ref=short(64),
        ),
        1,
        24,
    ),
    relations=_array(
        obj(
            subject=short(48),
            predicate=short(48),
            object=short(48),
            source_ref=short(64),
        ),
        0,
        32,
    ),
    needs=_array(
        obj(
            consumer=short(48),
            sources=_array(short(48), 1, 8),
            delay_days=dict(type="integer", minimum=0, maximum=365000),
            source_ref=short(64),
        ),
        0,
        12,
    ),
)

COMPILER_EPISTEMIC_SCHEMA = obj(
    entity_visibility=_array(
        obj(
            entity_id=short(48),
            audience=_array(short(48), 1, 12),
        ),
        0,
        24,
    ),
    component_audience=_array(
        obj(
            entity_id=short(48),
            field=short(48),
            audience=_array(short(48), 1, 12),
        ),
        0,
        32,
    ),
    relation_visibility=_array(
        obj(
            subject=short(48),
            predicate=short(48),
            object=short(48),
            audience=_array(short(48), 1, 12),
        ),
        0,
        32,
    ),
    initial_memories=_array(
        obj(
            observer=short(48),
            mode=choices("亲历", "相信", "听闻", "怀疑", "推测", "意图", "待核"),
            subject=short(48),
            key=short(48),
            value=short(160),
            source_ref=short(64),
        ),
        0,
        20,
    ),
)


# ---------------------------------------------------------------------------
# M3: Author-initiated world deepening & WorldDelta whitelist schemas
# ---------------------------------------------------------------------------

PLAN_WORLD_REQUEST_ITEM = obj(
    trigger_id=short(64),
    target_chapter=dict(type="integer", minimum=1, maximum=100000),
    target_outline_id=short(64),
    question=short(260),
    required_for=short(220),
    references=_array(short(64), 0, 8),
    fallback=short(220),
)

WORLD_DELTA_SCHEMA = obj(
    resolved_trigger_id=short(64),
    rationale=short(320),
    added_sub_rules=_array(
        obj(
            rule_id=short(64),
            content=short(240),
            disclosure=choices("public", "author_only", "on_contact"),
        ),
        0,
        8,
    ),
    new_classes=_array(
        obj(
            name=short(48),
            base=short(48),
            attributes=_array(ATTR_PAIR, 0, 10),
        ),
        0,
        6,
    ),
    new_cards=_array(
        obj(
            id=short(48),
            label=short(80),
            kind=choices("人物", "地点", "事物"),
            class_name=short(48),
            description=short(220),
            attributes=_array(ATTR_PAIR, 0, 10),
        ),
        0,
        8,
    ),
    new_relations=_array(
        obj(
            subject=short(48),
            predicate=short(48),
            object=short(48),
        ),
        0,
        12,
    ),
    new_methods=_array(
        obj(
            owner=short(48),
            name=short(48),
            target=short(48),
            scope=choices("local", "remote"),
            steps=_array(METHOD_STEP_SCHEMA, 1, 8),
        ),
        0,
        6,
    ),
    needs=_array(
        obj(
            consumer=short(48),
            sources=_array(short(48), 1, 8),
            delay_days=dict(type="integer", minimum=0, maximum=365000),
        ),
        0,
        6,
    ),
    visibility=_array(
        obj(
            target_id=short(48),
            field=short(48),
            audience=_array(short(48), 0, 12),
            disclosure=choices("public", "author_only", "on_contact"),
        ),
        0,
        16,
    ),
    future_outline_patches=_array(
        obj(
            target_outline_id=short(64),
            number=dict(type="integer", minimum=1, maximum=100000),
            objective=short(260),
            required_events=_array(short(180), 0, 6),
            route_constraints=_array(short(180), 0, 6),
            requires_fact=short(160),
            fallback_objective=short(220),
        ),
        0,
        6,
    ),
)

IMMEDIATE_BEAT_SCHEMA = obj(
    id=short(24),
    purpose=short(120),
    trigger=short(120),
    action=short(160),
    obstacle=short(120),
    constraint=short(120),
    consequence=short(160),
)

IMMEDIATE_WORLD_DELTA_SCHEMA = obj(
    world_delta=WORLD_DELTA_SCHEMA,
    updated_objective=short(220),
    updated_hard_constraints=_array(short(160), 0, 8),
    updated_beats=_array(IMMEDIATE_BEAT_SCHEMA, 5, 8),
    updated_new_state_changes=_array(short(220), 1, 8),
    updated_planned_events=_array(short(220), 1, 8),
)


__all__ = [
    "ISSUE_MUSE_SCHEMA",
    "ISSUE_ACTOR_SCHEMA",
    "ISSUE_READER_SCHEMA",
    "CHANGE_SCOPES",
    "AUTHOR_DECISION_SCHEMA",
    "COMPILER_TYPES_METHODS_SCHEMA",
    "COMPILER_INSTANCES_RELATIONS_SCHEMA",
    "COMPILER_EPISTEMIC_SCHEMA",
    "PLAN_WORLD_REQUEST_ITEM",
    "WORLD_DELTA_SCHEMA",
    "IMMEDIATE_BEAT_SCHEMA",
    "IMMEDIATE_WORLD_DELTA_SCHEMA",
]
