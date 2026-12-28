import tempfile
import unittest
from contextlib import contextmanager

from multimind.knowledge197 import KnowledgeBase
from multimind.production import run_staged, LitMindService


class _Roles:
    def __init__(self, stage, events):
        self.stage, self.events = stage, events
    def ask(self, role, rid, prompt, schema, limit):
        self.events.append(("ask", self.stage, role))
        if role == "muse":
            return {"candidates": [
                {"route_id": "r1", "premise": "推进线索", "emotional_direction": "紧张", "novelty": "新线索", "risks": []},
                {"route_id": "r2", "premise": "改变关系", "emotional_direction": "压迫", "novelty": "新选择", "risks": []},
            ]}
        if role == "actor":
            return {"advice": []}
        if role == "author":
            return {
                "objective": "推进主线",
                "beats": [{"id": "b1", "trigger": "开始", "action": "行动", "obstacle": "阻力", "consequence": "结果"}],
                "character_goals": [], "ending_question": "下一步",
                "hard_constraints": [], "inspiration_notes": [],
                "selected_route_id": "r1", "actor_decisions": [],
            }
        if role == "writer":
            return {"正文": "新章节。"}
        if role == "verifier":
            return {"hard_conflicts": [], "warnings": [], "claims": []}
        raise AssertionError(role)
    def close(self):
        self.events.append(("close", self.stage))


class _LitModel:
    def inspect(self, texts):
        return [None], [dict(action="0", kind="0", time_code="0", score=.9, spans=[], mentions=())]


class StagedTests(unittest.TestCase):
    def test_stages_release_resources_and_commit(self):
        events = []
        def roles(stage):
            events.append(("open", stage))
            return _Roles(stage, events)
        def lit(stage):
            events.append(("open_lit", stage))
            return LitMindService(_LitModel())
        with tempfile.TemporaryDirectory() as d:
            kb = KnowledgeBase(d, "staged-book")
            kb.fork("run")
            result = run_staged(kb=kb, branch="run", chapter=1, task="写一章",
                                recent_text="", roles_factory=roles,
                                litmind_factory=lit, enable_collaborators=False)
            self.assertEqual(result.status, "approved")
            self.assertEqual(kb.head("run"), 1)
        self.assertEqual([e for e in events if e[0] == "open"],
                         [("open", "plan_writer"), ("open", "binder")])
        self.assertEqual([e for e in events if e[0] == "open_lit"],
                         [("open_lit", "postflight")])
        self.assertEqual([e for e in events if e[0] == "close"],
                         [("close", "plan_writer"), ("close", "binder")])


if __name__ == "__main__":
    unittest.main()
