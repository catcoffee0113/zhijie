"""Concise offline end-to-end demonstration of Genesis V4 on synthetic data.

Usage:
    python -B -X utf8 source/demo_genesis_v4.py
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from multimind.genesis import GenesisV4
from multimind.production import LitMindService, ProductionCoordinator, QwenProductionClient
from test_production_architecture import _FakeLitMind
from test_genesis_v4 import SyntheticV4Roles, _long_prose, _make_original_project, _spring_brief


def build_production_coordinator(g: GenesisV4, roles) -> tuple[QwenProductionClient, ProductionCoordinator]:
    """Construct a real ProductionCoordinator wired to GenesisV4's KB and narrative_slice."""
    kb = g.knowledge_base()
    client = QwenProductionClient(roles, prefix="demo-v4", advisory_only=True)
    coordinator = ProductionCoordinator(
        kb,
        branch=kb.MAIN,
        litmind=LitMindService(_FakeLitMind()),
        planner=client.plan,
        writer=client.write,
        binder=client.bind,
        compressor=client.compress_chapter,
        muse=client.muse,
        actor=client.actor,
        narrative_slice_provider=g.narrative_slice,
        advisory_only=True,
    )
    return client, coordinator


def run_demo() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        project = _make_original_project(Path(tmp), name="春驿离线演示")
        stages: list[str] = []

        def notify(**event):
            ph = event.get("phase") or event.get("active_task") or "event"
            st = event.get("status", "")
            tag = f"{ph}:{st}" if st else str(ph)
            if not stages or stages[-1] != tag:
                stages.append(tag)

        # 1. Initialize service & brief
        g = GenesisV4(project)
        g.create_brief(**_spring_brief())

        # 2. M1: Incremental discussion with sub-issue recursion
        roles = SyntheticV4Roles(volume_end_chapter=8)
        run = g.start_genesis(seed="迁徙兽群与春券次序", extra_budget=2)
        run = g.continue_genesis(run["id"], roles, notify=notify)

        sub_issues = [i for i in run["issues"] if i["phase"] == "sub_issue"]
        sub_summary = [f"{i['parent_id']}->{i['id']}({i['dispute_context'].get('target_object','')})" for i in sub_issues]
        decision_refs = [
            f"{d['issue_id']}:{d['decision_id'].split('.')[-1]}<-{len(d['upstream_decision_ids'])}refs"
            for d in run["decisions"]
        ]

        # 3. M2: Compile & adopt opening (establishes T0)
        draft = g.compile_opening(run["id"], roles, notify=notify)
        edition_t0 = g.adopt_opening(draft["id"], notify=notify)
        kb = g.knowledge_base()
        _, t0_actors = kb.world_and_actors(chapter=0)
        t0_lin_width = kb.view(chapter=0, story=0, role="actor", actor="林栖").value("west", "width")
        t0_ahe_width = kb.view(chapter=0, story=0, role="actor", actor="阿禾").value("west", "width")
        t0_ahe_belief = kb.view(chapter=0, story=0, role="actor", actor="阿禾").stance("west", "width").value

        # 4. Volume outline expansion (8 chapters -> 6+2 batches) & begin_volume
        seg_batches = []
        vol = g.generate_volume_outline(
            "v1",
            roles,
            notify=lambda **kw: (
                seg_batches.append((kw["segment_start"], kw["segment_end"]))
                if "segment_start" in kw and (kw["segment_start"], kw["segment_end"]) not in seg_batches
                else None
            ),
        )
        g.begin_volume("v1")

        # 5. M3: Chapter 1 commits and AuthorMind requests flower-market deepening for v1.ch.002
        _, coordinator = build_production_coordinator(g, roles)
        roles.plan_world_requests = [
            {
                "trigger_id": "trig_flower_market",
                "target_chapter": 2,
                "target_outline_id": "v1.ch.002",
                "question": "花市外围路引验印子规则与远方牙人设定是什么？",
                "required_for": "第2章核验花市路引",
                "references": ["trig_flower_market", "山驿公房"],
                "fallback": "按普通路引核验",
            }
        ]
        ch1 = g.run_original_chapter(coordinator, roles, task="核对山驿木牌与北群储量", notify=notify)
        queued_reqs = g.v4_world_requests(status="open")

        # 6. Process due inter-chapter world request (idempotent on repeat)
        patches = g.process_world_requests(roles, notify=notify)
        repeat_patches = g.process_world_requests(roles, notify=notify)

        # Capture Chapter 2 prompts to show disclosure diff (Author knows SECRET_RULE, Actor/Writer unaware)
        roles.calls.clear()
        roles.plan_world_requests = []
        ch2 = g.run_original_chapter(coordinator, roles, task="按花市路引新规核牌", notify=notify)
        ch2_author_has_secret = any("SECRET_RULE" in c["prompt"] for c in roles.calls if c["role"] == "author")
        ch2_unaware_roles = [
            r for r in ("actor", "writer")
            if all("SECRET_RULE" not in c["prompt"] and "秦掌柜" not in c["prompt"] for c in roles.calls if c["role"] == r)
        ]
        ch2_entities = sorted(kb.view(chapter=2, story=99999, role="world").packet()["entities"].keys())

        # 8. Chapter 3 (秦掌柜 debuts in prose -> bound to pre-registered stable ID broker_qin)
        debut_quote = "秦掌柜终于现身山驿廊下，亮出花市牙行木牌核验了路引。"
        roles.writer_draft_override = _long_prose(3, debut_quote)
        roles.binder_claims_override = [
            {
                "subject": "秦掌柜",
                "kind": "component",
                "key": "status",
                "value": "现身核验路引",
                "quote": debut_quote,
                "audience": ["林栖", "阿禾"],
                "reader": True,
                "materiality": "major",
                "epistemic": "fact",
            }
        ]
        ch3 = g.run_original_chapter(coordinator, roles, task="接触花市来客", notify=notify)
        ch1_replay_entities = kb.view(chapter=1, story=99999, role="world").packet()["entities"]
        ch3_entities = kb.view(chapter=3, story=99999, role="world").packet()["entities"]
        triple = g.version_triple()

        key_stages = list(
            dict.fromkeys(
                s for s in stages
                if any(
                    k in s
                    for k in (
                        "world_operation:decision",
                        "society_operation:decision",
                        "sub_issue:decision",
                        "characters_direction:decision",
                        "opening_region:decision",
                        "compile_opening:reply",
                        "adopt_opening:world",
                        "world_deepening:world",
                    )
                )
            )
        )
        summary = {
            "stages_count": len(stages),
            "key_stages": key_stages,
            "sub_meetings": sub_summary,
            "decision_refs": decision_refs,
            "t0_head": 0,
            "t0_observers": sorted(t0_actors.keys()),
            "t0_epistemic": f"林栖.west.width={t0_lin_width} | 阿禾.west.width={t0_ahe_width}, belief={t0_ahe_belief}",
            "volume_outline": f"volume={vol.volume_id}, actual_length={len(vol.chapters)}, batches={seg_batches}",
            "commits": [ch1.committed_version, ch2.committed_version, ch3.committed_version],
            "world_request": f"req={queued_reqs[0]['request_id'][:10]}.., trigger={queued_reqs[0]['trigger_id']}, outline={queued_reqs[0]['target_outline_id']}",
            "patch": f"patch={patches[0]['patch_id']}, edition={edition_t0}->{patches[0]['target_edition']}, def_v={patches[0]['definition_version']}, repeat_meetings={len(repeat_patches)}",
            "view_diff": (
                f"ch2_author_has_secret={ch2_author_has_secret}, ch2_unaware={ch2_unaware_roles}, "
                f"ch1_replay_has_broker_qin={'broker_qin' in ch1_replay_entities}, "
                f"ch2_pre_debut_has_broker_qin={'broker_qin' in ch2_entities}, "
                f"ch3_debut_has_broker_qin={'broker_qin' in ch3_entities} "
                f"(status={ch3_entities['broker_qin']['components']['status']['value']})"
            ),
            "version_triple": triple,
        }
        return summary


def main() -> int:
    info = run_demo()
    print("=== Genesis V4 Offline Synthetic Demo ===")
    print(f"Stages ({info['stages_count']} events): {', '.join(info['key_stages'])}")
    print(f"Sub-meetings: {', '.join(info['sub_meetings'])}")
    print(f"Decision refs: {', '.join(info['decision_refs'])}")
    print(f"T0 Observers ({len(info['t0_observers'])}): {info['t0_observers']} | {info['t0_epistemic']}")
    print(f"Volume Outline: {info['volume_outline']}")
    print(f"Formal Commits: chapters={info['commits']} | triple={info['version_triple']}")
    print(f"Author Request: {info['world_request']}")
    print(f"Delta Patch: {info['patch']}")
    print(f"Old/New View Diff: {info['view_diff']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
