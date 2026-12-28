"""64K Qwen3-8B first-volume outline collaboration trial.

This run starts from the repaired world-foundation packet, calls MuseMind,
queries ActorMind for the core cast, and then gives both handoff packets to
AuthorMind. It produces an authorial outline only. No prose or KnowledgeBase
facts are written.
"""
from __future__ import annotations

import json
from contextlib import ExitStack
from pathlib import Path

from fetch144 import FILES
from multimind import ROOT
from multimind.long205.runtime import Roles, SingleSlot, configuration
from multimind.production.abstract_input import AbstractWorldInput
from multimind.production.context import compile_writer_context
from multimind.production.contracts import CanonicalStateSnapshot
from multimind.production.narrative import BookPlan, NarrativePlanStore, VolumePlan
from multimind.production.qwen import QwenProductionClient
from multimind.reading198 import obj
from multimind.long205.reading import short
from multimind.qwen3_context import profile_for_target


SOURCE = ROOT / "storage" / "multimind" / "reading_state_test" / "qwen8b_64k_repaired" / "continuity_adapter" / "engine_input.json"
FOUNDATION = ROOT / "storage" / "multimind" / "world_foundation_test" / "qwen8b_64k" / "foundation.json"
OUT = ROOT / "storage" / "multimind" / "outline_volume_qwen8b_64k"

VOLUME_SCHEMA = obj(
    volume_id=short(40), title=short(160), purpose=short(260),
    start_chapter=dict(type="integer", minimum=1),
    end_chapter=dict(type="integer", minimum=1),
    central_conflict=short(400),
    turning_points=dict(type="array", minItems=4, maxItems=10, items=short(220)),
    character_arcs=dict(type="array", minItems=3, maxItems=8, items=dict(type="object")),
)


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
    for role in ("muse", "actor", "author"):
        base["routes"][role] = {
            "size": "8", "model": "Qwen3-8B-Q4_K_M", "sha256": FILES["8"][1]
        }
    base["context"] = 65536
    base["outline_context_profile"] = profile.to_dict()
    return base


def compact_world(world: dict, foundation: dict) -> dict:
    entities = [{"id": x.get("id"), "label": x.get("label"), "kind": x.get("kind"),
                 "role": x.get("role", "")}
                for x in foundation.get("key_entities", ()) if isinstance(x, dict)]
    recent_events = []
    for row in list(world.get("event_cards", {}).values())[-24:]:
        if isinstance(row, dict):
            recent_events.append({"chapter": row.get("章"), "content": row.get("内容"),
                                  "nature": row.get("性质")})
    return {
        "book": world.get("book"), "source_chapter": world.get("chapter"),
        "timeline": world.get("timeline", {}).get("paragraph", ""),
        "core_entities": entities,
        "recent_events": recent_events,
        "world_rules": foundation.get("world_rules", ()),
        "proposed_rules": foundation.get("proposed_rules", ()),
        "main_conflict": foundation.get("main_conflict", ""),
        "ending": foundation.get("ending", ""),
        "character_growth": foundation.get("character_growth", ()),
        "foreshadowing": foundation.get("foreshadowing", ()),
        "open_threads": world.get("open_threads", ()),
    }


def resolve_character_id(world: dict, name: str) -> str | None:
    """Resolve a foundation character name to the canonical card id."""
    name = str(name).strip()
    if not name:
        return None
    for ident, row in world.get("entity_cards", {}).items():
        if not isinstance(row, dict) or row.get("kind") != "人物":
            continue
        label = str(row.get("label", ""))
        aliases = row.get("aliases", ())
        if isinstance(aliases, str):
            aliases = (aliases,)
        if name == str(ident) or name == label or name in label:
            return str(ident)
        if any(name == str(alias) or name in str(alias) for alias in aliases):
            return str(ident)
    return None


def author_prompt(world_packet: dict, foundation: dict, muse, actor_rows) -> str:
    muse_packet = [x.to_dict() if hasattr(x, "to_dict") else dict(x) for x in muse]
    actor_packet = [x.to_dict() if hasattr(x, "to_dict") else dict(x) for x in actor_rows]
    return json.dumps({
        "任务": "基于已完成的第一卷阅读状态，规划续写第二卷的卷级大纲",
        "世界观基座": world_packet,
        "作者终局目标": foundation.get("ending", ""),
        "MuseMind候选": muse_packet,
        "ActorMind人物行动建议": actor_packet,
        "规划范围": {"volume_id": "volume_2", "start_chapter": 61, "end_chapter": 120},
        "协作要求": [
            "必须选择或改造一条MuseMind路线，并在volume_id、purpose或central_conflict中体现选择结果",
            "不能把MuseMind建议直接当成已经发生的事实，所有事件都是未来计划",
            "必须吸收ActorMind对核心人物的目标、恐惧、行动限制和成长方向",
            "character_arcs至少覆盖邵远明、邵敏、安怀风，并明确每人的起点、转折和卷末状态",
            "turning_points必须形成由调查、结盟或反制逐步升级的因果链，不能提前完成全书终局",
            "本次只输出卷级大纲，不输出逐章列表。卷级范围固定为第61至120章，后续再滚动展开章节",
            "世界规则只使用已确认规则，未来资产保留为待发生创作计划",
            "只输出完整严格JSON，不写正文，不解释协作过程",
        ],
    }, ensure_ascii=False, separators=(",", ":"))


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    world = json.loads(SOURCE.read_text(encoding="utf-8"))
    foundation = json.loads(FOUNDATION.read_text(encoding="utf-8"))
    world_packet = compact_world(world, foundation)
    snapshot = CanonicalStateSnapshot.from_packet({
        "entities": world["entity_cards"], "relations": [], "memories": [],
        "pending": world.get("open_threads", ()),
    }, branch="sister-swap-volume-outline", head=int(world["chapter"]))
    base_context = compile_writer_context(
        snapshot, chapter=int(world["chapter"]) + 1,
        task="为第二卷生成卷级大纲，维护人物成长和世界规则",
        recent_text=world.get("timeline", {}).get("paragraph", ""),
        hard_rules=tuple(foundation.get("world_rules", ())),
        narrative_slice={"world_rules": foundation.get("world_rules", ()),
                         "open_threads": world.get("open_threads", ())},
    )
    core_names = [str(x.get("character_id")) for x in foundation.get("character_growth", ())
                  if isinstance(x, dict) and x.get("character_id")]
    if not core_names:
        core_names = [str(x.get("id")) for x in foundation.get("key_entities", ())
                      if isinstance(x, dict) and x.get("kind") == "人物"][:4]
    resolved = [(name, resolve_character_id(world, name)) for name in core_names]
    resolved = [(name, ident) for name, ident in resolved if ident]
    resolved = resolved[:4]
    spec = spec_8b_64k()
    with ExitStack() as stack:
        slot = SingleSlot(OUT / "runtime", spec, offline=False)
        stack.callback(slot.release)
        roles = Roles(OUT / "runtime", spec, slot)
        client = QwenProductionClient(roles, prefix="outline-volume-qwen8b-64k")
        muse = client.muse(base_context)
        actor_rows = []
        actor_trace = []
        for character_name, character_id in resolved:
            actor_context = compile_writer_context(
                snapshot, chapter=int(world["chapter"]) + 1,
                task=f"为第一卷续写大纲提供{character_name}的人物行动条件",
                recent_text=world.get("timeline", {}).get("paragraph", ""),
                hard_rules=tuple(foundation.get("world_rules", ())),
                narrative_slice={"world_rules": foundation.get("world_rules", ()),
                                 "open_threads": world.get("open_threads", ())},
                actor_id=character_id,
            )
            advice = client.actor(actor_context)
            actor_rows.extend(advice)
            actor_trace.append({"character_name": character_name,
                                "canonical_id": character_id,
                                "advice_count": len(advice)})
        prompt = author_prompt(world_packet, foundation, muse, actor_rows)
        raw_volume = client._ask(
            "author", "outline-volume-qwen8b-64k.author.v1",
            "你是AuthorMind，只输出完整严格JSON的卷级大纲，不写逐章计划，不写正文。\n" + prompt,
            VOLUME_SCHEMA, 2800)
        volume = VolumePlan(
            volume_id=str(raw_volume.get("volume_id", "volume_2")),
            title=str(raw_volume.get("title", "第二卷")),
            purpose=str(raw_volume.get("purpose", "推进主线")),
            start_chapter=int(raw_volume.get("start_chapter", 61)),
            end_chapter=int(raw_volume.get("end_chapter", 120)),
            central_conflict=str(raw_volume.get("central_conflict", "")),
            turning_points=tuple(str(x) for x in raw_volume.get("turning_points", ()) if str(x).strip()),
            character_arcs=tuple(x for x in raw_volume.get("character_arcs", ()) if isinstance(x, dict)),
            chapters=(),
        )
        plan = BookPlan(
            title=str(world.get("book", foundation.get("title", "未命名作品"))),
            world_rules=tuple(str(x) for x in foundation.get("world_rules", ()) if str(x).strip()),
            ending=str(foundation.get("ending", "")), volumes=(volume,))
        trace = list(client.role_trace)
    NarrativePlanStore(OUT / "book_plan.json", plan).save()
    muse_rows = [x.to_dict() for x in muse]
    actor_payload = [x.to_dict() for x in actor_rows]
    (OUT / "muse_candidates.json").write_text(json.dumps(muse_rows, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "actor_advice.json").write_text(json.dumps(actor_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "author_input.json").write_text(prompt, encoding="utf-8")
    report = {
        "model": "Qwen3-8B-Q4_K_M",
        "context_profile": spec["outline_context_profile"],
        "source_chapter": world["chapter"],
        "muse_candidate_count": len(muse),
        "actor_character_count": len(actor_trace),
        "actor_advice_count": len(actor_rows),
        "book_title": plan.title,
        "volume_count": len(plan.volumes),
        "volumes": [{"volume_id": x.volume_id, "title": x.title,
                     "start_chapter": x.start_chapter, "end_chapter": x.end_chapter,
                     "chapter_count": len(x.chapters),
                     "turning_points": list(x.turning_points),
                     "character_arcs": list(x.character_arcs)} for x in plan.volumes],
        "actor_trace": actor_trace,
        "role_trace": trace,
        "collaboration_handoff": {
            "muse_passed_to_author": bool(muse_rows),
            "actor_passed_to_author": bool(actor_payload),
            "author_input_contains_muse": "MuseMind候选" in prompt,
            "author_input_contains_actor": "ActorMind人物行动建议" in prompt,
        },
    }
    author_text = json.dumps(plan.to_dict(), ensure_ascii=False)
    asset_names = [str(asset.get("name", "")) for row in muse_rows
                   for asset in row.get("creative_assets", ())
                   if isinstance(asset, dict) and str(asset.get("name", "")).strip()]
    character_names = [str(row.get("character_name", "")) for row in actor_trace
                       if str(row.get("character_name", "")).strip()]
    report["collaboration_handoff"].update({
        "muse_asset_mentions_in_author_outline": sorted({name for name in asset_names if name in author_text}),
        "actor_character_mentions_in_author_outline": sorted({name for name in character_names if name in author_text}),
        "muse_assets_propagated": any(name in author_text for name in asset_names),
        "actor_arcs_propagated": any(name in author_text for name in character_names),
    })
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
