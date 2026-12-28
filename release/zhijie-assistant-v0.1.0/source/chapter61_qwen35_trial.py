"""Real first-chapter writing trial from the repaired volume outline."""
from __future__ import annotations

import json
import os
from contextlib import ExitStack
from pathlib import Path

from fetch144 import FILES, WRITING_KEY, WRITING_MODEL
from multimind import ROOT
from multimind.knowledge197 import KnowledgeBase
from multimind.long205.runtime import Roles, SingleSlot, configuration
from multimind.production import ProductionCoordinator, QwenProductionClient, QwenWorldReasoner
from multimind.production.contracts import EvidenceSpan, LedgerClaim
from multimind.production.ledger import build_entries
from multimind.production.litmind import LitMindService
from multimind.production.narrative import BookPlan, RollingNarrativeState
from multimind.production.style import load_style_profile
from multimind.qwen3_context import profile_for_target
from multimind.world196 import WorldEngine


WORLD = ROOT / "storage" / "multimind" / "reading_state_test" / "qwen8b_64k_repaired" / "continuity_adapter" / "engine_input.json"
FOUNDATION = ROOT / "storage" / "multimind" / "world_foundation_test" / "qwen8b_64k" / "foundation.json"
PLAN = ROOT / "storage" / "multimind" / "outline_expand_qwen8b_64k" / "book_plan_expanded.json"
SOURCE = ROOT / "storage" / "full_sister_swap" / "first_volume_normalized.txt"
OUT = ROOT / "storage" / "multimind" / "chapter61_qwen35_trial"
ROLLING_STATE = OUT / "rolling_state.json"


def spec_qwen35_64k(*, writer_profile="base"):
    """Historical trials default to the original checkpoint. Production selects its writer explicitly."""
    if writer_profile not in ("base", "writing-dpo"):
        raise ValueError(f"unknown_writer_profile:{writer_profile}")
    base = configuration(layers=28, context=32768, baseline_4b=False)
    profile = profile_for_target(65536)
    options = [
        "--gpu-layers", "all", "--fit", "off", "--parallel", "1",
        # Quantized V cache requires flash attention. Limit transient batch memory.
        "-b", "512", "-ub", "256", "-t", "24", "-tb", "24",
        "--prio-batch", "1", "--poll-batch", "1", "-fa", "on",
        "-ctk", "q4_0", "-ctv", "q4_0", "--no-context-shift",
        "--reasoning", "off", "--cache-ram", "4096", "--cache-prompt",
        "--cache-reuse", "256", "--no-webui",
        *profile.llama_server_args(),
    ]
    base["options"]["3.5-9"] = options
    # Auxiliary roles use the default lightweight 4B route and native 32K
    # context. AuthorMind and WriterMind have identical context budgets.
    base["options"]["4"] = [
        "--gpu-layers", "all", "--fit", "off", "--parallel", "1",
        "-b", "2048", "-ub", "1024", "-t", "24", "-tb", "24",
        "--prio-batch", "2", "--poll-batch", "1", "-fa", "on",
        "-ctk", "q4_0", "-ctv", "q4_0", "--no-context-shift",
        "--reasoning", "off", "--cache-ram", "2048", "--cache-prompt",
        "--cache-reuse", "256", "--no-webui", "-c", "32768",
    ]
    for role in ("muse", "actor", "reader", "binder", "verifier"):
        base["routes"][role] = {"size": "4", "model": "Qwen3-4B-Q4_K_M", "sha256": FILES["4"][1]}
    base["routes"]["author"] = {"size": "3.5-9", "model": "Qwen3.5-9B-Q4_K_M",
                                  "sha256": FILES["3.5-9"][1]}
    base["routes"]["writer"] = dict(base["routes"]["author"])
    if writer_profile == "writing-dpo":
        base["options"][WRITING_KEY] = list(options)
        base["routes"]["writer"] = {"size": WRITING_KEY, "model": WRITING_MODEL,
                                     "sha256": FILES[WRITING_KEY][1]}
    base["context"] = 65536
    base["chapter_context_profile"] = profile.to_dict()
    # Sampling is limited to WriterMind.  The other roles remain deterministic
    # so their plans, world checks and memory updates are reproducible.
    base["writer_temperature"] = 0.65
    base["writer_top_p"] = 0.9
    base["writer_repeat_penalty"] = 1.12
    base["writer_seed"] = 42061
    return base


def spec_14b_124k():
    """14B author/writer test with conservative partial GPU offload.

    The laptop has 8GB VRAM while the 14B Q4 checkpoint is about 9GB before
    KV cache. Keep only 18 transformer layers on GPU and place the remainder
    in system RAM so the test fails gracefully instead of exhausting VRAM.
    """
    base = spec_qwen35_64k()
    profile = profile_for_target(65536)
    options14 = [
        "--gpu-layers", "18", "--fit", "off", "--parallel", "1",
        "-b", "1024", "-ub", "512", "-t", "24", "-tb", "24",
        "--prio-batch", "2", "--poll-batch", "1", "-fa", "on",
        "-ctk", "q4_0", "-ctv", "q4_0", "--no-context-shift",
        "--reasoning", "off", "--cache-ram", "4096", "--cache-prompt",
        "--cache-reuse", "256", "--no-webui", *profile.llama_server_args(),
    ]
    base["options"]["14"] = options14
    for role in ("author", "writer"):
        base["routes"][role] = {"size": "14", "model": "Qwen3-14B-Q4_K_M",
                                "sha256": FILES["14"][1]}
    base["context"] = 65536
    base["chapter_context_profile"] = profile.to_dict()
    return base


def seed_kb(kb: KnowledgeBase, world: dict, branch: str):
    """Create a chapter-60 canonical checkpoint from the abstract reader state."""
    labels = []
    for row in world.get("entity_cards", {}).values():
        if not isinstance(row, dict):
            continue
        label = str(row.get("label", "")).strip()
        kind = str(row.get("kind", "事物"))
        if label and (label, kind) not in labels:
            labels.append((label, kind))
    text = "；".join(label for label, _ in labels) + "。"
    claims = []
    cursor = 0
    for label, kind in labels:
        start = text.find(label, cursor)
        if start < 0:
            start = text.find(label)
        claims.append(LedgerClaim(
            EvidenceSpan(start, start + len(label), label), label, kind, label,
            kind="entity", reader=True, materiality="major", epistemic="fact"))
        cursor = start + len(label)
    entries = build_entries(book=kb.book, chapter=1, draft=text, claims=claims)
    kb.append(1, text, entries, expected=0, branch=branch)
    for chapter in range(2, 61):
        kb.append(chapter, f"第{chapter}章阅读状态已由ReaderMind压缩并提交。",
                  (), expected=chapter - 1, branch=branch)


def load_previous_chapter() -> str:
    """Load the complete chapter-60 prose for WriterMind continuation.

    The world engine remains the authority for facts. This text is supplied
    only as the immediate prose handoff so the writer can preserve the ending,
    paragraph rhythm and unresolved physical actions.
    """
    text = SOURCE.read_text(encoding="utf-8")
    start = text.find("第60章")
    if start < 0:
        raise ValueError("chapter60_not_found")
    return text[start:].strip()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    world = json.loads(WORLD.read_text(encoding="utf-8"))
    foundation = json.loads(FOUNDATION.read_text(encoding="utf-8"))
    plan = BookPlan.from_dict(json.loads(PLAN.read_text(encoding="utf-8")))
    style_profile = load_style_profile(ROOT / "multimind" / "profiles" / "sister_swap_writer_v1.json")
    volume = next(v for v in plan.volumes
                  if v.start_chapter <= 61 <= v.end_chapter)
    volume_target = volume.to_dict()
    # Rolling mode deliberately removes all prewritten chapter packets. Only
    # the volume objective remains available to the next AuthorMind call.
    volume_target.pop("chapters", None)
    rolling = RollingNarrativeState(
        book_foundation=foundation,
        volume_target=volume_target,
        next_chapter=61,
    )
    recent = world.get("timeline", {}).get("paragraph", "")
    previous_chapter = load_previous_chapter()
    kb = KnowledgeBase(OUT / "knowledge", "与妹妹换身-qwen8b-chapter61")
    branch = "volume2-chapter61"
    kb.fork(branch)
    seed_kb(kb, world, branch)
    spec = spec_14b_124k() if os.getenv("MULTIMIND_TEST_14B") == "1" else spec_qwen35_64k()
    with ExitStack() as stack:
        slot = SingleSlot(OUT / "runtime", spec, offline=False)
        stack.callback(slot.release)
        roles = Roles(OUT / "runtime", spec, slot)
        qwen = QwenProductionClient(roles, prefix="chapter61-qwen35-64k")
        litmind = QwenWorldReasoner(roles, prefix="chapter61-qwen35-64k-litmind",
                                    min_confidence=0.35, max_candidates=32,
                                    output_limit=3200)
        coordinator = ProductionCoordinator(
            kb, branch=branch, litmind=litmind,
            planner=qwen.plan, writer=qwen.write, binder=qwen.bind,
            muse=qwen.muse, actor=qwen.actor, cast_selector=qwen.select_cast,
            reader=lambda draft, context: qwen.review(draft, context, recent_text=recent),
            rewriter=qwen.rewrite, max_review_rewrites=1,
            hard_rules=tuple(foundation.get("world_rules", ())),
            style_profile=style_profile.to_dict(),
            world_engine=WorldEngine(kb.book),
            narrative_slice_provider=lambda chapter, snapshot, recent_text, audience:
                rolling.volume_packet_for_chapter(chapter),
            require_collaborators=True, require_world_engine=True,
            compressor=qwen.compress_chapter,
            require_plan_progress=True, advisory_only=True,
            role_trace_provider=lambda: list(getattr(qwen, "role_trace", ())) +
                                       list(getattr(litmind, "role_trace", ())),
        )
        result = coordinator.run_chapter(
            chapter=61,
            task=("承接第一卷第60章医院醒来后的状态，完成第二卷第61章。"
                  "推进主线和人物选择，允许普通网文过渡与日常细节。"
                  "非露骨地处理前文伤害后的现实后果，重点写身份、控制、亲情和反抗。"
                  "不要复述第一卷开头，不要输出提纲、解释或JSON。"),
            recent_text=recent,
            previous_chapter_text=previous_chapter,
        )
        if result.committed_version is not None:
            rolling.record_commit(
                chapter=61,
                objective=result.plan.objective if result.plan else "",
                ending_question=result.plan.ending_question if result.plan else "",
                reader_profile=result.audience_profile or {},
                open_threads=(result.reader_review.next_plot_demands
                              if result.reader_review is not None and
                              hasattr(result.reader_review, "next_plot_demands") else ()),
                plan_metadata=result.plan.to_dict() if result.plan else {},
                compression=result.compression,
            )
        ROLLING_STATE.write_text(json.dumps(rolling.to_dict(), ensure_ascii=False, indent=2),
                                 encoding="utf-8")
        payload = result.to_dict()
        payload["model"] = "Qwen3.5-9B-Q4_K_M"
        payload["context_profile"] = spec["chapter_context_profile"]
        payload["kb_head"] = kb.head(branch)
        payload["role_trace"] = list(getattr(qwen, "role_trace", ())) + list(getattr(litmind, "role_trace", ()))
        (OUT / "result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if result.draft:
            (OUT / "draft.txt").write_text(result.draft, encoding="utf-8")
        print(json.dumps({
            "status": result.status, "draft_chars": len(result.draft or ""),
            "kb_head": kb.head(branch), "error": result.error,
            "role_trace": payload["role_trace"],
            "reader_review": result.reader_review.to_dict() if hasattr(result.reader_review, "to_dict") else result.reader_review,
        }, ensure_ascii=False, indent=2))
    return 0 if result.status != "rejected_hard" else 1


if __name__ == "__main__":
    raise SystemExit(main())


