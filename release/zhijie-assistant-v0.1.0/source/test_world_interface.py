import unittest
import tempfile

from multimind.knowledge197 import KnowledgeBase
from multimind.production.contracts import CanonicalStateSnapshot, EvidenceSpan, LedgerClaim
from multimind.production.engine import validate_world
from multimind.production.litmind import LitMindService
from multimind.production.ledger import build_entries
from multimind.world_interface import UnifiedWorldInterface
from multimind.timeline197 import Change, Entry
from multimind.world196 import Evidence
from multimind.world_interface import WorldInterface, LitMindWorldEngine
from multimind.litmind_reasoning import EventPrediction, PredictionContract


BOOK = "interface-test"
TEXT = "甲把剑给乙。"


def snapshot():
    return CanonicalStateSnapshot(
        "run", 3,
        {
            "p1": {"kind": "人物", "label": "甲", "components": {}},
            "p2": {"kind": "人物", "label": "乙", "components": {}},
            "sword": {"kind": "事物", "label": "剑",
                      "components": {"transferable": {"value": True}}},
        },
        ({"subject": "sword", "key": "持有", "target": "p1"},), (), (),
    )


class WorldInterfaceTests(unittest.TestCase):
    def test_read_and_trial_do_not_require_kb(self):
        world = WorldInterface.from_snapshot(snapshot(), TEXT, book=BOOK)
        self.assertEqual(world.read()["entities"]["p1"]["label"], "甲")
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        entry = Entry(evidence, 1, (
            Change("sword", "持有", "p1", "relation", end=True),
            Change("sword", "持有", "p2", "relation"),
        ))
        trial = world.trial((entry,))
        self.assertTrue(trial.valid)
        self.assertEqual(world.read()["relations"][0]["object"], "p1")

    def test_apply_is_speculative_and_fork_is_independent(self):
        world = WorldInterface.from_snapshot(snapshot(), TEXT, book=BOOK)
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        entry = Entry(evidence, 1, (
            Change("sword", "持有", "p1", "relation", end=True),
            Change("sword", "持有", "p2", "relation"),
        ))
        branch = world.fork("what-if")
        branch.apply((entry,))
        self.assertEqual(branch.read()["relations"][0]["object"], "p2")
        self.assertEqual(world.read()["relations"][0]["object"], "p1")

    def test_trial_claims_uses_litmind_evidence_contract(self):
        world = WorldInterface.from_snapshot(snapshot(), TEXT, book=BOOK)
        claim = LedgerClaim(EvidenceSpan(0, len(TEXT), TEXT), "p1", "心情", "紧张")
        result = world.trial_claims((claim,))
        self.assertTrue(result.valid)
        self.assertEqual(result.stats["entries_checked"], 1)

    def test_unified_interface_prepares_and_commits_only_after_trial(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, BOOK)
            kb.fork("run")
            first = "甲出现。"
            seed = LedgerClaim(EvidenceSpan(0, len(first), first),
                               "p1", "人物", "甲", kind="entity", reader=True)
            entries = build_entries(book=BOOK, chapter=1, draft=first, claims=(seed,))
            kb.append(1, first, entries, expected=0, branch="run")
            service = LitMindService()
            world = UnifiedWorldInterface(kb, branch="run", litmind=service)
            snap = world.snapshot(chapter=1, version=1)
            self.assertIn("p1", snap.entities)
            context = world.actor_context(chapter=2, actor="p1", task="提出行动")
            self.assertEqual(context.active_characters[0]["id"], "p1")
            submission = world.prepare(chapter=2, draft="甲继续。", claims=(),
                                       snapshot=snap, story_base=10)
            self.assertTrue(submission.validation["valid"])
            world.commit(chapter=2, draft="甲继续。", submission=submission,
                         expected=1)
            self.assertEqual(kb.head("run"), 2)

    def test_litmind_world_layer_keeps_macro_events_separate(self):
        class FakeModel:
            def inspect(self, texts):
                return [None], [dict(action="动作", kind="事件", time_code="当前",
                                     score=.9, spans=[(0, 1)], mentions=())]
        service = __import__("multimind.production", fromlist=["LitMindService"]).LitMindService(FakeModel())
        engine = LitMindWorldEngine(
            service, book=BOOK,
            macro_extractor=lambda draft, context: {"events": [{"label": "宏观事件"}]},
        )
        context = __import__("multimind.production", fromlist=["compile_writer_context"]).compile_writer_context(
            snapshot(), chapter=4, task="测试")
        result = engine.analyze(TEXT, context)
        self.assertEqual(result.extractor, "litmind-neural+macro")
        self.assertEqual(result.macro_events[0]["label"], "宏观事件")

    def test_reasoning_contract_has_explicit_adapter_path(self):
        class ReasoningService:
            def extract_world(self, draft, context):
                return PredictionContract(
                    BOOK, 4, "cutoff",
                    events=(EventPrediction("e1", "p1", "到达", horizon="current",
                                            confidence=.8),),
                )
        context = __import__("multimind.production", fromlist=["compile_writer_context"]).compile_writer_context(
            snapshot(), chapter=4, task="测试")
        result = LitMindWorldEngine(ReasoningService(), book=BOOK).analyze(TEXT, context)
        self.assertEqual(result.extractor, "litmind-reasoning")
        self.assertEqual(result.reasoning_contract.events[0].id, "e1")


if __name__ == "__main__":
    unittest.main()
