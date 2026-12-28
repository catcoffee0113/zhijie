import unittest

from multimind.world196 import Evidence, WorldEngine
from multimind.world_sandbox import WorldSandbox


class WorldSandboxTests(unittest.TestCase):
    def _engine(self):
        engine = WorldEngine("sandbox-book")
        source = "开场。"
        evidence = Evidence.from_text("sandbox-book", 1, 0, source, source)
        tx = engine.begin((1, 0), evidence, "开场")
        tx.create("alice", "阿离", "person")
        tx.create("room", "房间", "place")
        tx.create("gate", "门外", "place")
        tx.relate("alice", "位于", "room")
        tx.commit()
        return engine

    def test_trial_isolated_until_explicit_commit(self):
        sandbox = WorldSandbox(self._engine())
        sandbox.fork("escape")
        source = "她走向门外。"
        evidence = Evidence.from_text("sandbox-book", 2, 0, source, source)
        trial = sandbox.trial(
            branch="escape", order=(2, 0), evidence=evidence, label="离开",
            build=lambda tx: tx.move("alice", "room", "gate"),
        )
        self.assertTrue(trial.accepted)
        self.assertEqual(sandbox.engine("main").state.location("alice"), "room")
        self.assertEqual(sandbox.engine("escape").state.location("alice"), "room")
        trial.commit()
        self.assertEqual(sandbox.engine("escape").state.location("alice"), "gate")
        self.assertEqual(sandbox.engine("main").state.location("alice"), "room")

    def test_rejected_trial_does_not_change_branch(self):
        sandbox = WorldSandbox(self._engine())
        source = "她走向门外。"
        evidence = Evidence.from_text("sandbox-book", 2, 0, source, source)
        trial = sandbox.trial(
            branch="main", order=(2, 0), evidence=evidence, label="错误移动",
            build=lambda tx: tx.move("alice", "gate", "room"),
        )
        self.assertFalse(trial.accepted)
        self.assertIn("wrong_origin", trial.error)
        self.assertEqual(sandbox.engine().state.location("alice"), "room")

    def test_fork_is_independent(self):
        sandbox = WorldSandbox(self._engine())
        sandbox.fork("a")
        sandbox.fork("b")
        self.assertEqual(set(sandbox.branches), {"main", "a", "b"})
        self.assertNotEqual(id(sandbox.engine("a")), id(sandbox.engine("b")))


if __name__ == "__main__":
    unittest.main()
