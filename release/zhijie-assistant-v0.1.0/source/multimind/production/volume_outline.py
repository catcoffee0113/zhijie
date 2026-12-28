"""Fresh production volume-outline expansion in six-chapter segments."""
from __future__ import annotations

from .narrative import BookPlan, VolumePlan


def combine_volume_plan(plan: BookPlan, active_chapter: int | None = None) -> VolumePlan:
    """Return the active volume without imposing a universal chapter count.

    The earlier experiment used chapters 61-120 as one 60-chapter test range.
    That range is historical data. Production uses the volume boundary supplied
    by AuthorMind and the current BookPlan. Six-chapter segments are only an
    internal planning batch size.
    """
    if not plan.volumes:
        raise ValueError("no_volume_plan")
    volumes = sorted(plan.volumes, key=lambda x: x.start_chapter)
    if active_chapter is None:
        volume = volumes[0]
    else:
        volume = next((item for item in volumes
                       if item.start_chapter <= int(active_chapter) <= item.end_chapter), None)
        if volume is None:
            volume = next((item for item in volumes if item.start_chapter >= int(active_chapter)),
                          volumes[-1])
    return VolumePlan(
        volume_id=volume.volume_id, title=volume.title, purpose=volume.purpose,
        start_chapter=volume.start_chapter, end_chapter=volume.end_chapter,
        central_conflict=volume.central_conflict, turning_points=volume.turning_points,
        character_arcs=volume.character_arcs, chapters=(),
    )


def segment_ranges(volume: VolumePlan, width: int = 6) -> list[tuple[int, int]]:
    return [(n, min(n + width - 1, volume.end_chapter))
            for n in range(volume.start_chapter, volume.end_chapter + 1, width)]


def generate_volume_outline(*, client, plan, foundation, snapshot, world_payload, muse_rows,
                            output_dir, progress_path=None, active_chapter=None,
                            notify=lambda **kw: None):
    """Adapt the project ledger to the shared original expander, without altering the KB."""
    from outline_expand_qwen8b_64k import expand_volume
    volume = combine_volume_plan(plan, active_chapter)
    raw,growth=outline_inputs(snapshot,world_payload,foundation)
    if "original_actor_views" in world_payload:
        raw["original_actor_views"] = world_payload["original_actor_views"]
    return expand_volume(client=client, plan=BookPlan(plan.title, plan.world_rules, plan.ending, (volume,)),
                         world_raw=raw, foundation=dict(foundation, character_growth=growth),
                         muse_rows=muse_rows, output_dir=output_dir, progress_path=progress_path,
                         model="Qwen3.5-9B-Q4_K_M", notify=notify)


def outline_inputs(snapshot,world_payload,foundation):
    from outline_volume_qwen8b_64k import resolve_character_id
    cards = {str(k): dict(v, id=str(k)) for k,v in snapshot.entities.items()}
    raw = {"entity_cards": cards, "chapter": snapshot.head,
           "world_rules": foundation.get("world_rules", []),
           "boundary":world_payload.get("boundary", {}),
           "audience_profile":world_payload.get("audience_profile", {}),
           "later_volumes":world_payload.get("later_volumes", [])}
    for row in world_payload.get("characters", []):
        ident = row.get("id") or row.get("label")
        if ident:
            cards.setdefault(str(ident), dict(row, id=str(ident), kind="人物"))
    growth = list(foundation.get("character_growth", []))
    if not growth:
        growth = [{"character_id":key} for key,row in cards.items() if row.get("kind")=="人物"]
    for row in growth:
        name = str(row.get("character_id", "")).strip()
        if name and not resolve_character_id(raw, name):
            cards.setdefault(name, {"id":name, "label":name, "kind":"人物", "source":"planned"})
    timeline = world_payload.get("timeline", [])
    if timeline:
        last=timeline[-1]
        raw["boundary"] = {**raw["boundary"], "last_chapter":last.get("chapter"),
                           "summary":last.get("macro_summary") or last.get("summary",""),
                           "ending_state":last.get("ending_state") or last.get("terminal_state","")}
    raw["timeline"] = {"paragraph":"\n".join(
        f"第{x.get('chapter')}章 {x.get('macro_summary') or x.get('summary','')}" for x in timeline)[-15000:]}
    # Keep the terminal handoff separate from compressed history. The first
    # continuation chapter must begin from the last completed action and place.
    if timeline:
        last = timeline[-1]
        raw["previous_chapter_ending"] = {
            "chapter": last.get("chapter"),
            "ending_state": last.get("ending_state") or last.get("terminal_state") or "",
            "continuity_instruction": last.get("continuity_instruction") or
                "从上一章最后一个动作和位置直接续写，不得重开场景。",
            "open_threads": last.get("open_threads", ()),
        }
    events = [{"章":x.get("chapter"),"内容":e} for x in timeline for e in x.get("events", ())]
    states = [{"chapter":x.get("chapter"),"content":e} for x in timeline for e in x.get("state_changes", ())]
    raw["event_cards"] = dict(enumerate(events))
    raw["state_cards"] = dict(enumerate(states))
    raw["open_threads"] = [{"content":x} if isinstance(x,str) else x
                           for x in world_payload.get("open_threads", ())]
    return raw,growth
