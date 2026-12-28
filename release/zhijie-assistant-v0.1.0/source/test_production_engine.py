import unittest

from multimind.production.contracts import CanonicalStateSnapshot
from multimind.production.engine import validate_world
from multimind.timeline197 import Change, Entry
from multimind.world196 import Evidence


BOOK = "engine-test"
TEXT = "甲把剑给乙。"


def snapshot():
    return CanonicalStateSnapshot(
        "run", 3,
        {
            "p1": {"kind": "人物", "label": "甲", "components": {}},
            "p2": {"kind": "人物", "label": "乙", "components": {}},
            "sword": {"kind": "事物", "label": "剑", "components": {"transferable": {"value": True}}},
        },
        ({"subject": "sword", "key": "持有", "target": "p1"},),
        (), (),
    )


class ProductionEngineTests(unittest.TestCase):
    def test_transfer_is_replayed_in_memory(self):
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        entries = (Entry(
            evidence, 1,
            (
                Change("sword", "持有", "p1", "relation", end=True),
                Change("sword", "持有", "p2", "relation"),
            ),
            origin="test",
        ),)
        result = validate_world(BOOK, snapshot(), entries, TEXT)
        self.assertTrue(result["valid"])
        self.assertEqual(result["engine_version"], 2)  # bootstrap + chapter event
        self.assertEqual(result["events_executed"], 1)
        self.assertEqual(result["bootstrap_events"], 1)
        self.assertEqual(result["operations_executed"], 2)
        self.assertEqual(result["active_relations"], 1)
        self.assertIsInstance(result["state_digest"], str)

    def test_bad_quote_is_rejected_before_any_operation(self):
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        bad = Entry(evidence, 1, (Change("p1", "心情", "紧张"),), origin="test")
        with self.assertRaisesRegex(ValueError, "evidence_mismatch"):
            validate_world(BOOK, snapshot(), (bad,), "乙把剑给甲。")

    def test_illegal_relation_does_not_escape_transaction(self):
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        bad = Entry(evidence, 1, (
            Change("sword", "持有", "p2", "relation"),
        ), origin="test")
        # The existing p1 relation makes this a relation conflict. The
        # detached engine is discarded after the exception.
        with self.assertRaisesRegex(ValueError, "relation_conflict"):
            validate_world(BOOK, snapshot(), (bad,), TEXT)

    def test_component_update_is_supported_and_result_is_json_ready(self):
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        entry = Entry(evidence, 1, (Change("p1", "情绪", "紧张"),), origin="test")
        result = validate_world(BOOK, snapshot(), (entry,), TEXT)
        self.assertTrue(result["valid"])
        self.assertTrue(all(isinstance(value, (str, int, bool, type(None), float))
                            for value in result.values()))

    def test_unverified_entries_are_not_applied(self):
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        entry = Entry(evidence, None, (Change("p1", "情绪", "紧张"),), pending_id="rumor")
        with self.assertRaisesRegex(ValueError, "unverified_world_entry"):
            validate_world(BOOK, snapshot(), (entry,), TEXT)

    def test_nontransferable_item_cannot_change_holder(self):
        base = snapshot()
        base.entities["sword"]["components"]["transferable"]["value"] = False
        evidence = Evidence.from_text(BOOK, 4, 0, TEXT, TEXT)
        entry = Entry(evidence, 1, (Change("sword", "持有", "p1", "relation", end=True),
                                    Change("sword", "持有", "p2", "relation")))
        with self.assertRaisesRegex(ValueError, "invalid_transfer"):
            validate_world(BOOK, base, (entry,), TEXT)

    def test_wrong_chapter_and_reverse_evidence_order_are_rejected(self):
        wrong = Evidence.from_text(BOOK, 2, 0, TEXT, TEXT)
        with self.assertRaisesRegex(ValueError, "wrong_chapter"):
            validate_world(BOOK, snapshot(), (Entry(wrong, 1, (Change("p1", "状态", "甲"),)),), TEXT)
        later = Evidence.from_text(BOOK, 4, 2, TEXT[2:], TEXT)
        earlier = Evidence.from_text(BOOK, 4, 0, TEXT[:2], TEXT)
        entries = (Entry(later, 1, (Change("p1", "状态", "后"),)),
                   Entry(earlier, 2, (Change("p1", "状态", "前"),)))
        with self.assertRaisesRegex(ValueError, "entry_order"):
            validate_world(BOOK, snapshot(), entries, TEXT)


if __name__ == "__main__":
    unittest.main()
