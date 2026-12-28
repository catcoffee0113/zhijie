"""Rolling chapter-outline expansion with Qwen3-8B at the 64K profile."""
from __future__ import annotations

import json
from copy import deepcopy
import hashlib
from multimind.production.style import planning_preference
from pathlib import Path
from contextlib import ExitStack

from fetch144 import FILES
from multimind import ROOT, require
from multimind.muse_profile import volume_options
from multimind.long205.runtime import Roles, SingleSlot, configuration
from multimind.production.context import compile_writer_context
from multimind.production.contracts import CanonicalStateSnapshot
from multimind.production.narrative import BookPlan, NarrativePlanStore, PlannedChapter, VolumePlan
from multimind.production.qwen import QwenProductionClient
from multimind.qwen3_context import profile_for_target
from outline_expand_test import EXPANSION_SCHEMA, _compact_world, _parse_rows, _quality_issues, _prompt
from outline_volume_qwen8b_64k import resolve_character_id
from multimind.production.outline_revision import chapter_briefs, select_best, planned_handoff


ROOT_DIR = Path(__file__).resolve().parent
BASE = ROOT_DIR / "storage" / "multimind" / "outline_volume_qwen8b_64k"
OUT = ROOT_DIR / "storage" / "multimind" / "outline_expand_qwen8b_64k"
PLAN_PATH = BASE / "book_plan.json"
MUSE_PATH = BASE / "muse_candidates.json"
WORLD_PATH = ROOT_DIR / "storage" / "multimind" / "reading_state_test" / "qwen8b_64k_repaired" / "continuity_adapter" / "engine_input.json"
FOUNDATION_PATH = ROOT_DIR / "storage" / "multimind" / "world_foundation_test" / "qwen8b_64k" / "foundation.json"


def spec_8b_64k() -> dict:
    base = configuration(layers=28, context=32768, baseline_4b=False)
    profile = profile_for_target(65536)
    options = [
        "--gpu-layers", "all", "--fit", "off", "--parallel", "1",
        "-b", "512", "-ub", "256", "-t", "8", "-fa", "on",
        "-ctk", "q4_0", "-ctv", "q4_0", "--no-context-shift",
        "--reasoning", "off", "--cache-ram", "0", "--no-webui",
        *profile.llama_server_args(),
    ]
    base["options"]["8"] = options
    for role in ("actor", "author"):
        base["routes"][role] = {
            "size": "8", "model": "Qwen3-8B-Q4_K_M", "sha256": FILES["8"][1]
        }
    base["context"] = 65536
    base["outline_context_profile"] = profile.to_dict()
    return base


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    plan = BookPlan.from_dict(json.loads(PLAN_PATH.read_text(encoding="utf-8")))
    world_raw = json.loads(WORLD_PATH.read_text(encoding="utf-8"))
    foundation = json.loads(FOUNDATION_PATH.read_text(encoding="utf-8"))
    muse_rows = json.loads(MUSE_PATH.read_text(encoding="utf-8")) if MUSE_PATH.exists() else []
    spec = spec_8b_64k()
    with ExitStack() as stack:
        slot = SingleSlot(OUT / "runtime", spec, offline=False)
        stack.callback(slot.release)
        roles = Roles(OUT / "runtime", spec, slot)
        client = QwenProductionClient(roles, prefix="outline-expand-qwen8b-64k")
        expand_volume(client=client, plan=plan, world_raw=world_raw, foundation=foundation,
                      muse_rows=muse_rows, output_dir=OUT, model="Qwen3-8B-Q4_K_M")
    return 0


def expand_segment(*,client,plan,world_raw,foundation,muse_rows,OUT,start,end,
                   previous,signature,branch_digest,stage):
    """One batch of the shared expander. The caller owns persistence of the chosen rows."""
    schema = deepcopy(EXPANSION_SCHEMA)
    schema["properties"]["chapters"].update(minItems=end-start+1, maxItems=end-start+1)
    original = "original_actor_views" in world_raw
    world = _compact_world(world_raw)
    world["later_volumes"] = world_raw.get("later_volumes", [])
    world["book_ending"] = plan.ending
    world["confirmed_boundary"] = world_raw.get("boundary", {})
    world["growth_targets"] = foundation.get("character_growth", ())
    world["cast_roles"] = [[x.get("label"), x["role"]] for x in foundation.get("key_entities", ())
                           if isinstance(x,dict) and x.get("role") and x.get("label")]
    snapshot = CanonicalStateSnapshot.from_packet({
        "entities": world_raw["entity_cards"], "relations": [], "memories": [],
        "pending": world_raw.get("open_threads", ()),
    }, branch="original" if original else "sister-swap-volume-outline", head=int(world_raw["chapter"]))
    volume = plan.volumes[0]
    names = [str(x.get("character_id")) for x in foundation.get("character_growth", ())
             if isinstance(x, dict) and x.get("character_id")]
    if original:
        names = list(dict.fromkeys(names + list(world_raw["original_actor_views"])))
    resolved = [(name, resolve_character_id(world_raw, name)) for name in names]
    resolved = [(name, ident) for name, ident in resolved if ident][:4]
    briefs = chapter_briefs(client,volume,start,end,previous,world,muse_rows,
                             OUT / f"briefs-{start:04d}.json",branch_digest,stage)
    past = planned_handoff(previous)
    chapter_ideas = {}
    for n in range(start, end+1):
        seed = {"mode":"chapter_ideas", "chapter":n, "brief":briefs[str(n)],
                "direction":volume.title,
                "confirmed":world["confirmed_boundary"] if n==volume.start_chapter else {},
                "entry":briefs[str(n-1)]["after"] if n>start else past.get("latest"),
                "neighbours":{key:x["question"] for key,x in briefs.items() if abs(int(key)-n)==1}}
        digest = hashlib.sha256((signature+json.dumps(seed,sort_keys=True,ensure_ascii=False)).encode()).hexdigest()
        path = OUT / f"muse-{n:04d}.json"
        try:
            data = json.loads(path.read_text(encoding="utf8"))
        except (FileNotFoundError,ValueError):
            data = {}
        if data.get("input_digest") != digest or len(data.get("candidates",[])) < 2:
            stage("outline-muse", muse_chapter=n)
            ctx = compile_writer_context(
                snapshot, chapter=n, task=f"只为第{n}章提供可产生不同后果的灵感",
                recent_text=briefs[str(n)]["before"], hard_rules=tuple(foundation.get("world_rules",())),
                audience_profile=world_raw.get("audience_profile",{}), narrative_slice=seed)
            ideas = client.muse(ctx)
            data = {"chapter":n, "input_digest":digest, "scope":"chapter_outline",
                    "candidates":[x.to_dict() for x in ideas]}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
            tmp.replace(path)
        chapter_ideas[str(n)] = data["candidates"]
    actor_rows = []
    for character_name, character_id in resolved:
        stage("outline-actor", actor_name=character_name)
        if original:
            from dataclasses import replace
            local = world_raw["original_actor_views"].get(character_id)
            if local is None:
                continue
            actor_context = compile_writer_context(
                CanonicalStateSnapshot.from_packet(local,branch="original",head=snapshot.head),
                chapter=start, task=f"为第{start}至{end}章提出本人可能的行动、顾虑与成长条件",
                actor_id=character_id,narrative_slice={"chapter_briefs":briefs})
            actor_rows.extend(client.actor(replace(actor_context, private_view=True)))
            continue
        actor_context = compile_writer_context(
            snapshot, chapter=start, task=f"为第{start}至{end}章提供{character_name}行动条件",
            recent_text=json.dumps(past["latest"],ensure_ascii=False) if past else world["timeline"],
            hard_rules=tuple(foundation.get("world_rules", ())),
            narrative_slice={"chapter_briefs":briefs,"prior_outcomes":past.get("latest"),
                             "planned_growth":foundation.get("character_growth", ()),
                             "volume_goal":volume.purpose}, actor_id=character_id)
        actor_rows.extend(client.actor(actor_context))
    actor_payload = [item.to_dict() for item in actor_rows]
    actor_summary = {"start": start, "end": end,
                                "character_count": len(resolved),
                                "advice_count": len(actor_rows)}
    if past:
        # Keep rules and identities but remove the previous chapter's prose-like objectives
        # and stale opening observations. Each known result is included once.
        world = {k:world[k] for k in ("rules","entities","later_volumes","book_ending","cast_roles")}
        world["planned_handoff"] = past
    prompt = _prompt(plan,world,volume,start,end,[],actor_payload)
    prompt += planning_preference(client)
    if not past:
        prompt += "\n全卷灵感（可选），不得替代本章任务：" + json.dumps(
            volume_options(client, muse_rows),ensure_ascii=False)
    prompt += "\n逐章构思：按章号保留因果衔接，各自改造本章灵感，结合演员建议。"
    if original:
        prompt += "原创作品。基于已采纳世界、已发生事实、人物的认知差异与本卷目标展开，候选不等于事实。"
        prompt += "每章写明行动条件、登场人物、场景、选择和后果，保留尚未揭露的秘密。"
    else:
        prompt += "原文确认的事实优先于卷级设想和创意。已经知道的事情不能重新发现。"
        prompt += "保持上章结束时身份、位置和持有物，发生转变要有原因。后卷目标留给后卷。"
        if start == volume.start_chapter:
            prompt += "第一个续写章节必须从previous_chapter_ending记录的最后动作、地点和在场人物直接承接。不得重新描写医院、消毒水、吊瓶或其他旧开场，除非previous_chapter_ending明确要求。"
        prompt += "每章只写一两个真正改变局面的行动，配角没有新行动就不用安排重复支线。"
        prompt += "每章必须填写scene_anchor。连续章节不得都停留在同一地点或重复同一感官开头。"
        prompt += "上一章在病房时，本章应转到走廊、家中、调查地点或公共场所，除非发生不可逆的公开冲突。\n"
    prompt += json.dumps({k:dict(brief=x,options=chapter_ideas[k]) for k,x in briefs.items()},
                         ensure_ascii=False,separators=(",",":"))
    if original:
        stage("outline-author",attempt=1)
        result = client._ask("author",client._id(f"original-{start}-{end}"),prompt,schema,5400)
        rows = _parse_rows(result,start,end)
        issues = _quality_issues(rows,start,end,volume.start_chapter,volume.end_chapter,previous)
        revision = {"selected_attempt":0,"attempts":[{"attempt":0}]}
    else:
        rows,issues,revision = select_best(
            client,start,end,previous,prompt,schema,stage,_parse_rows,
            lambda draft:_quality_issues(draft,start,end,volume.start_chapter,volume.end_chapter,previous),
            briefs,chapter_ideas)
    row = {"start": start, "end": end, "valid": True, "signature":signature,
           "branch_digest":branch_digest,"chapter_briefs":briefs,"revision":revision,
           "actor_trace":actor_summary, "actor_advice":actor_payload,
           "muse_routes":[m.get("route_id") for m in muse_rows], "chapter_muse":chapter_ideas,
           "chapters": [item.to_dict() for item in rows],
           "quality_warnings": list(issues)}
    return row,rows


def expand_volume(*, client, plan, world_raw, foundation, muse_rows, output_dir,
                  notify=lambda **kw: None, model="", progress_path=None):
    OUT = Path(output_dir)
    OUT.mkdir(parents=True, exist_ok=True)
    inputs = ["per_chapter_causal_v4", model, plan.to_dict(), world_raw, foundation, muse_rows]
    if planning_preference(client):
        inputs.append(["author-planning", planning_preference(client)])
    if getattr(client, "muse_seed", None) is not None:
        inputs.append(["muse-v1", client.muse_seed])
    if getattr(client, "project_corrections", ()):
        inputs.append(client.project_corrections)
    signature = hashlib.sha256(json.dumps(inputs,
                              sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    volume = plan.volumes[0]
    progress = progress_path or OUT / "progress.jsonl"
    existing = {}
    if progress.exists():
        for line in progress.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    row = json.loads(line)
                    if row.get("signature") == signature:
                        existing[(row["start"], row["end"])] = row
                except (ValueError, KeyError, AttributeError):
                    continue
        # Retain complete lines only, including after interruption during a write.
        temp = progress.with_suffix(".tmp")
        temp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in existing.values()), encoding="utf-8")
        temp.replace(progress)
    ranges = []
    start = volume.start_chapter
    while start <= volume.end_chapter:
        end = min(start + 5, volume.end_chapter)
        ranges.append((start, end))
        start = end + 1
    all_rows = []
    trace = []
    actor_segment_trace = []
    quality_warnings = []
    previous = []
    with progress.open("a", encoding="utf-8") as handle:
        for index, (start, end) in enumerate(ranges, 1):
            def stage(task, **fields):
                notify(active_task=task, segment_index=index, segment_count=len(ranges),
                       segment_start=start, segment_end=end, outline_count=len(all_rows), **fields)
            branch_digest = hashlib.sha256(json.dumps([signature,previous],ensure_ascii=False,
                                                        sort_keys=True).encode()).hexdigest()
            cached = existing.get((start, end))
            if cached and cached.get("valid") and cached.get("branch_digest")==branch_digest:
                try:
                    rows = _parse_rows(cached, start, end)
                except (ValueError, AssertionError, RuntimeError, TypeError):
                    rows = ()
                if rows and all(x.cast and x.pov_character and x.required_events for x in rows):
                    all_rows.extend(rows)
                    previous.extend(item.to_dict() for item in rows)
                    actor_segment_trace.append(cached.get("actor_trace", {}))
                    if cached.get("quality_warnings"):
                        quality_warnings.append({"start":start, "end":end, "issues":cached["quality_warnings"]})
                    stage("outline-saved")
                    continue
            row,rows = expand_segment(client=client,plan=plan,world_raw=world_raw,
                    foundation=foundation,muse_rows=muse_rows,OUT=OUT,start=start,end=end,
                    previous=previous,signature=signature,branch_digest=branch_digest,stage=stage)
            actor_segment_trace.append(row["actor_trace"])
            issues=row["quality_warnings"]
            if issues:
                quality_warnings.append({"start": start, "end": end,
                                         "issues": list(issues)})
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            all_rows.extend(rows)
            previous.extend(item.to_dict() for item in rows)
            stage("outline-saved")
            print(f"expanded={start}-{end} chapters={len(rows)}", flush=True)
    trace = list(client.role_trace)
    all_rows = tuple(sorted(all_rows, key=lambda item: item.number))
    require([item.number for item in all_rows] == list(range(volume.start_chapter, volume.end_chapter + 1)),
            "merged_chapter_coverage")
    merged_volume = VolumePlan(
        volume_id=volume.volume_id, title=volume.title, purpose=volume.purpose,
        start_chapter=volume.start_chapter, end_chapter=volume.end_chapter,
        central_conflict=volume.central_conflict, turning_points=volume.turning_points,
        character_arcs=volume.character_arcs, chapters=all_rows)
    merged_plan = BookPlan(plan.title, plan.world_rules, plan.ending, (merged_volume,))
    NarrativePlanStore(OUT / "book_plan_expanded.json", merged_plan).save()
    report = {
        "model": model,
        "volume_id": volume.volume_id, "start_chapter": volume.start_chapter,
        "end_chapter": volume.end_chapter, "chapter_count": len(all_rows),
        "coverage_complete": True, "segment_count": len(ranges),
        "actor_segment_trace": actor_segment_trace, "role_trace": trace,
        "volume_muse_candidates": len(muse_rows), "chapter_muse_count":len(all_rows),
        "quality_warnings": quality_warnings,
        "quality_warning_segment_count": len(quality_warnings),
    }
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged_volume, [{"start": a, "end": b} for a,b in ranges]


if __name__ == "__main__":
    raise SystemExit(main())
