import unittest
from multimind.production.context import compile_writer_context
from multimind.production.contracts import CanonicalStateSnapshot
from multimind.production.qwen import QwenProductionClient


class ActorContextGrowthTests(unittest.TestCase):
    def test_character_profile_contains_committed_arc_lifecycle(self):
        snapshot = CanonicalStateSnapshot(
            "run", 2,
            {
                "p1": {
                    "id": "p1", "kind": "人物", "label": "甲",
                    "components": {
                        "stable_traits": {"value": ["谨慎"], "as_of": 1},
                        "arc_state": {"value": {
                            "stage": "承担责任",
                            "target": "主动调查",
                            "planned_deltas": ["从逃避到承担"],
                            "observed_deltas": ["开始隐瞒真相"],
                            "committed_deltas": ["愿意继续写作"],
                            "unresolved_tension": ["害怕暴露"],
                        }, "as_of": 2},
                    },
                },
            }, (), (), (),
        )
        context = compile_writer_context(
            snapshot, chapter=3, task="行动", recent_text="上一章正文",
            actor_id="p1")
        self.assertEqual(context.actor_id, "p1")
        self.assertEqual(context.recent_text, "上一章正文")
        self.assertEqual(len(context.active_characters), 1)
        profile = context.character_profiles[0]
        self.assertEqual(profile["arc"]["stage"], "承担责任")
        self.assertEqual(profile["arc"]["committed_deltas"], ["愿意继续写作"])
        self.assertEqual(profile["arc"]["planned_deltas"], ["从逃避到承担"])


class ActorContractFilterTests(unittest.TestCase):
    def test_actor_adapter_keeps_only_requested_character(self):
        class Roles:
            def ask(self, role, request_id, prompt, schema, limit):
                return {"advice": [
                    {"character_id": "p1", "knows": ["a"], "goal": "g",
                     "fear": "f", "proposed_action": "act", "constraint": "c"},
                    {"character_id": "p2", "knows": ["b"], "goal": "g",
                     "fear": "f", "proposed_action": "wrong", "constraint": "c"},
                ]}
        snapshot = CanonicalStateSnapshot(
            "run", 1,
            {"p1": {"id": "p1", "kind": "人物", "label": "甲", "components": {}}},
            (), (), (),
        )
        from multimind.production.context import compile_writer_context
        context = compile_writer_context(snapshot, chapter=2, task="行动", actor_id="p1")
        rows = QwenProductionClient(Roles()).actor(context)
        self.assertEqual([row.character_id for row in rows], ["p1"])


if __name__ == "__main__":
    unittest.main()
