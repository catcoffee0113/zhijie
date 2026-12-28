"""Compile a compact, read-only writer context from canonical state."""
from __future__ import annotations

from dataclasses import replace
import re
from typing import Any, Iterable, Mapping

from .style import scene_style
from .reading_support import handoff_state
from .contracts import (ActorAdvice, CanonicalStateSnapshot, ChapterPlan,
                        MuseProposal, WriterContext)


def _compact_value(value: Any, limit: int = 220) -> Any:
    """Keep a bounded display value while preserving the canonical KB intact."""
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit].rstrip() + "…"
    if isinstance(value, Mapping):
        return {str(k): _compact_value(v, limit // 2) for k, v in list(value.items())[:8]}
    if isinstance(value, (list, tuple)):
        return [_compact_value(v, limit // 2) for v in list(value)[:8]]
    return value


def _entity_row(ident: str, entity: Mapping[str, Any], *, max_components: int) -> dict[str, Any]:
    raw = entity.get("components", {})
    if not isinstance(raw, Mapping):
        raw = {}
    # KB components are immutable history. WriterContext needs a recent view,
    # while KnowledgeBase remains the complete source of truth.
    ordered = sorted(
        raw.items(),
        key=lambda item: (item[1].get("as_of", -1)
                          if isinstance(item[1], Mapping) else -1),
        reverse=True,
    )[:max_components]
    components = {}
    for key, item in ordered:
        if isinstance(item, Mapping):
            components[str(key)] = {
                "value": _compact_value(item.get("value")),
                **({"as_of": item["as_of"]} if "as_of" in item else {}),
            }
        else:
            components[str(key)] = _compact_value(item)
    return {
        "id": ident,
        "kind": entity.get("kind", ""),
        "label": entity.get("label", ident),
        "components": components,
    }


def _pending_row(item: Any) -> dict[str, Any]:
    if isinstance(item, Mapping):
        return dict(item)
    if isinstance(item, (list, tuple)) and len(item) >= 4:
        return {
            "subject": item[0], "key": item[1], "value": item[2],
            "kind": item[3], "end": item[4] if len(item) > 4 else False,
        }
    raise ValueError("invalid_pending_state")


def _character_profile(entity: Mapping[str, Any]) -> dict[str, Any]:
    """Expose committed character growth without inventing new facts.

    Growth is stored as ordinary versioned components in the canonical
    snapshot. This adapter keeps the stable card and the arc lifecycle
    explicit for ActorMind while preserving unknown application components.
    ``planned`` values are carried for planning only and are never promoted by
    this function.
    """
    ident = str(entity.get("id", ""))
    components = entity.get("components", {})
    if not isinstance(components, Mapping):
        components = {}
    values = {
        str(key): (item.get("value") if isinstance(item, Mapping) and "value" in item else item)
        for key, item in components.items()
    }
    arc = values.get("arc_state")
    if not isinstance(arc, Mapping):
        arc = {}
    # ``observed_deltas`` are proposal facts while a chapter is in flight.
    # Once the Binder and WorldEngine have committed the component, it is safe
    # for the next chapter to treat those same deltas as committed history.
    # Older checkpoints may only contain the observed field, so promote it at
    # the read boundary without mutating the canonical record.
    observed = arc.get("observed_deltas", ())
    committed = arc.get("committed_deltas", ())
    if not committed and observed:
        committed = observed
    return {
        "character_id": ident,
        # These fields let ActorMind carry a compact whole-life identity
        # packet across chapters when the source cards already provide one.
        "life_summary": values.get("life_summary", values.get("biography",
                         values.get("history", values.get("backstory", "")))),
        "life_events": values.get("life_events", values.get("major_events", ())),
        "actor_profile": values.get("actor_profile", {}),
        "stable_traits": values.get("stable_traits", values.get("traits", ())),
        "current_state": values.get("current_state", {}),
        "goal": values.get("goal", values.get("current_goal", "")),
        "fear": values.get("fear", ""),
        "relationships": values.get("relationships", {}),
        "arc": {
            "stage": arc.get("stage", values.get("arc_stage", "")),
            "target": arc.get("target", values.get("arc_target", "")),
            "planned_deltas": arc.get("planned_deltas", ()),
            "observed_deltas": observed,
            "committed_deltas": committed,
            "unresolved_tension": arc.get("unresolved_tension", ()),
            "growth_resolution": arc.get("growth_resolution", ()),
            "actor_profile": arc.get("actor_profile", {}),
        },
        "evidence_components": values,
    }


def compile_writer_context(snapshot: CanonicalStateSnapshot, *, chapter: int,
                           task: str, recent_text: str = "",
                           previous_chapter_text: str = "",
                           hard_rules: Iterable[str] = (),
                           plan: ChapterPlan | None = None,
                           muse_candidates: Iterable[MuseProposal] = (),
                           actor_advice: Iterable[ActorAdvice] = (),
                           selected_cast: Iterable[Mapping[str, Any]] = (),
                           narrative_slice: Mapping[str, Any] | None = None,
                           actor_id: str | None = None,
                           audience_profile: Mapping[str, Any] | None = None,
                           style_profile: Mapping[str, Any] | None = None) -> WriterContext:
    """Create the only state package that the writer should receive.

    The function keeps facts mutually exclusive. It does not copy a second
    mutable card store and it never accepts legacy ``人物卡`` or ``事件卡``
    dictionaries.
    """
    if not isinstance(snapshot, CanonicalStateSnapshot):
        raise TypeError("canonical_snapshot")
    all_entities = tuple(
        _entity_row(ident, row, max_components=8 if row.get("kind") == "人物" else 4)
        for ident, row in snapshot.entities.items()
        if isinstance(row, Mapping)
    )
    entities = tuple(
        item for item in all_entities
        if item.get("kind") == "人物"
        and (actor_id is None or str(item.get("id")) == actor_id)
    )
    profiles = tuple(_character_profile(item) for item in entities)
    relations = tuple(dict(row) for row in snapshot.relations)
    pending = tuple(_pending_row(item) for item in snapshot.pending)
    return WriterContext(
        chapter=chapter,
        task=task,
        recent_text=recent_text,
        previous_chapter_text=previous_chapter_text,
        active_characters=entities,
        current_relations=relations,
        open_threads=pending,
        hard_rules=tuple(str(x) for x in hard_rules),
        plan=plan,
        muse_candidates=tuple(muse_candidates),
        actor_advice=tuple(actor_advice),
        selected_cast=tuple(dict(x) for x in selected_cast),
        narrative_slice=dict(narrative_slice) if narrative_slice is not None else None,
        known_entities=all_entities,
        actor_id=actor_id,
        memories=tuple(dict(m) for m in snapshot.memories
                       if actor_id and m.get("observer") == actor_id),
        character_profiles=profiles,
        snapshot_branch=snapshot.branch,
        snapshot_head=snapshot.head,
        audience_profile=dict(audience_profile) if audience_profile is not None else None,
        style_profile=dict(style_profile) if style_profile is not None else None,
    )


def writer_payload(context: WriterContext) -> dict[str, Any]:
    """Return a JSON-ready payload with no duplicate legacy state fields."""
    return prompt_context(context, role="writer")


def _previous_prose(text: str) -> str:
    """Keep the whole chapter including any postscript, minus terminal markers."""
    return re.sub(r"(?:\s*(?:【本章完】|[（(]第[一二三四五六七八九十百零〇0-9]+卷\s*完[）)]))+\s*\Z",
                  "", text)


def chapter_tail(text: str) -> str:
    """Exact suffix, preferably starting at a paragraph or sentence boundary."""
    prose = _previous_prose(text).strip()
    if len(prose) <= 500:
        return prose
    tail = prose[-500:]
    for boundary in (r"\n+", r"[。！？!?][”」』]?"):
        for match in re.finditer(boundary, tail[:201]):
            candidate = tail[match.end():].lstrip()
            if len(candidate) >= 300:
                return candidate
    return tail


def volume_writer_context(context: WriterContext) -> WriterContext:
    """Keep the predecessor locally for echo checks. Only prompt_context sends text."""
    route = context.narrative_slice or {}
    if route.get("mode") != "volume_rolling":
        return context
    brief = {k: route[k] for k in ("mode", "chapter", "chapter_target", "volume_target",
             "volume_chapter_index", "is_volume_start", "open_threads", "book_foundation") if k in route}
    if "volume_target" in brief:
        brief["volume_target"] = {k:v for k,v in brief["volume_target"].items()
                                  if k in ("volume_id", "start_chapter", "end_chapter")}
    undisclosed_rules: set[str] = set()
    if "book_foundation" in brief:
        raw_bf = brief["book_foundation"] or {}
        undisclosed_rules = {str(r) for r in raw_bf.get("undisclosed_rules", ())}
        writer_overview = raw_bf.get("writer_world_overview", raw_bf.get("world_overview", ""))
        writer_rules = [r for r in raw_bf.get("world_rules", ()) if str(r) not in undisclosed_rules]
        brief["book_foundation"] = {}
        if "world_overview" in raw_bf or "writer_world_overview" in raw_bf:
            brief["book_foundation"]["world_overview"] = writer_overview
        if "world_rules" in raw_bf:
            brief["book_foundation"]["world_rules"] = writer_rules
    if "chapter_target" in brief:
        brief["chapter_target"] = {k:v for k,v in (brief["chapter_target"] or {}).items()
                                   if k in ("number","objective","required_events","route_constraints",
                                            "cast","pov_character","character_goals","scene_anchor")}
    history = list(route.get("compressed_history", ()))
    boundary = route.get("source_boundary") or {}
    latest = history[-1] if history else boundary
    if latest:
        brief["previous_outcome"] = {k:latest[k] for k in (
            "chapter","terminal_state","state_changes",
            "causal_consequences","open_threads","verified_identity","continuity_instruction")
            if latest.get(k)}
        ending = handoff_state(latest, context.previous_chapter_text)
        if ending:
            brief["previous_outcome"]["ending_state"] = ending
    elif "previous_outcome" in route:
        brief["previous_outcome"] = route["previous_outcome"]
    # Summaries belong in the timeline only. Recompiling the projected view
    # must preserve it even after compressed_history has been removed.
    summaries = [str(x.get("macro_summary") or x.get("summary")) for x in history
                 if x.get("macro_summary") or x.get("summary")]
    recent = "\n".join(summaries) or str(boundary.get("summary") or boundary.get("macro_summary") or context.recent_text)
    if not summaries and recent.strip() == context.previous_chapter_text.strip():
        recent = ""
    plan = context.plan
    if plan:
        if plan.outline_decision and "outline_cursor" in route and "end_chapter" in brief.get("volume_target", {}):
            from .narrative import outline_step
            cursor = route["outline_cursor"]
            end = cursor + brief["volume_target"]["end_chapter"] - context.chapter
            step = outline_step(plan.outline_decision, cursor, end)
            brief["volume_target"]["end_chapter"] += 1 - step["advance"]
        if plan.beats and "chapter_target" in brief:
            # The execution plan may have relocated the scene after a departure.
            # Keep the complete original assignment for the author and audit only.
            brief["chapter_target"] = {k:v for k,v in brief["chapter_target"].items()
                                       if k in ("number","pov_character","cast","route_constraints")}
            if plan.outline_decision:
                brief["chapter_target"]["number"] = context.chapter
                if plan.outline_decision.get("action", "follow") != "follow":
                    brief["chapter_target"].pop("cast", None)
                    brief["chapter_target"].pop("route_constraints", None)
        # The beats already describe the actions. Historical registration is not a writing instruction.
        plan = replace(plan, used_events=(), muse_options=tuple(x for x in plan.muse_options
                       if x.get("route_id")==plan.selected_route_id))
    filtered_hard_rules = (
        tuple(r for r in context.hard_rules if str(r) not in undisclosed_rules)
        if undisclosed_rules else context.hard_rules
    )
    return replace(context, previous_chapter_text=_previous_prose(context.previous_chapter_text or ""),
                   recent_text=recent, narrative_slice=brief,
                   hard_rules=filtered_hard_rules,
                   plan=plan, muse_candidates=tuple(m for m in context.muse_candidates
                   if plan and m.route_id==plan.selected_route_id))


def _story_route(value):
    """Old volume outlines and progress snapshots may still carry editorial hooks."""
    if isinstance(value, Mapping):
        return {k: _story_route(v) for k, v in value.items()
                if k not in ("ending_question", "recent_ending_question")}
    if isinstance(value, (tuple, list)):
        return [_story_route(item) for item in value]
    return value


_EDITORIAL_CUE = re.compile(
    r"结束本章|本章收尾|章末悬念|(?:留下|设置|制造|营造|保留)(?:一个|一点)?悬念|"
    r"让读者期待|引发读者|吸引读者|为(?:下[一个]?章|后续|下文).*?(?:铺垫|伏笔|埋下)")


def execution_plan_view(plan):
    """Project the current assignment without the author's notes on future chapters."""
    data = plan.to_dict()
    data.pop("outline_decision", None)
    data.pop("world_requests", None)
    return data


def _story_plan(plan):
    # Only project plan notes. Never trim prose, spoken lines or ledger entries.
    # Growth and arc accounting inform the author's choice of beats. Only the
    # resulting scene work goes to the prose model. Other roles keep the plan.
    for key in tuple(plan):
        if key not in ("objective", "beats", "character_goals", "hard_constraints",
                       "selected_route_id", "new_state_changes"):
            plan.pop(key)
    for beat in plan.get("beats", ()):
        for key in ("purpose", "consequence"):
            text = beat.get(key, "")
            if _EDITORIAL_CUE.search(text):
                clauses = re.split(r"(?<=[，。；])", text)
                kept = "".join(x for x in clauses if not _EDITORIAL_CUE.search(x)).rstrip("，；")
                if kept:
                    beat[key] = kept
                else:
                    beat.pop(key, None)


def prompt_context(context: WriterContext, *, role: str = "writer",
                   max_chars: int = 4000) -> dict[str, Any]:
    """Compile a role-specific bounded view for model prompts.

    The canonical snapshot remains complete for Binder and KnowledgeBase. A
    writer-facing prompt must not repeat every historical component, however.
    Entities are ranked by recent component timestamps and by occurrence in
    the recent prose. This keeps long novels inside the model context while
    preserving the full state outside the prompt.
    """
    if not isinstance(context, WriterContext):
        raise TypeError("writer_context")
    volume_mode = (context.narrative_slice or {}).get("mode") == "volume_rolling"
    if volume_mode and role == "writer":
        context = volume_writer_context(context)
    payload = context.to_dict()
    payload.pop("private_view", None)
    payload.pop("memories", None)
    if role == "actor" and context.actor_id:
        # Keep the latest stance even if newer reports have since arrived.
        memories = [row for row in context.memories if row.get("observer") == context.actor_id]
        stance = {}
        for row in memories:
            if row.get("mode") in {"相信","怀疑","待核","撤回"}:
                stance[row["subject"], row["key"]] = row
        def present(row):
            return {k:row[k] for k in ("subject","key","mode","value","speaker","learned")
                    if row.get(k) is not None}
        payload["memories"] = [present(m) for m in memories[-16:]]
        payload["stance"] = [present(m) for m in stance.values() if m["mode"] != "撤回"]
    if role != "author" and payload.get("plan"):
        payload["plan"].pop("outline_decision", None)
        payload["plan"].pop("world_requests", None)
    if volume_mode and role == "writer" and payload.get("plan"):
        _story_plan(payload["plan"])
        opening = context.plan.outline_decision.get("opening_action")
        if opening:
            payload["plan"]["opening_action"] = opening
    recent = str(payload.get("recent_text", ""))
    previous = str(payload.get("previous_chapter_text", ""))
    recent_limit = 1000 if role == "litmind" else 2200
    recent_tail = recent[-min(max_chars, recent_limit):]

    def recency(row):
        values = row.get("components", ()) if isinstance(row, Mapping) else ()
        stamps = []
        if isinstance(values, Mapping):
            for item in values.values():
                if isinstance(item, Mapping) and isinstance(item.get("as_of"), int):
                    stamps.append(item["as_of"])
        return max(stamps, default=-1)

    known = list(payload.get("known_entities", ()))
    people = [x for x in known if isinstance(x, Mapping) and x.get("kind") == "人物"]
    others = [x for x in known if x not in people]
    mentioned = lambda row: bool(str(row.get("label", "")) and
                                 str(row.get("label")) in recent_tail)
    # Keep recent mentions first, then the most recently updated cards. The
    # Binder receives its own compact ledger context and does not use this
    # prompt projection to resolve every historical alias.
    cast_ids = {str(x.get("character_id")) for x in context.selected_cast}
    people.sort(key=lambda x: (str(x.get("id")) in cast_ids, mentioned(x), recency(x)), reverse=True)
    others.sort(key=lambda x: (mentioned(x), recency(x)), reverse=True)
    selected = people[:4] + others[:2]
    # Character-local ActorMind calls must always contain the requested
    # character, even when that card is old and absent from the recency slice.
    if role == "actor" and context.actor_id:
        target = next((x for x in people
                       if str(x.get("id")) == str(context.actor_id)), None)
        if target is None:
            target = next((x for x in context.active_characters
                           if str(x.get("id")) == str(context.actor_id)), None)
        if isinstance(target, Mapping):
            selected = [target] + [x for x in selected
                                   if str(x.get("id")) != str(context.actor_id)]
    selected_ids = {str(x.get("id")) for x in selected if isinstance(x, Mapping)}

    def slim_card(row):
        if not isinstance(row, Mapping):
            return row
        raw = row.get("components", {})
        compact = {}
        if isinstance(raw, Mapping):
            items = list(raw.items())
            items.sort(key=lambda item: (
                item[1].get("as_of", -1) if isinstance(item[1], Mapping) else -1),
                reverse=True)
            for key, item in items[:1]:
                value = item.get("value") if isinstance(item, Mapping) and "value" in item else item
                if isinstance(value, Mapping):
                    value = {str(k): _compact_value(v, 70)
                             for k, v in list(value.items())[:5]}
                else:
                    value = _compact_value(value, 140)
                compact[str(key)] = {"value": value}
        return {"id": row.get("id"), "kind": row.get("kind"),
                "label": row.get("label", row.get("id")),
                "components": compact}

    payload["known_entities"] = [slim_card(x) for x in selected]
    payload["active_characters"] = [
        x for x in payload.get("active_characters", ())
        if not isinstance(x, Mapping) or str(x.get("id")) in selected_ids
    ][:12]
    profiles = [
        x for x in payload.get("character_profiles", ())
        if not isinstance(x, Mapping) or str(x.get("character_id")) in selected_ids
    ][:12]
    if role == "actor" and context.actor_id:
        profile = next((x for x in payload.get("character_profiles", ())
                        if isinstance(x, Mapping) and
                        str(x.get("character_id")) == str(context.actor_id)), None)
        if isinstance(profile, Mapping) and not any(
                str(x.get("character_id")) == str(context.actor_id)
                for x in profiles if isinstance(x, Mapping)):
            profiles.insert(0, profile)
    compact_profiles = []
    for item in profiles[:12]:
        if not isinstance(item, Mapping):
            compact_profiles.append(item)
            continue
        compact_profiles.append({
            "character_id": item.get("character_id"),
            "life_summary": _compact_value(item.get("life_summary", ""), 700),
            "life_events": _compact_value(item.get("life_events", ()), 420),
            "stable_traits": _compact_value(item.get("stable_traits", ()), 420),
            "current_state": _compact_value(item.get("current_state", {}), 420),
            "goal": _compact_value(item.get("goal", ""), 260),
            "fear": _compact_value(item.get("fear", ""), 260),
            "relationships": _compact_value(item.get("relationships", {}), 500),
            "arc": _compact_value(item.get("arc", {}), 800),
            "actor_profile": _compact_value(item.get("actor_profile", {}), 700),
        })
    payload["character_profiles"] = compact_profiles
    payload["current_relations"] = list(payload.get("current_relations", ()))[:24]
    payload["open_threads"] = list(payload.get("open_threads", ()))[:24]
    # ActorMind may be queried once per visible character. Author and Writer
    # need the strongest handoff packets, not an unbounded concatenation of
    # every minor character's proposal.
    # The coordinator bounds ActorMind fan-out to eight. Do not silently
    # discard half of that handoff before AuthorMind and WriterMind see it.
    payload["actor_advice"] = list(payload.get("actor_advice", ()))[:8]
    payload["selected_cast"] = list(payload.get("selected_cast", ()))[:8]
    if isinstance(payload.get("narrative_slice"), Mapping):
        # Route plans are constraints, not a second full world database.
        route = dict(payload["narrative_slice"])
        if role != "author":
            route.pop("outline_preview", None)
            route.pop("last_outline_decision", None)
            route.pop("previous_intent", None)
            for v4_key in ("allow_world_requests", "relevant_triggers", "author_world_notes",
                           "pending_world_requests", "staged_entities"):
                route.pop(v4_key, None)
            if isinstance(route.get("book_foundation"), Mapping):
                bf = dict(route["book_foundation"])
                undisclosed = {str(r) for r in bf.pop("undisclosed_rules", ())}
                writer_ov = bf.pop("writer_world_overview", None)
                bf.pop("author_world_notes", None)
                bf.pop("staged_entities", None)
                if role == "muse" and writer_ov is not None:
                    # No planning-only cast, hidden cards, private memories or rules.
                    bf = {"world_overview": writer_ov, "world_rules": bf.get("world_rules", [])}
                if role == "writer" and writer_ov is not None:
                    bf["world_overview"] = writer_ov
                if undisclosed and "world_rules" in bf:
                    bf["world_rules"] = [r for r in bf["world_rules"] if str(r) not in undisclosed]
                if undisclosed and payload.get("hard_rules"):
                    payload["hard_rules"] = [r for r in payload["hard_rules"] if str(r) not in undisclosed]
                route["book_foundation"] = bf
            if volume_mode and "completed_chapters" in route:
                # Older saves include intended progress alongside observed events.
                route["completed_chapters"] = [
                    {k:row[k] for k in ("chapter", "used_events", "new_state_changes") if k in row}
                    for row in route["completed_chapters"] if isinstance(row, Mapping)]
        if isinstance(route.get("audience_profile"), Mapping):
            route["audience_profile"] = {k: v for k,v in route["audience_profile"].items()
                                         if not k.startswith("_")}
        for key, limit in (("world_rules", 24), ("turning_points", 12),
                           ("completed_chapters", 8), ("compressed_history", 6)):
            if key in route:
                route[key] = list(route.get(key, ())) [-limit:]
        registry = route.get("repetition_registry")
        if isinstance(registry, Mapping):
            route["repetition_registry"] = {
                "used_events": list(registry.get("used_events", ())) [-50:],
                "used_state_changes": list(registry.get("used_state_changes", ())) [-50:],
            }
        if volume_mode and role != "writer" and route.get("compressed_history"):
            # Old runs sometimes stored the full last paragraph as ending_state.
            route["compressed_history"] = [
                dict(row, ending_state=handoff_state(row, previous if row.get("chapter")==context.chapter-1 else ""))
                for row in route["compressed_history"] if isinstance(row, Mapping)]
        if volume_mode and role == "author":
            # Historical observations have different names from fields in the output schema.
            ledger = route.pop("repetition_registry", {})
            route["already_happened"] = {"events":ledger.get("used_events", []),
                                         "state_changes":ledger.get("used_state_changes", [])}
            route.pop("completed_chapters", None)
            route.pop("last_commit", None)
        if volume_mode and role in ("author", "actor", "writer", "muse"):
            route = _story_route(route)
        payload["narrative_slice"] = route
    if isinstance(payload.get("audience_profile"), Mapping):
        profile = dict(payload["audience_profile"])
        profile.pop("_phrasing", None)
        if volume_mode and role == "writer":
            # Reader questions inform planning. The writer still gets reader
            # preferences, emotional feedback, and actual unresolved threads.
            profile.pop("open_questions", None)
        for key in ("current_expectations", "preferred_focus", "avoid_repetition"):
            value = profile.get(key)
            if isinstance(value, (list, tuple)):
                profile[key] = list(value)[:8]
        payload["audience_profile"] = profile
    # The style packet is a prose aid. In particular MuseMind should not
    # mistake a sample work's proper nouns or mechanics for world rules.
    if role == "writer" and isinstance(payload.get("style_profile"), Mapping):
        target = (payload.get("narrative_slice") or {}).get("chapter_target", {})
        scene = str(target)
        if context.plan:
            scene += context.plan.objective
        if volume_mode and payload["style_profile"].get("closing"):
            plan = payload.get("plan") or {}
            scene = str(target) + str(plan.get("objective", "")) + str(plan.get("beats", ()))
        payload["style_profile"] = scene_style(payload["style_profile"], scene, chapter=context.chapter)
    else:
        payload.pop("style_profile", None)
    if role == "litmind":
        # QwenWorldReasoner receives the ChapterPlan as a separate argument.
        # Do not duplicate the full plan and handoff packets in its world
        # snapshot, which would consume the output budget before verification.
        payload["plan"] = None
        payload["muse_candidates"] = []
        payload["actor_advice"] = []
    payload["recent_text"] = recent if volume_mode and role == "writer" else recent_tail
    if volume_mode and role == "writer":
        # The approved actions live in the beats. Do not pass the actor's
        # alternative plot or speculative life arc as a second assignment.
        decisions = {row.get("character_id"):row.get("decision")
                     for row in (context.plan.actor_decisions if context.plan else ())}
        for row in payload["actor_advice"]:
            decision = decisions.get(row.get("character_id"))
            for key in tuple(row):
                if key not in ("character_id","knows","fear","constraint","goal","proposed_action"):
                    row.pop(key)
            if decision in ("decline", "adapt"):
                row.pop("proposed_action", None)
                if decision == "decline":
                    row.pop("goal", None)
        for profile in payload["character_profiles"]:
            if isinstance(profile, dict):
                profile.pop("arc", None)
        for row in payload["muse_candidates"]:
            for key in tuple(row):
                if key not in ("route_id", "premise"):
                    row.pop(key)
        # This excerpt is already published prose, including any final dialogue.
        payload["previous_chapter_text"] = chapter_tail(previous)
    elif role == "writer" or (volume_mode and role == "author"):
        payload["previous_chapter_text"] = previous
    elif role == "litmind":
        payload["previous_chapter_text"] = previous[-4000:]
    else:
        payload["previous_chapter_text"] = previous[-8000:]

    # Unselected Muse routes are audit material, not Writer instructions.
    # AuthorMind still receives all candidates, while WriterMind sees only the
    # route selected in the final plan.
    if role == "writer":
        selected_route = ""
        plan_payload = payload.get("plan")
        if isinstance(plan_payload, Mapping):
            selected_route = str(plan_payload.get("selected_route_id", ""))
            options = plan_payload.get("muse_options", ())
            if isinstance(options, (list, tuple)) and selected_route:
                plan_payload = dict(plan_payload)
                plan_payload["muse_options"] = [
                    item for item in options
                    if isinstance(item, Mapping) and
                    str(item.get("route_id", "")) == selected_route
                ]
                payload["plan"] = plan_payload
        candidates = payload.get("muse_candidates", ())
        if isinstance(candidates, (list, tuple)) and selected_route:
            payload["muse_candidates"] = [
                item for item in candidates
                if isinstance(item, Mapping) and
                str(item.get("route_id", "")) == selected_route
            ]

    # Keep a hard character budget as a final guard. The normal JSON packing
    # adds a small amount of punctuation, so trim recent prose first and leave
    # structured state intact.
    import json
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(encoded) > max_chars * 3 and not (volume_mode and role == "writer"):
        payload["recent_text"] = recent_tail[-max_chars // 2:]
    if role == "actor" and context.private_view:
        # The actor never sees global summaries, raw prose or other roles' suggestions.
        # The generic prose selector drops all but two non-character cards.
        # Rank only the actor's authorized observations and retain their fields.
        focus = {row.get("subject") for row in context.memories}
        pool = [row for row in context.known_entities if row.get("id") != context.actor_id]
        pool.sort(key=lambda row:(row.get("id") in focus, recency(row), bool(row.get("components"))),
                  reverse=True)
        payload["known_entities"] = pool[:12]
        allowed = ("actor_id", "chapter", "task", "known_entities", "active_characters",
                   "current_relations", "character_profiles", "memories", "stance")
        return {key:payload[key] for key in allowed if key in payload}
    return payload
