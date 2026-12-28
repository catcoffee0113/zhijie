import unittest

from multimind.production.contracts import ChapterPlan, PlanBeat, WriterContext
from multimind.production.coordinator import _plan_progress_issues
from multimind.production.qwen import _cross_chapter_echo, _previous_chapter_for_echo


class ProductionRepairTests(unittest.TestCase):
    def _plan(self, *, objective="诱开天哥并取得账本残页",
              events=("邵敏协助诱开天哥", "取得账本残页"),
              cast=({"character_id": "邵敏"},),
              beats=None):
        return ChapterPlan(
            objective,
            tuple(beats or (PlanBeat("a", "废弃工厂监控死角出现空档", "邵敏引开天哥", "警报响起", "兄妹取得残页"),)),
            selected_cast=cast,
            volume_progress="本卷线索推进",
            book_progress="全书主线继续收束",
            new_state_changes=("取得账本残页",),
            used_events=events,
        )

    def _context(self, plan_target, *, ending=""):
        return WriterContext(
            63, "续写", "", (), (), (), (),
            previous_chapter_text="",
            narrative_slice={
                "mode": "volume_rolling",
                "chapter_target": plan_target,
                "previous_chapter_ending": {"chapter": 62, "text": ending},
            },
        )

    def test_volume_target_must_survive_author_refinement(self):
        target = {
            "objective": "诱开天哥并取得账本残页",
            "required_events": ["邵敏协助诱开天哥", "取得账本残页"],
            "cast": [{"character_id": "邵敏"}],
            "scene_anchor": "废弃工厂的监控死角",
        }
        good = self._plan()
        self.assertEqual(_plan_progress_issues(good, self._context(target)), [])

        bad = self._plan(objective="仓库冲突", events=("李浩与天哥争执",), cast=(),
                         beats=(PlanBeat("b", "仓库门响", "李浩争执", "天哥阻拦", "双方僵持"),))
        issues = _plan_progress_issues(bad, self._context(target))
        self.assertTrue(any("偏离卷级章纲" in item for item in issues))
        self.assertTrue(any("章纲事件" in item for item in issues))
        self.assertTrue(any("核心人物" in item for item in issues))
        # Scene anchors remain visible in the audit packet, while objective,
        # event and cast mismatches are the blocking route contract.

    def test_writer_quality_gate_can_read_bounded_previous_ending(self):
        ending = "上一章最后的具体动作。" + "甲" * 600
        context = self._context({}, ending=ending)
        self.assertEqual(_previous_chapter_for_echo(context), ending)

    def test_tail_of_previous_chapter_cannot_become_new_opening(self):
        tail = "上一章收束动作和后果。" + "甲" * 180
        previous = "前文开头。" + "乙" * 400 + "\n\n" + tail
        current = tail + "\n\n新的现场继续发展。" + "丙" * 400
        self.assertTrue(_cross_chapter_echo(previous, current))


if __name__ == "__main__":
    unittest.main()
