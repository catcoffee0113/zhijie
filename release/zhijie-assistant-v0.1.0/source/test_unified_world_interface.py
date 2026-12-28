import tempfile
import unittest

from multimind.knowledge197 import KnowledgeBase
from multimind.production import LitMindService
from multimind.world_interface import UnifiedWorldInterface


class _Lit:
    def inspect(self, texts):
        return [None], [dict(action="0", kind="0", time_code="0",
                              score=.9, spans=[], mentions=())]


class UnifiedWorldInterfaceTests(unittest.TestCase):
    def test_prepare_and_commit_are_the_world_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "interface-book")
            kb.fork("run")
            interface = UnifiedWorldInterface(
                kb, branch="run", litmind=LitMindService(_Lit()))
            snapshot = interface.snapshot(chapter=0, version=0)
            submission = interface.prepare(
                chapter=1, draft="新章。", claims=(), snapshot=snapshot)
            self.assertTrue(submission.validation["valid"])
            interface.commit(chapter=1, draft="新章。", submission=submission,
                             expected=0)
            self.assertEqual(kb.head("run"), 1)

    def test_reader_observation_rejects_string_arrays(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "reader-shape")
            kb.fork("run")
            interface = UnifiedWorldInterface(
                kb, branch="run", litmind=LitMindService(_Lit()))
            with self.assertRaises(TypeError):
                interface.read_source(
                    lambda snapshot, text, task: {"events": "错误"},
                    chapter=1, source_text="正文")

    def test_reader_full_chapter_is_encoded_into_litmind_input_pack(self):
        with tempfile.TemporaryDirectory() as directory:
            kb = KnowledgeBase(directory, "reader-input")
            kb.fork("run")
            interface = UnifiedWorldInterface(
                kb, branch="run", litmind=LitMindService(_Lit()))
            seen = []
            def reader(snapshot, source, task):
                return {"characters": ["甲"], "events": ["出现"],
                        "state_changes": [], "causal_links": [],
                        "rules": [], "open_threads": []}
            def encoder(source):
                seen.append(source)
                return {"full_chapter_embedding": source}
            pack = interface.build_litmind_input(
                reader=reader, encoder=encoder, chapter=1,
                source_text="甲走出门。乙在等他。", recent_context="上一章。")
            self.assertEqual(seen, ["甲走出门。乙在等他。"])
            self.assertEqual(pack.reader_observation["events"], ("出现",))
            self.assertEqual(pack.world_snapshot["head"], 0)


if __name__ == "__main__":
    unittest.main()
