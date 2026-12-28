"""Regression tests for the long-lived ActorMind character lifecycle."""
import tempfile
import unittest

from multimind.knowledge197 import KnowledgeBase
from multimind.production import (
    ActorAdvice, ChapterPlan, EvidenceSpan, LedgerClaim, LedgerProposal,
    LitMindService, PlanBeat, ProductionCoordinator, build_entries,
    snapshot_from_kb,
)
from multimind.production.context import compile_writer_context
from multimind.world196 import WorldEngine


class _Lit:
    def inspect(self, texts):
        return [None], [dict(action="", kind="", time_code="", score=.9,
                              spans=[], mentions=())]


class ActorLifecycleTests(unittest.TestCase):
    def test_actor_advice_carries_growth_plan(self):
        advice = ActorAdvice(
            "p1", knows=("旧经历",), planned_growth="开始信任同伴",
            planned_relationship_change="转为有限合作",
            required_experience="共同承担风险", possible_deviation="临阵退缩",
        )
        self.assertEqual(advice.to_dict()["planned_growth"], "开始信任同伴")
        self.assertEqual(advice.to_dict()["possible_deviation"], "临阵退缩")

    def test_planned_growth_is_resolved_only_after_observed_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "actor-lifecycle")
            seed = "甲"
            claim = LedgerClaim(EvidenceSpan(0, 1, seed), "p1", "人物", seed,
                                kind="entity", reader=True)
            kb.append(1, seed, build_entries(
                book="actor-lifecycle", chapter=1, draft=seed,
                claims=(claim,)), expected=0)

            def planner(context):
                return ChapterPlan(
                    "关系推进", (PlanBeat("b", "压力", "合作", "不信任", "关系改变"),),
                    character_growth=({
                        "character_id": "p1", "planned_growth": "开始信任同伴",
                    },),
                )

            def writer(context):
                return "甲开始信任同伴。"

            def binder(draft, context, candidates):
                return LedgerProposal(claims=(LedgerClaim(
                    EvidenceSpan(0, len(draft), draft), "p1", "arc_state", {
                        "stage": "合作",
                        "observed_deltas": ["开始信任同伴"],
                    }, kind="component", materiality="continuity",
                ),))

            result = ProductionCoordinator(
                kb, branch=KnowledgeBase.MAIN, litmind=LitMindService(_Lit()),
                planner=planner, writer=writer, binder=binder,
                world_engine=WorldEngine(kb.book), require_world_engine=True,
            ).run_chapter(chapter=2, task="关系推进")
            self.assertEqual(result.status, "approved")
            snapshot = snapshot_from_kb(kb, branch=KnowledgeBase.MAIN, chapter=2)
            profile = compile_writer_context(
                snapshot, chapter=3, task="下一章", actor_id="p1",
            ).character_profiles[0]
            self.assertEqual(profile["arc"]["growth_resolution"][0]["status"],
                             "fulfilled")


if __name__ == "__main__":
    unittest.main()
