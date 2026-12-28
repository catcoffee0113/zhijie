import unittest

from multimind.production.contracts import ChapterPlan, PlanBeat, WriterContext
from multimind.production.coordinator import _plan_progress_issues
from multimind.production.narrative import RollingNarrativeState


class RollingProgressContractTests(unittest.TestCase):
    def test_packet_contains_route_history_and_memory(self):
        state = RollingNarrativeState(
            {"ending": "全书终局", "main_conflict": "主线冲突"},
            {"volume_id": "v1", "purpose": "本卷目标"},
            next_chapter=2,
        )
        state.record_commit(
            chapter=2,
            objective="旧目标",
            plan_metadata={
                "volume_progress": "完成卷级第一步",
                "book_progress": "为终局埋下证据",
                "used_events": ["旧事件"],
                "new_state_changes": ["旧状态"],
            },
            compression={
                "macro_summary": "旧章完成了一个可追踪的转折",
                "state_changes": ["旧状态"],
            },
        )
        packet = state.packet_for_chapter(3)
        self.assertEqual(packet["completed_chapters"][0]["chapter"], 2)
        self.assertEqual(packet["compressed_history"][0]["macro_summary"],
                         "旧章完成了一个可追踪的转折")
        self.assertIn("全书终局", packet["book_progress"]["ending"])
        self.assertIn("旧事件", packet["repetition_registry"]["used_events"])

    def test_progress_gate_rejects_missing_and_reused_events(self):
        context = WriterContext(
            chapter=3, task="写本章", recent_text="", active_characters=(),
            current_relations=(), open_threads=(), hard_rules=(),
            narrative_slice={"completed_chapters": [{"used_events": ["已经完成的事件"],
                                                       "objective": "已经完成的目标"}]},
        )
        plan = ChapterPlan(
            "已经完成的目标",
            (PlanBeat("b1", "触发", "行动", "阻力", "后果"),),
            volume_progress="", book_progress="",
            new_state_changes=(), used_events=("已经完成的事件",),
        )
        issues = _plan_progress_issues(plan, context)
        self.assertTrue(any("卷级" in item for item in issues))
        self.assertTrue(any("全书" in item for item in issues))
        self.assertTrue(any("宏观状态" in item for item in issues))
        self.assertTrue(any("重复" in item for item in issues))

    def test_source_boundary_is_visible_to_first_continuation(self):
        boundary = {
            "chapter": 60,
            "events": ["车祸已经结束", "主角在医院醒来"],
            "state_changes": ["与妹妹重逢"],
            "continuity_instruction": "从医院醒来后的状态继续",
            "forbidden_replays": ["车祸", "医院醒来", "与妹妹重逢"],
        }
        state = RollingNarrativeState(
            {"ending": "全书终局", "main_conflict": "主线冲突"},
            {"volume_id": "v2", "purpose": "续写", "start_chapter": 61,
             "end_chapter": 80},
            next_chapter=61, source_boundary=boundary,
        )
        packet = state.packet_for_chapter(61)
        self.assertEqual(packet["source_boundary"]["chapter"], 60)
        self.assertIn("主角在医院醒来", packet["repetition_registry"]["used_events"])
        context = WriterContext(
            chapter=61, task="写本章", recent_text="", active_characters=(),
            current_relations=(), open_threads=(), hard_rules=(),
            narrative_slice=packet,
        )
        plan = ChapterPlan(
            "车祸后苏醒并继续行动",
            (PlanBeat("b1", "触发", "行动", "阻力", "后果"),),
            volume_progress="推进卷级目标", book_progress="推进全书终局",
            new_state_changes=("新的状态",), used_events=("车祸后苏醒",),
        )
        issues = _plan_progress_issues(plan, context)
        self.assertTrue(any("回退到原文终态" in item for item in issues))

    def test_volume_packet_keeps_only_macro_rolling_memory(self):
        state = RollingNarrativeState(
            {"ending": "全书终局", "main_conflict": "主线冲突"},
            {"volume_id": "v1", "purpose": "本卷目标", "start_chapter": 2,
             "end_chapter": 8, "turning_points": ["转折一"]},
            next_chapter=3,
            completed_chapters=[{
                "chapter": 2, "objective": "推进证据线",
                "used_events": ["旧事件"], "book_progress": "接近终局",
            }],
            open_threads=["待核实线索"],
            compressed_history=[{"chapter": 2, "macro_summary": "证据出现"}],
        )
        packet = state.volume_packet_for_chapter(3)
        self.assertEqual(packet["mode"], "volume_rolling")
        self.assertEqual(packet["volume_target"]["purpose"], "本卷目标")
        self.assertEqual(packet["compressed_history"][0]["macro_summary"], "证据出现")
        self.assertEqual(packet["chapter_target"], {})
        self.assertEqual(packet["completed_chapters"][0]["chapter"], 2)
        self.assertEqual(len(packet["repetition_registry"]["used_events"]), 1)
        self.assertEqual(packet["last_commit"]["chapter"], 2)


if __name__ == "__main__":
    unittest.main()
