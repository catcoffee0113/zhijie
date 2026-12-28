"""V4 failure-path tests. Real file stores and coordinator, deterministic offline roles."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from demo_genesis_v4 import build_production_coordinator, SyntheticV4Roles, GenesisV4, _spring_brief, _make_original_project
from test_genesis_v4 import _long_prose


def request(n=2):
    return dict(trigger_id="trig_flower_market",target_chapter=n,target_outline_id=f"v1.ch.{n:03d}",
                question="花市外围路引验印子规则与远方牙人设定是什么？",required_for="核验花市路引",
                references=["trig_flower_market","山驿公房"],fallback="按普通路引核验")


def meetings(roles):
    return [c for c in roles.calls if "world_delta" in c["schema"].get("properties", {})]


class TestGenesisRepairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = tempfile.TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.template = _make_original_project(Path(work.name), name="原创离线复核")
        g = GenesisV4(cls.template)
        g.create_brief(**_spring_brief())
        roles = SyntheticV4Roles(volume_end_chapter=8)
        run = g.start_genesis(seed="迁徙兽群与春券次序", extra_budget=2)
        run = g.continue_genesis(run["id"], roles)
        opening = g.compile_opening(run["id"], roles)
        g.adopt_opening(opening["id"])
        with redirect_stdout(io.StringIO()):
            g.generate_volume_outline("v1", roles)
        g.begin_volume("v1")

    def fresh(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        g = GenesisV4(shutil.copytree(self.template, Path(work.name) / "book"))
        roles = SyntheticV4Roles(volume_end_chapter=8)
        _, co = build_production_coordinator(g, roles)
        return g, roles, co

    def test_interrupted_handoffs(self):
        for method, expected in (("record_result", 1), ("_register_bound_request", 2)):
            with self.subTest(method=method):
                g, r, co = self.fresh()
                r.plan_world_requests = [request()]
                with patch.object(g, method, side_effect=OSError("power loss")):
                    with self.assertRaisesRegex(OSError, "power loss"):
                        g.run_original_chapter(co, r)
                self.assertEqual(g.knowledge_base().head(), 1)
                self.assertEqual(g.rolling().next_chapter, expected)
                self.assertEqual(len(g.knowledge_base().pending_handoffs()), 1)
                reboot = GenesisV4(g.project)
                self.assertEqual(reboot.rolling().next_chapter, 2)
                self.assertEqual(reboot.knowledge_base().pending_handoffs(), [])
                self.assertEqual(len(reboot.v4_world_requests(status="open")), 1)
                reboot.process_world_requests(r)
                again = GenesisV4(g.project)
                self.assertEqual(again.current()[0], 2)
                self.assertEqual(len(again.v4_world_requests()), 1)
                self.assertEqual(sum(c["role"] == "writer" for c in r.calls), 1)

    def test_failed_immediate_meeting_can_resume_without_fallback(self):
        g, r, co = self.fresh()
        r.plan_world_requests = [request(1)]
        real_ask = r.ask

        def incomplete(*args, **kwargs):
            reply = real_ask(*args, **kwargs)
            if "world_delta" in reply:
                reply.pop("updated_beats", None)
            return reply

        with patch.object(r, "ask", side_effect=incomplete):
            result = g.run_original_chapter(co, r)
        self.assertTrue(result.error)
        self.assertEqual(len(meetings(r)), 1)
        self.assertFalse(any(c["role"] == "writer" for c in r.calls))
        self.assertEqual(g.knowledge_base().head(), 0)
        self.assertFalse(g.v4_world_requests())
        self.assertFalse(g.world_deepening_requests())
        result = g.run_original_chapter(co, r)
        self.assertEqual(result.committed_version, 1, result.error)

    def test_coalesce_urgent_questions_and_retain_future_request(self):
        g, r, co = self.fresh()
        other = dict(request(1), question="外乡人的保人制度如何运作？", trigger_id="other")
        r.plan_world_requests = [request(1), request(1), other, request(3)]
        result = g.run_original_chapter(co, r)
        self.assertEqual(result.committed_version, 1, result.error)
        self.assertEqual(len(meetings(r)), 1)
        self.assertIn(other["question"], meetings(r)[0]["prompt"])
        self.assertEqual(sum(c["role"] == "writer" for c in r.calls), 1)
        done, later = g.v4_world_requests()
        self.assertEqual(len(done["related_questions"]), 1)
        self.assertEqual(later["target_outline_number"], 3)
        self.assertEqual(later["status"], "open")

    def test_wrong_trigger_does_not_poison_resume_cache(self):
        g, r, co = self.fresh()
        r.plan_world_requests = [request()]
        self.assertEqual(g.run_original_chapter(co, r).committed_version, 1)
        real_ask = r.ask

        def wrong_trigger(*args, **kwargs):
            reply = real_ask(*args, **kwargs)
            if "resolved_trigger_id" in reply:
                reply["resolved_trigger_id"] = "wrong_trigger"
            return reply

        with patch.object(r, "ask", side_effect=wrong_trigger):
            with self.assertRaisesRegex(ValueError, "world_request_trigger_mismatch"):
                g.process_world_requests(r)
        self.assertEqual(g.current()[0], 1)
        restored = GenesisV4(g.project)
        self.assertEqual(len(restored.v4_world_requests(status="open")), 1)
        restored.process_world_requests(r)
        self.assertEqual(restored.current()[0], 2)
        self.assertEqual(len(restored.v4_world_requests(status="open")), 0)

    def test_conflicting_delta_replay(self):
        g, r, co = self.fresh()
        r.plan_world_requests = [request()]
        self.assertEqual(g.run_original_chapter(co, r).committed_version, 1)
        req = g.v4_world_requests(status="open")[0]
        g.process_world_requests(r)
        version = g.current()[0]
        with self.assertRaisesRegex(ValueError, "world_request_already_resolved"):
            g.apply_world_delta(req["request_id"], dict(resolved_trigger_id=req["trigger_id"],
                added_sub_rules=[dict(content="改写花市规矩", rule_id="extra", disclosure="public")]))
        self.assertEqual(g.current()[0], version)
        self.assertNotIn("改写花市规矩", g.foundation()["world_rules"])

    def test_insert_uses_outline_cursor(self):
        g, r, co = self.fresh()
        real_ask = r.ask

        def insert(*args, **kwargs):
            reply = real_ask(*args, **kwargs)
            if "outline_decision" in reply:
                reply["outline_decision"]["action"] = "insert"
            return reply

        with patch.object(r, "ask", side_effect=insert):
            self.assertEqual(g.run_original_chapter(co, r).committed_version, 1)
        self.assertEqual((g.rolling().next_chapter, g.rolling().outline_cursor), (2, 1))
        r.plan_world_requests = [request(2)]
        self.assertEqual(g.run_original_chapter(co, r).committed_version, 2)
        self.assertFalse(meetings(r))
        self.assertEqual(len(g.v4_world_requests(status="open")), 1)

    def test_exhaustion_before_inference(self):
        g, r, co = self.fresh()
        for chapter in range(1, 9):
            self.assertEqual(g.run_original_chapter(co, r).committed_version, chapter)
        r.calls.clear()
        with self.assertRaisesRegex(ValueError, "volume_finished"):
            g.run_original_chapter(co, r)
        self.assertEqual((g.knowledge_base().head(), g.rolling().next_chapter), (8, 9))
        self.assertFalse(r.calls)

    def test_private_prompts_and_definition_history(self):
        g, r, co = self.fresh()
        r.plan_world_requests = [request()]
        self.assertEqual(g.run_original_chapter(co, r).committed_version, 1)
        g.process_world_requests(r)
        r.calls.clear()
        r.plan_world_requests = []
        self.assertEqual(g.run_original_chapter(co, r).committed_version, 2)
        for text in ("SECRET_RULE", "秦掌柜"):
            self.assertEqual({c["role"] for c in r.calls if text in c["prompt"]}, {"author"})
        quote = "秦掌柜终于现身山驿廊下，亮出花市牙行木牌核验了路引。"
        r.writer_draft_override = _long_prose(3, quote)
        r.binder_claims_override = [dict(subject="秦掌柜", kind="component", key="status",
            value="现身核验路引", quote=quote, audience=["林栖", "阿禾"], reader=True,
            materiality="major", epistemic="fact")]
        before = g.active_definition(chapter=2).to_dict()
        self.assertIn("broker_qin", before["staged_entities"])
        self.assertEqual(g.run_original_chapter(co, r).committed_version, 3)
        after = GenesisV4(g.project).active_definition(chapter=2).to_dict()
        self.assertEqual(before, after)
        self.assertIn("broker_qin", g.active_definition(chapter=3).entities)

    def test_same_name_different_projects(self):
        g, r, co = self.fresh()
        other, r2, co2 = self.fresh()
        self.assertEqual(g.book, other.book)
        with self.assertRaisesRegex(ValueError, "coordinator_project_mismatch"):
            g.run_original_chapter(co2, r2)
        co.narrative_slice_provider = other.narrative_slice
        with self.assertRaisesRegex(ValueError, "coordinator_project_mismatch"):
            g.run_original_chapter(co, r)
        self.assertEqual((g.knowledge_base().head(), other.knowledge_base().head()), (0, 0))
        self.assertFalse(r.calls or r2.calls)

    def test_short_draft_no_rewrite_and_legacy_plan_format(self):
        g, r, co = self.fresh()
        r.writer_draft_override = "林栖把春券递给了阿禾。"
        result = g.run_original_chapter(co, r)
        self.assertEqual(sum(c["role"] == "writer" for c in r.calls), 1)
        self.assertNotIn("world_requests", result.plan.to_dict())
