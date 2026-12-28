"""Expand a high-level volume route into exact chapter-by-chapter plans."""
from __future__ import annotations

import json
from collections import Counter
import re
from pathlib import Path

from multimind.production.narrative import BookPlan, NarrativePlanStore, PlannedChapter, VolumePlan
from multimind.production.qwen import QwenProductionClient
from multimind.production.context import compile_writer_context
from multimind.production.contracts import CanonicalStateSnapshot
from multimind.long205.runtime import configuration, workers
from multimind import require
from multimind.reading198 import obj
from multimind.long205.reading import short


ROOT = Path(__file__).resolve().parent
BASE = ROOT / "storage" / "multimind" / "outline_stage_test"
OUT = ROOT / "storage" / "multimind" / "outline_expand_test"
PLAN_PATH = BASE / "book_plan.json"
WORLD_PATH = ROOT / "storage" / "multimind" / "reading_state_test" / "continuity_adapter" / "engine_input.json"

CHAPTER_SCHEMA = obj(
    number=dict(type="integer", minimum=1),
    objective=short(120),
    required_events=dict(type="array", minItems=1, maxItems=2, items=short(140)),
    route_constraints=dict(type="array", minItems=1, maxItems=2, items=short(120)),
    cast=dict(type="array", minItems=1, maxItems=6, items=obj(
        character_id=short(100), role=short(80), action=short(180))),
    pov_character=short(100),
    character_goals=dict(type="array", maxItems=6, items=dict(type="object")),
    relationship_changes=dict(type="array", maxItems=4, items=short(160)),
    scene_anchor=short(100),
)
EXPANSION_SCHEMA = obj(
    volume_id=short(40),
    start_chapter=dict(type="integer", minimum=1),
    end_chapter=dict(type="integer", minimum=1),
    chapters=dict(type="array", minItems=6, maxItems=8, items=CHAPTER_SCHEMA),
)


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _compact_world(world):
    entities = [{"id": row.get("id"), "label": row.get("label"),
                 "aliases": row.get("aliases", ())}
                for row in list(world.get("entity_cards", {}).values())]
    events = [{"chapter": row.get("章"), "content": row.get("内容")}
              for row in list(world.get("event_cards", {}).values())[-18:]
              if isinstance(row, dict)]
    states = [{"chapter": row.get("chapter"), "content": row.get("content")}
              for row in list(world.get("state_cards", {}).values())[-12:]
              if isinstance(row, dict)]
    return {"entities": entities, "events": events, "states": states,
            "rules": world.get("world_rules", []),
            "threads": world.get("open_threads", []),
            "timeline": world.get("timeline", {}).get("paragraph", "")}


def _parse_rows(raw, start, end):
    rows = raw.get("chapters", ()) if isinstance(raw, dict) else ()
    parsed = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            number = int(row.get("number"))
        except (TypeError, ValueError):
            continue
        parsed.append(PlannedChapter(
            number=number,
            objective=str(row.get("objective", "推进当前分卷主线")),
            required_events=row.get("required_events", ()),
            route_constraints=row.get("route_constraints", ()),
            ending_question=str(row.get("ending_question", "")),
            cast=row.get("cast", row.get("characters", ())),
            pov_character=str(row.get("pov_character", row.get("pov", ""))),
            character_goals=row.get("character_goals", row.get("goals", ())),
            relationship_changes=row.get("relationship_changes", row.get("relationships", ())),
            scene_anchor=str(row.get("scene_anchor", row.get("scene", ""))),
        ))
    numbers = [row.number for row in parsed]
    expected = list(range(start, end + 1))
    require(numbers == expected, f"chapter_coverage_{start}_{end}")
    return tuple(parsed)


TERMINAL_TERMS = ("最终", "成功揭露", "真相公之于众", "彻底解决", "受到惩罚", "新的开始")

PHASES = (
    ("承接", "承接实际前文并建立本卷冲突", ("最终对抗", "彻底解决")),
    ("发展", "展开本卷冲突与人物行动", ("最终对抗", "彻底解决")),
    ("转折", "改变行动条件与关系", ("彻底解决",)),
    ("推进", "让行动产生代价并推进卷目标", ()),
    ("收束", "处理本卷后果，按本卷目标收束", ()),
)


def _phase_for(start, volume_start, volume_end):
    index = min(4, max(0, ((start - volume_start) * 5) // max(1, volume_end - volume_start + 1)))
    title, purpose, forbidden = PHASES[index]
    return {"index": index + 1, "title": title, "purpose": purpose, "forbidden": forbidden}


def _motif(value):
    value = re.sub(r"再次|进一步|秘密|最终|成功|共同|逐渐|开始|被", "", str(value))
    return re.sub(r"[，。！？、；：‘’“”\s]", "", value)


def _quality_issues(rows, start, end, volume_start, volume_end, previous=()):
    issues = []
    objectives = [row.objective.strip() for row in rows]
    events = [event.strip() for row in rows for event in row.required_events]
    if len(set(objectives)) != len(objectives):
        issues.append("本段存在重复章节目标")
    if len(set(events)) < len(events) * .75:
        issues.append("本段事件重复率超过25%")
    if any(not row.cast or not row.pov_character for row in rows):
        issues.append("存在缺少登场人物或主视角的章节")
    phase = _phase_for(start, volume_start, volume_end)
    forbidden_terms = phase["forbidden"] if end < volume_end else ()
    if forbidden_terms:
        early = [row.number for row in rows if any(
            term in row.objective or any(term in event for event in row.required_events)
            for term in forbidden_terms)]
        if early:
            issues.append("违反阶段禁用事件:" + ",".join(map(str, early)))
    prior_events = {str(event).strip() for row in previous for event in row.get("required_events", ())}
    overlap = sorted(prior_events & set(events))
    if overlap:
        issues.append("重复上一分段事件:" + "；".join(overlap[:3]))
    previous_motifs = {_motif(row.get("objective", "")) for row in previous}
    repeated_motifs = [row.number for row in rows if _motif(row.objective) in previous_motifs]
    if repeated_motifs:
        issues.append("跨分段目标语义重复:" + ",".join(map(str, repeated_motifs)))
    return issues


def _prompt(plan, world, volume, start, end, previous, actor_advice):
    prior = previous[-2:] if previous else []
    phase = _phase_for(end, volume.start_chapter, volume.end_chapter)
    return json.dumps({
        "任务": "把一段高层分卷路线展开为逐章写作计划",
        "作品": plan.title,
        "当前分卷": {
            "volume_id": volume.volume_id,
            "title": volume.title,
            "purpose": volume.purpose,
            "central_conflict": volume.central_conflict,
            "turning_points": [] if world.get("planned_handoff") else list(volume.turning_points),
            "character_arcs": list(volume.character_arcs),
        },
        "世界上下文": world,
        "规划范围": {"start": start, "end": end, "count": end - start + 1},
        "当前剧情阶段": phase,
        "上一段交接": prior,
        "ActorMind人物行动建议": actor_advice,
        "强制要求": [
            f"chapters必须逐项覆盖第{start}章到第{end}章，共{end-start+1}项",
            "number必须严格连续，不能跳号，不能只输出转折点",
            "每章只写一个objective、1至2个required_events、1至2个route_constraints",
            "规划人物的行动及后果即可。困难可以当章解决，也可以自然延续。收笔位置和写法留给主笔，勿指定结尾句或预告。",
            "每章必须填写cast、pov_character、character_goals、relationship_changes和scene_anchor",
            "cast只列本章实际登场人物，不能把整部作品人物表复制到每章",
            "人物行动必须吸收ActorMind建议，但AuthorMind可以根据剧情因果调整",
            "事件必须推动主线或人物关系，禁止连续章节重复同一对话或同一发现",
            "必须遵守当前剧情阶段，禁止使用阶段禁用事件或终局表达",
            "每章至少产生一个前章没有的具体后果，后果必须改变人物关系、线索状态或行动条件",
            "同一人物的再次对话必须带来新信息或新关系变化，不能只改写‘秘密对话’四个字",
            "不得提前完成分卷终局，必须保留后续章节的推进空间",
            "只输出严格JSON，不输出解释和正文",
        ],
    }, ensure_ascii=False, separators=(",", ":"))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    plan = BookPlan.from_dict(_load(PLAN_PATH))
    world = _compact_world(_load(WORLD_PATH))
    snapshot = CanonicalStateSnapshot.from_packet({
        "entities": _load(WORLD_PATH)["entity_cards"], "relations": [],
        "memories": [], "pending": _load(WORLD_PATH)["open_threads"],
    }, branch="abstract-reading", head=int(_load(WORLD_PATH)["chapter"]))
    actor_context = compile_writer_context(
        snapshot, chapter=int(_load(WORLD_PATH)["chapter"]) + 1,
        task="为分卷大纲提供人物行动条件", recent_text=world["timeline"],
        hard_rules=tuple(row["content"] for row in world["rules"]),
    )
    require(plan.volumes, "no_volume")
    volume = plan.volumes[0]
    ranges = []
    start = volume.start_chapter
    while start <= volume.end_chapter:
        end = min(start + 5, volume.end_chapter)
        ranges.append((start, end))
        start = end + 1
    existing = {}
    progress = OUT / "progress.jsonl"
    if progress.exists():
        for line in progress.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                existing[(row["start"], row["end"])] = row
    all_rows = []
    trace = []
    spec = configuration(layers=28, context=16384, baseline_4b=False)
    with workers(OUT / "runtime", spec, offline=False) as roles:
        client = QwenProductionClient(roles, prefix="outline-expand.v2")
        previous = []
        with progress.open("a", encoding="utf-8") as handle:
            for start, end in ranges:
                cached = existing.get((start, end))
                if (cached and cached.get("valid") and
                        all(all(key in item for key in
                                ("cast", "pov_character", "character_goals", "relationship_changes"))
                            for item in cached.get("chapters", ()) ) and
                        not _quality_issues(
                            tuple(PlannedChapter(**item) for item in cached["chapters"]),
                            start, end, volume.start_chapter, volume.end_chapter, previous)):
                    rows = tuple(PlannedChapter(**item) for item in cached["chapters"])
                else:
                    actor_rows = [item.to_dict() if hasattr(item, "to_dict") else dict(item)
                                  for item in client.actor(actor_context)]
                    prompt = _prompt(plan, world, volume, start, end, previous, actor_rows)
                    raw = client._ask("author", f"outline-expand.v2.{start}-{end}",
                                      "你是AuthorMind。\n" + prompt,
                                      EXPANSION_SCHEMA, 2200)
                    try:
                        rows = _parse_rows(raw, start, end)
                        issues = _quality_issues(rows, start, end, volume.start_chapter,
                                                 volume.end_chapter, previous)
                        if issues:
                            raise ValueError(";".join(issues))
                    except Exception:
                        repair = client._ask(
                            "author", f"outline-expand.v2.{start}-{end}.repair",
                            "上一版大纲没有通过质量门。请重写，消除重复事件、提前终局和人物字段缺失。"
                            "只输出严格JSON，必须连续输出"+
                            f"第{start}到第{end}章共{end-start+1}项，每项字段完整。\n" + prompt,
                            EXPANSION_SCHEMA, 2200)
                        rows = _parse_rows(repair, start, end)
                        issues = _quality_issues(rows, start, end, volume.start_chapter,
                                                 volume.end_chapter, previous)
                        require(not issues, "outline_quality_gate:" + ";".join(issues))
                    row = {"start": start, "end": end, "valid": True,
                           "chapters": [item.to_dict() for item in rows]}
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    handle.flush()
                all_rows.extend(rows)
                # Keep the complete prior outline for global repetition checks.
                # _prompt() still exposes only the last two rows as a compact
                # handoff, so this does not inflate the AuthorMind request.
                previous.extend(item.to_dict() for item in rows)
                print(f"expanded={start}-{end} chapters={len(rows)}", flush=True)
        trace = list(client.role_trace)
    all_rows = tuple(sorted(all_rows, key=lambda item: item.number))
    require([item.number for item in all_rows] == list(range(volume.start_chapter, volume.end_chapter + 1)),
            "merged_chapter_coverage")
    merged_volume = VolumePlan(
        volume_id=volume.volume_id, title=volume.title, purpose=volume.purpose,
        start_chapter=volume.start_chapter, end_chapter=volume.end_chapter,
        central_conflict=volume.central_conflict,
        turning_points=volume.turning_points, character_arcs=volume.character_arcs,
        chapters=all_rows)
    merged_plan = BookPlan(plan.title, plan.world_rules, plan.ending, (merged_volume,))
    NarrativePlanStore(OUT / "book_plan_expanded.json", merged_plan).save()
    objectives = [item.objective for item in all_rows]
    events = [event for item in all_rows for event in item.required_events]
    duplicate_objectives = [item for item, count in Counter(objectives).items() if count > 1]
    duplicate_events = [item for item, count in Counter(events).items() if count > 1]
    terminal_terms = ("成功", "揭露", "公之于众", "最终胜利", "惩罚")
    early_terminal = [item.number for item in all_rows[: -12]
                      if any(term in item.objective or any(term in e for e in item.required_events)
                             for term in terminal_terms)]
    quality = {
        "objective_unique": len(set(objectives)),
        "objective_total": len(objectives),
        "objective_duplicate_rate": round(1 - len(set(objectives)) / len(objectives), 4),
        "event_unique": len(set(events)),
        "event_total": len(events),
        "event_duplicate_rate": round(1 - len(set(events)) / len(events), 4),
        "early_terminal_chapters": early_terminal,
        "usable_for_writing": not early_terminal and len(set(objectives)) >= len(objectives) * .75,
    }
    report = {
        "title": merged_plan.title,
        "volume_id": merged_volume.volume_id,
        "start_chapter": merged_volume.start_chapter,
        "end_chapter": merged_volume.end_chapter,
        "chapter_count": len(merged_volume.chapters),
        "expected_chapter_count": merged_volume.end_chapter - merged_volume.start_chapter + 1,
        "coverage_complete": True,
        "quality": quality,
        "role_trace": trace,
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
