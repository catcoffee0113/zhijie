"""Regression tests for the shared production volume planner. No GPU required."""
import unittest
from types import SimpleNamespace

from multimind.long205.runtime import planning_sampling
from multimind.production.outline_revision import assess, planned_handoff, select_best
from multimind.production.qwen import QwenProductionClient, ACTOR_SCHEMA
from multimind.production.contracts import WriterContext
from outline_expand_test import EXPANSION_SCHEMA, _parse_rows


def chapter(n, *events, scene=""):
    return dict(number=n, objective=f"第{n}章目标", required_events=list(events),
                cast=[dict(character_id="甲")], pov_character="甲", scene_anchor=scene)


class TestOutlineRevision(unittest.TestCase):
    def test_outline_actor_is_one_person_one_arc(self):
        def ask(role, rid, prompt, schema, limit):
            advice = schema["properties"]["advice"]
            self.assertEqual((advice["minItems"], advice["maxItems"]), (1, 1))
            fields = advice["items"]["properties"]
            self.assertEqual(fields["character_id"]["enum"], ["e1"])
            self.assertIn("planned_growth", fields)
            return {"advice":[{"character_id":"e1","planned_growth":"转而主动"}]}
        client=QwenProductionClient(SimpleNamespace(ask=ask))
        ctx=WriterContext(73,"批次","",(),(),(),(),actor_id="e1",
                         narrative_slice={"chapter_briefs":{"73":{"question":"行动"}}})
        self.assertEqual(client.actor(ctx)[0].planned_growth,"转而主动")
        self.assertEqual(ACTOR_SCHEMA["properties"]["advice"]["maxItems"],12)

    def revise(self, *responses):
        prompts = []
        draft = {"chapters": [chapter(73, "旧事", "出门"), chapter(74, "寄信")]}
        answers = iter([draft, *responses])
        def ask(role, request, prompt, schema, limit):
            prompts.append((prompt, schema["required"]))
            return next(answers)
        result = select_best(SimpleNamespace(_ask=ask), 73, 74, [chapter(72, "旧事")],
                             "章纲", EXPANSION_SCHEMA, lambda *a, **kw: None,
                             _parse_rows, lambda rows: [], {}, {"73": []})
        return result, prompts

    def test_regressive_or_invalid_repairs_keep_best(self):
        (rows, issues, log), prompts = self.revise({"73": chapter(73,"旧事","寄信")},
                                                    {"73": chapter(74,"推门")})
        self.assertEqual(rows[0].required_events, ("旧事","出门"))
        self.assertEqual(log["selected_attempt"], 0)
        self.assertFalse(log["attempts"][1]["adopted"])
        self.assertIn("error", log["attempts"][2])
        self.assertTrue(issues)
        self.assertNotEqual(prompts[1][0], prompts[2][0])

    def test_patch_only_affected_chapter_and_stop(self):
        (rows, issues, log), prompts = self.revise({}, {"73":chapter(73,"出门","买信封"),
                                                        "74":chapter(74,"改坏了")})
        self.assertEqual([x[1] for x in prompts[1:]], [["73"],["73"]])
        self.assertEqual(rows[1].required_events, ("寄信",))
        self.assertFalse(issues)
        self.assertEqual(log["selected_attempt"], 2)
        (_, _, log), prompts = self.revise({"73":chapter(73,"出门")})
        self.assertEqual(log["selected_attempt"], 1)
        self.assertEqual(len(prompts), 2)

    def test_punctuation_and_near_copy_across_batches(self):
        past=[chapter(71,"父亲拒绝借钱给他并收回了家中最后一张存折。"),
              chapter(72,"父亲拒绝借钱给他并收回了家中最后一张存折","另找住处")]
        ref=planned_handoff(past)
        self.assertEqual(len(ref["already_planned_once"]), 2)
        self.assertEqual(ref["latest"]["outcomes"], ["另找住处"])
        rows = _parse_rows({"chapters":[chapter(73,"父亲拒绝借钱给他并收回了家里最后一张存折"),
                                        chapter(74,"另找住处。")]},73,74)
        self.assertEqual(assess(rows,past)["repeated_events"],2)

    def test_three_identical_scene_anchors_repair_only_the_tail(self):
        rows = _parse_rows({"chapters":[
            chapter(61,"a",scene="医院病房"),
            chapter(62,"b",scene="医院病房"),
            chapter(63,"c",scene="医院病房"),
            chapter(64,"d",scene="医院病房"),
        ]},61,64)
        problems=assess(rows,[])["problems"]
        self.assertNotIn(61,problems)
        self.assertNotIn(62,problems)
        self.assertIn(63,problems)
        self.assertIn(64,problems)

    def test_sampling_does_not_change_reading_or_prose(self):
        for rid in ("actor", "reader", "writer", "volume-muse", "chapter-muse-fake"):
            self.assertFalse(planning_sampling(rid, []))
        first = planning_sampling("project.3.chapter-muse-71", ["甲"])
        self.assertEqual(first["temperature"], .86)
        self.assertEqual(first, planning_sampling("chapter-muse-71.retry", ["甲"]))
        self.assertNotEqual(first["seed"], planning_sampling("chapter-muse-72",["乙"])["seed"])
        for rid in ("outline-brief.61-66", "run.4.outline-expand.73-78.repair2"):
            self.assertEqual(planning_sampling(rid,[])["temperature"], .48)
