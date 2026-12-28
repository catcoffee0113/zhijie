import tempfile
import unittest

from multimind.knowledge197 import KnowledgeBase
from multimind.production import (
    ChapterPlan, EvidenceSpan, LedgerClaim, LedgerProposal, LitMindService,
    PlanBeat, ProductionCoordinator, build_entries, snapshot_from_kb,
)
from multimind.production.qwen import normalize_claim_kind


class _FakeLitMind:
    def inspect(self, texts):
        return [None], [dict(action="出现", kind="人物", time_code="当前",
                              score=.9, spans=[(0, 1)], mentions=["A"])]


class ProductionArchitectureTests(unittest.TestCase):
    def test_empty_branch_has_canonical_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "book-empty")
            kb.fork("run")
            snap = snapshot_from_kb(kb, branch="run", chapter=0)
            self.assertEqual((snap.branch, snap.head), ("run", 0))
            self.assertEqual(dict(snap.entities), {})

    def test_one_chapter_commits_only_through_coordinator(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "book-one")
            kb.fork("run")
            litmind = LitMindService(_FakeLitMind())

            def planner(context):
                return ChapterPlan(
                    "建立人物",
                    (PlanBeat("b1", "开始", "出现", "无", "人物被确认"),),
                    ending_question="下一步是什么",
                )

            def writer(context):
                return "A"

            def binder(draft, context, candidates):
                return LedgerProposal(claims=(LedgerClaim(
                    EvidenceSpan(0, 1, "A"), "A", "人物", "人物",
                    kind="entity", reader=True,
                ),), candidates=tuple(candidates))

            result = ProductionCoordinator(
                kb, branch="run", litmind=litmind, planner=planner,
                writer=writer, binder=binder,
            ).run_chapter(chapter=1, task="建立人物")
            self.assertEqual(result.status, "approved")
            self.assertEqual(kb.head("run"), 1)

    def test_warning_does_not_become_hard_rejection(self):
        litmind = LitMindService(_FakeLitMind())
        plan = ChapterPlan(
            "推进", tuple(PlanBeat(str(i), "触发", "行动", "阻力", "结果")
                           for i in range(7)),
        )
        report = litmind.preflight(plan, _context())
        self.assertTrue(report.allowed)
        self.assertTrue(report.warnings)

    def test_ordinary_action_is_not_written_to_world_ledger(self):
        claim = LedgerClaim(EvidenceSpan(0, 1, "A"), "A", "动作", "拿起肉",
                            materiality="ordinary")
        self.assertEqual(build_entries(
            book="book", chapter=1, draft="A", claims=(claim,)), ())

    def test_creative_and_hypothesis_are_quarantined(self):
        claims = tuple(
            LedgerClaim(
                EvidenceSpan(0, 1, "A"), "A", "状态", value,
                materiality="continuity", epistemic=epistemic,
            )
            for epistemic, value in (("creative", "作者新设定"),
                                     ("hypothesis", "尚未证实的因果"))
        )
        self.assertEqual(build_entries(
            book="book", chapter=1, draft="A", claims=claims), ())

    def test_litmind_only_returns_evidence_candidates(self):
        service = LitMindService(_FakeLitMind())
        context = _context()
        candidates = service.postflight("A", context)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].span.quote, "A")

    def test_text_relation_is_downgraded_to_component(self):
        self.assertEqual(
            normalize_claim_kind("relation", "安排实战测试", {"person-1", "item-1"}),
            "component",
        )

    def test_entity_relation_is_preserved(self):
        self.assertEqual(
            normalize_claim_kind("relation", "item-1", {"person-1", "item-1"}),
            "relation",
        )

    def test_text_relation_does_not_require_a_new_entity(self):
        """A narrative state value must not trigger unknown_entity at commit."""
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "book-state")
            kb.fork("run")
            litmind = LitMindService(_FakeLitMind())

            def planner(context):
                return ChapterPlan(
                    "推进状态",
                    (PlanBeat("b1", "开始", "行动", "阻力", "结果"),),
                )

            def writer(context):
                return "A"

            def binder(draft, context, candidates):
                span = EvidenceSpan(0, 1, "A")
                return LedgerProposal(claims=(
                    LedgerClaim(span, "A", "人物", "人物", kind="entity", reader=True),
                    LedgerClaim(
                        span, "A", "状态", "接受挑战",
                        kind=normalize_claim_kind("relation", "接受挑战", {"A"}),
                        materiality="continuity",
                    ),
                ), candidates=tuple(candidates))

            result = ProductionCoordinator(
                kb, branch="run", litmind=litmind, planner=planner,
                writer=writer, binder=binder,
            ).run_chapter(chapter=1, task="推进")
            self.assertEqual(result.status, "approved")
            self.assertEqual(kb.head("run"), 1)

    def test_story_clock_continues_after_committed_chapters(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "book-clock")
            kb.fork("run")
            litmind = LitMindService(_FakeLitMind())

            def planner(context):
                return ChapterPlan(
                    "建立人物", (PlanBeat("b1", "开始", "出现", "无", "确认"),),
                )

            def writer(context):
                return "A"

            def binder(draft, context, candidates):
                return LedgerProposal(claims=(LedgerClaim(
                    EvidenceSpan(0, 1, "A"), "A", "人物", "人物",
                    kind="entity", reader=True,
                ),), candidates=tuple(candidates))

            coordinator = ProductionCoordinator(
                kb, branch="run", litmind=litmind, planner=planner,
                writer=writer, binder=binder,
            )
            first = coordinator.run_chapter(chapter=1, task="建立人物")
            self.assertEqual(first.status, "approved")

            # A second chapter with an audience member exercises the automatic
            # story-clock base. It must not be rejected as premature audience.
            def second_binder(draft, context, candidates):
                return LedgerProposal(claims=(LedgerClaim(
                    EvidenceSpan(0, 1, "A"), "A", "状态", "继续",
                    audience=("A",), materiality="continuity",
                ),), candidates=tuple(candidates))

            second = ProductionCoordinator(
                kb, branch="run", litmind=litmind, planner=planner,
                writer=writer, binder=second_binder,
            ).run_chapter(chapter=2, task="继续")
            self.assertEqual(second.status, "approved")
            self.assertEqual(kb.head("run"), 2)


def _context():
    with tempfile.TemporaryDirectory() as directory:
        kb = KnowledgeBase(directory, "book-context")
        kb.fork("run")
        return __import__("multimind.production", fromlist=["snapshot_from_kb"]).compile_writer_context(
            snapshot_from_kb(kb, branch="run", chapter=0), chapter=1, task="推进",
        )


if __name__ == "__main__":
    unittest.main()
