import tempfile
import unittest

from multimind.knowledge197 import KnowledgeBase
from multimind.production import LitMindService, run_staged


class _Roles:
    def __init__(self, stage, events):
        self.stage, self.events = stage, events

    def ask(self, role, request_id, prompt, schema, limit):
        self.events.append(("ask", self.stage, role, prompt))
        if role == "muse":
            return {"candidates": [
                {"route_id": "route-a", "premise": "追查旧账", "emotional_direction": "紧张", "novelty": "公开冲突", "risks": []},
                {"route_id": "route-b", "premise": "暂时结盟", "emotional_direction": "克制", "novelty": "交换秘密", "risks": []},
            ]}
        if role == "author":
            # The author prompt must contain the Muse proposals.
            assert "追查旧账" in prompt and "暂时结盟" in prompt
            return {"objective": "推进主线", "beats": [
                {"id": "b1", "trigger": "开始", "action": "行动", "obstacle": "阻力", "consequence": "结果"}],
                "character_goals": [], "ending_question": "下一步", "hard_constraints": [], "inspiration_notes": [],
                "selected_route_id": "route-a", "actor_decisions": []}
        if role == "actor":
            return {"advice": []}
        if role == "writer":
            # Writer receives both collaborator outputs in its serialized context.
            assert "muse_candidates" in prompt and "actor_advice" in prompt
            return {"正文": "人物作出选择，故事继续。"}
        if role in {"verifier", "binder"}:
            return {"hard_conflicts": [], "warnings": [], "claims": []}
        raise AssertionError(role)

    def close(self):
        self.events.append(("close", self.stage))


class _Lit:
    def inspect(self, texts):
        return [None], [dict(action="0", kind="0", time_code="0", score=.9, spans=[], mentions=())]


class CollaborationTests(unittest.TestCase):
    def test_muse_and_actor_are_real_requests_and_reach_writer(self):
        events = []

        def roles(stage):
            events.append(("open", stage))
            return _Roles(stage, events)

        def lit(stage):
            events.append(("open_lit", stage))
            return LitMindService(_Lit())

        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "collaboration")
            kb.fork("run")
            result = run_staged(kb=kb, branch="run", chapter=1, task="写一章",
                                recent_text="", roles_factory=roles, litmind_factory=lit,
                                enable_collaborators=True)
        self.assertEqual(result.status, "approved")
        self.assertTrue(result.world_validation["valid"])
        self.assertEqual(result.world_validation["entries_checked"], 0)
        asked = [row[2] for row in events if row[0] == "ask"]
        self.assertEqual(asked, ["muse", "actor", "author", "writer", "binder"])


if __name__ == "__main__":
    unittest.main()
