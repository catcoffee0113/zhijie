"""Offline, synthetic regressions for the second LitMind world stage."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
import sqlite3
import tempfile
import unittest

from multimind.knowledge197 import KnowledgeBase
from multimind.timeline197 import Change, Entry, Memory
from multimind.world196 import Evidence, WorldEngine


ALL = ("a", "b")
TEXT = "相见。说起雨夜。门外传来敲击声。"


def evidence(n=1, quote="相见。", book="甲书"):
    return Evidence.from_text(book, n, TEXT.index(quote), quote, TEXT)


def card(i, kind="人物", audience=ALL, label=None):
    return Change(i, kind, label or i.upper(), "entity", audience, True)


def edge(s, key, o, **kwargs):
    return Change(s, key, o, "relation", **kwargs)


def base():
    return Entry(evidence(), 0, (card("a"), card("b"), card("x", "事物")))


class World197(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = tmp.name
        self.db = KnowledgeBase(self.directory, "甲书")

    def add(self, *records, n=1, branch="original"):
        return self.db.append(n, TEXT, records, expected=n - 1, branch=branch)

    def view(self, t=100, n=1, who=None, **kwargs):
        return self.db.view(chapter=n, story=t, role=kwargs.pop("role", "actor" if who else "world"),
                            actor=who, **kwargs)

    def test_four_boundaries_and_separate_knowledge_time(self):
        self.add(base())
        source = evidence(2, "门外传来敲击声。")
        self.add(Entry(source, 5, (Change("x", "伤痕", "旧", audience=ALL,
                                        reader=True, acquired=(("b", 13),)),)), n=2)
        self.assertIsNone(self.view(100, 1, "b").value("x", "伤痕"))
        self.assertIsNone(self.view(100, 2, "b", offset=source.end-1).value("x", "伤痕"))
        self.assertIsNone(self.view(4, 2).value("x", "伤痕"))
        self.assertEqual(self.view(5, 2, "a").value("x", "伤痕"), "旧")
        self.assertIsNone(self.view(12, 2, "b").value("x", "伤痕"))
        data = self.view(13, 2, "b", offset=source.end).packet()["entities"]
        self.assertEqual(data["x"]["components"]["伤痕"], dict(value="旧", as_of=5, learned=13))
        for params in (dict(version=1), dict(version=3), dict(offset=len(TEXT)+1)):
            with self.assertRaisesRegex(ValueError, "outside_read_boundary"):
                self.view(13, 2, **params)

    def test_late_flashback_no_rewrite(self):
        self.add(base(), Entry(evidence(), 20, (Change("a", "态度", "倾诉"),)))
        old = self.view().packet()
        self.add(Entry(evidence(2), 3, (Change("a", "态度", "隐瞒"),)), n=2)
        self.assertIsNone(self.view(3, 1).value("a", "态度"))
        self.assertEqual(self.view(3, 2).value("a", "态度"), "隐瞒")
        self.assertEqual(self.view(20, 2).packet(), old)
        self.assertEqual(self.view(20, 1, version=1).packet(), old)

    def test_unknown_time_not_current_truth(self):
        self.add(base(), Entry(evidence(), None, (Change("x", "完好", False, audience=ALL, reader=True),)))
        self.assertEqual(len(self.view().pending), 1)
        self.assertIsNone(self.view().value("x", "完好"))
        self.assertEqual(self.view(who="b").pending, [])
        self.assertEqual(self.view(role="reader").pending, [])

    def test_known_time_can_still_be_unverified(self):
        disputed = Entry(evidence(), 3, (Change("x", "完好", True, audience=ALL, reader=True),),
                         pending_id="check-x")
        self.add(base(), disputed)
        self.db.fork("另线")
        for view in (self.view(), self.view(who="b"), self.view(role="reader")):
            self.assertIsNone(view.value("x", "完好"))
        self.assertEqual(len(self.view().pending), 1)
        self.assertNotIn("check-x", str(self.view(who="b").packet()))
        resolved = Entry(evidence(2), 3, (Change("x", "完好", False, audience=("a",)),), resolves=("check-x",))
        self.add(resolved, n=2)
        self.assertFalse(self.view(n=2).value("x", "完好"))
        self.assertIsNone(self.view(n=2, who="b").value("x", "完好"))
        self.assertEqual(self.view(n=2).pending, [])
        self.assertEqual(len(self.view(n=2, offset=0).pending), 1)
        self.assertEqual(len(self.view(n=1, branch="另线").pending), 1)
        trail = self.db.trace("x", "完好", chapter=2, story=3)
        self.assertEqual([r["evidence"]["chapter"] for r in trail], [1, 2])
        self.assertNotIn("quote", trail[0]["evidence"])
        self.assertEqual(trail[-1]["resolves"], [trail[0]["pending_id"]])
        self.assertEqual(self.db.trace("x", "完好", chapter=2, story=3, offset=0), trail[:1])

    def test_invalid_resolution_keeps_pending(self):
        self.add(base(), Entry(evidence(), None, (Change("x", "损坏", True),), pending_id="p"))
        for key, name, error in (("完好", "p", "unrelated_resolution"), ("损坏", "other", "unknown_pending")):
            with self.assertRaisesRegex(ValueError, error):
                self.add(Entry(evidence(2), 6, (Change("x", key, False),), resolves=(name,)), n=2)
        self.assertEqual(self.db.head(), 1)
        self.assertEqual(len(self.view().pending), 1)

    def test_unverified_identity_is_not_a_graph_node(self):
        self.add(base(), Entry(evidence(), 2, (card("y", "事物"),), pending_id="rumor"))
        self.assertNotIn("y", self.view().entities)
        with self.assertRaisesRegex(ValueError, "unknown_entity"):
            self.add(Entry(evidence(2), 3, (edge("y", "持有", "b"),)), n=2)

    def test_expiration_preserves_damage_without_resurrection(self):
        self.add(base(), Entry(evidence(), 1, (Change("a", "体感", "冷"), Change("x", "破损", True),
                                               edge("x", "持有", "a"))),
                 Entry(evidence(), 2, (Change("a", "体感", "热", until=5),
                                       edge("x", "持有", "b", until=5))))
        self.assertEqual(self.view(4).targets("x", "持有"), ("b",))
        self.assertEqual(self.view(4).value("a", "体感"), "热")
        self.assertIsNone(self.view(5).value("a", "体感"))
        self.assertEqual(self.view(5).targets("x", "持有"), ())
        self.assertTrue(self.view(5).value("x", "破损"))

    def test_later_evidence_does_not_end_fact_early(self):
        self.add(base(), Entry(evidence(), 1, (edge("x", "持有", "a", audience=ALL),)))
        old = self.view(who="b").packet()
        self.add(Entry(evidence(2), 7, (edge("x", "持有", "a", end=True, audience=("a",)),
                                        Change("x", "损坏", True, audience=("a",)))), n=2)
        self.assertEqual(self.view(90, 1).targets("x", "持有"), ("a",))
        self.assertEqual(self.view(90, 2, "a").targets("x", "持有"), ())
        self.assertEqual(self.view(90, 2, "b").packet(), old)

    def test_hearsay_disbelief_correction_and_retraction(self):
        messages = [Memory("b", mode, "x", "完好", value, t, about=1, speaker="a" if t == 2 else None)
                    for t, mode, value in ((2, "听闻", True), (3, "相信", True), (4, "怀疑", True),
                                           (5, "撤回", True), (6, "亲历", False), (6, "相信", False))]
        self.add(base(), Entry(evidence(), 1, (Change("x", "完好", False),), messages))
        self.assertIsNone(self.view(2, who="b").stance("x", "完好"))
        self.assertTrue(self.view(3, who="b").stance("x", "完好").value)
        self.assertEqual(self.view(4, who="b").stance("x", "完好").mode, "怀疑")
        self.assertIsNone(self.view(5, who="b").stance("x", "完好"))
        self.assertFalse(self.view(6, who="b").stance("x", "完好").value)
        self.assertEqual(self.view(6, who="b").memories, messages)
        self.assertFalse(self.view(3).value("x", "完好"))
        self.assertEqual(self.view(who="a").memories, [])

    def test_dream_hypothesis_and_plans_are_private(self):
        modes = ("梦境", "推测", "意图", "待核")
        self.add(base(), Entry(evidence(), 1, memories=tuple(
            Memory("a", mode, "x", "交付", "已完成", 2, about=10) for mode in modes)))
        self.assertIsNone(self.view().value("x", "交付"))
        self.assertEqual(len(self.view(who="a").memories), 4)
        self.assertEqual(self.view(who="a").stance("x", "交付").mode, "待核")
        self.assertEqual(self.view(role="reader").memories, [])
        self.assertEqual(self.view(who="b").memories, [])

    def test_hidden_identity_and_packet(self):
        private = (Change("masked", "人物", "隐藏身份", "entity", ("a",)),
                   edge("x", "持有", "masked", audience=ALL),
                   Change("x", "秘密", "机密", reader=True))
        self.add(base(), Entry(evidence(quote="门外传来敲击声。"), 5, private,
                               (Memory("b", "听闻", "x", "代号", "暗语", 5, speaker="masked"),),
                               origin="private-event"))
        data = json.dumps(self.view(who="b").packet(), ensure_ascii=False)
        for hidden in ("隐藏身份", "masked", "暗语", "门外", "private-event", "秘密", "audience", "version", "digest"):
            self.assertNotIn(hidden, data)
        self.assertEqual(self.view(who="a").targets("x", "持有"), ("masked",))
        self.assertEqual(self.view(role="reader").value("x", "秘密"), "机密")
        self.assertNotIn("门外传来".encode(), self.db.path.read_bytes())

    def test_invalid_temporal_and_role_requests(self):
        self.add(base())
        for fn in (lambda: self.view(who="a", role="world"), lambda: self.view(role="actor"),
                   lambda: self.view(who="x"), lambda: self.view(-1), lambda: self.view(True),
                   lambda: Change("a", "物品", "锁", audience=("*",)),
                   lambda: Entry(evidence(), 3, (Change("a", "冷", True, until=3),)),
                   lambda: Entry(evidence(), 3, (Change("a", "冷", True, audience=ALL, acquired=(("b", 2),)),)),
                   lambda: Memory("a", "亲历", "x", "完好", True, 1, about=2)):
            with self.assertRaises(ValueError):
                fn()

    def test_premature_memory(self):
        with self.assertRaisesRegex(ValueError, "premature_memory"):
            self.add(replace(base(), story=5), Entry(evidence(), 1, memories=(Memory("a", "听闻", "x", "外形", "圆", 2),)))

    def test_atomic_body_swap(self):
        self.add(base(), Entry(evidence(), 1, (
            card("y", "事物"), card("bed", "地点"), Change("x", "body", True), Change("y", "body", True),
            Change("x", "左手", "伤", audience=ALL), edge("x", "位于", "bed", audience=ALL),
            edge("a", "使用身体", "x", audience=ALL), edge("b", "使用身体", "y", audience=ALL)),
            (Memory("a", "梦境", "a", "梦", "追逐", 1),)))
        self.add(Entry(evidence(2), 2, (
            edge("a", "使用身体", "x", end=True, audience=ALL), edge("b", "使用身体", "y", end=True, audience=ALL),
            edge("a", "使用身体", "y", audience=ALL), edge("b", "使用身体", "x", audience=ALL))), n=2)
        self.assertEqual(self.view(2, 2, offset=0).location("a"), "bed")
        self.assertEqual(self.view(2, 2, "b").location("b"), "bed")
        self.assertEqual(self.view(2, 2, "b").value("x", "左手"), "伤")
        self.assertIsNone(self.view(2, 2).value("y", "左手"))
        self.assertEqual(self.view(2, 2, "b").memories, [])
        self.assertEqual(self.view(2, 2, "a").memories[0].mode, "梦境")

    def test_world196_delta(self):
        engine = WorldEngine("甲书")
        tx = engine.begin((1, 0), evidence(), "开头")
        first = tx.create("a", "甲", "person", components={"旧": "仍在"}).commit()
        tx = engine.begin((2, 0), evidence(2), "新记录")
        second = tx.set_component("a", "新", 2, audience=("a",)).commit()
        self.add(Entry.from_event(first, 1, witnesses=("a",)))
        change = Entry.from_event(second, 8, witnesses=())
        self.assertEqual(len(change.changes), 1)
        self.add(change, n=2)
        self.assertEqual(self.view(n=2, who="a").packet()["entities"]["a"]["components"]["旧"]["as_of"], 1)
        self.assertEqual(self.view(n=2, who="a").value("a", "新"), 2)

    def test_empty_chapter_sealed_and_retries(self):
        self.assertEqual(self.add(base(), base()), 1)
        self.assertEqual(self.add(n=2), 2)
        self.assertEqual(self.add(replace(base(), origin="another-request")), 1)
        self.assertEqual(self.db.head(), 2)
        self.assertEqual(self.view(n=1).packet(), self.view(n=2).packet())
        with self.assertRaisesRegex(ValueError, "chapter_already_sealed"):
            self.add()
        with self.assertRaisesRegex(ValueError, "stale_version"):
            self.db.append(3, TEXT, (), expected=1)
        with self.assertRaisesRegex(ValueError, "chapter_gap"):
            self.db.append(4, TEXT, (), expected=2)

    def test_wrong_source_and_unstructured_input(self):
        for source in (evidence(2), evidence(book="乙书"), replace(evidence(), digest=""),
                       Evidence.from_text("甲书", 1, 0, "相见。", TEXT+"别处")):
            with self.assertRaises(ValueError):
                self.add(replace(base(), evidence=source))
        with self.assertRaises(TypeError):
            self.add("这段未经核验")
        self.assertEqual(self.db.head(), 0)

    def test_atomic_failure_and_retry(self):
        with self.assertRaisesRegex(ValueError, "invalid_body"):
            self.add(base(), Entry(evidence(), 1, (edge("a", "使用身体", "x"),)))
        self.assertEqual(self.db.head(), 0)
        self.assertEqual(self.add(base()), 1)

    def test_contradiction_at_same_tick_rolls_back(self):
        self.add(base(), Entry(evidence(), 3, (edge("x", "持有", "a"), Change("a", "状态", "醒"))))
        for c in (edge("x", "持有", "b"), Change("a", "状态", "睡")):
            with self.assertRaisesRegex(ValueError, "simultaneous_conflict"):
                self.add(Entry(evidence(2), 3, (c,)), n=2)
        self.assertEqual(self.db.head(), 1)

    def test_same_tick_cannot_hide_owner_conflict_with_an_end(self):
        self.add(base(), Entry(evidence(), 3, (edge("x", "持有", "a"),)))
        for holder in ("a", "b"):
            with self.assertRaisesRegex(ValueError, "simultaneous_conflict"):
                self.add(Entry(evidence(2), 3, (edge("x","持有",holder,end=True),
                                               edge("x","持有","b"))), n=2)
        self.assertEqual(self.db.head(), 1)

    def test_backfill_rechecks_future_and_expirations(self):
        self.add(base(), Entry(evidence(), 6, (Change("x", "open", True),)))
        with self.assertRaisesRegex(ValueError, "locked_open"):
            self.add(Entry(evidence(2), 2, (Change("x", "locked", True),)), n=2)
        self.assertEqual(self.db.head(), 1)
        with self.assertRaisesRegex(ValueError, "invalid_body"):
            self.add(Entry(evidence(2), 10, (Change("x", "body", True, until=15), edge("a", "使用身体", "x"))), n=2)
        self.assertEqual(self.db.head(), 1)

    def test_parallel_writers(self):
        self.add(base())
        def write(i):
            try:
                other = KnowledgeBase(self.directory, "甲书")
                return other.append(2, TEXT, (Entry(evidence(2), 4, (Change("a", "提案", i),)),), expected=1)
            except ValueError as e:
                return str(e)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(write, range(8)))
        self.assertEqual(results.count(2), 1)
        self.assertEqual(results.count("chapter_already_sealed"), 7)
        self.assertEqual(self.view(n=2).value("a", "提案"), results.index(2))
        self.db.audit()

    def test_fork_replay_and_book_isolation(self):
        self.add(base())
        self.add(Entry(evidence(2), 2, (Change("x", "方向", "北"),)), n=2)
        self.db.fork("西行", version=1)
        self.add(Entry(evidence(2), 2, (Change("x", "方向", "西"),)), n=2, branch="西行")
        self.db.fork("小路", parent="西行")
        self.add(Entry(evidence(3), 3, (Change("x", "方向", "南"),)), n=3, branch="西行")
        self.assertEqual(self.view(n=2, branch="小路").value("x", "方向"), "西")
        self.assertEqual(self.view(n=2).value("x", "方向"), "北")
        self.assertEqual(self.db.head("小路"), 2)
        self.assertEqual(self.db.head("西行"), 3)
        resumed = KnowledgeBase(self.directory, "甲书")
        self.assertEqual(self.db.audit("小路"), resumed.audit("小路"))
        self.assertEqual(self.db.audit(), resumed.audit())
        self.assertNotEqual(self.db.audit("小路"), self.db.audit())
        other = KnowledgeBase(self.directory, "乙书")
        self.assertNotEqual(other.path, self.db.path)
        self.assertEqual(other.head(), 0)
        with self.assertRaisesRegex(ValueError, "unknown_branch"):
            other.head("西行")
        with self.assertRaisesRegex(ValueError, "future_version"):
            self.db.fork("未来", version=4)

    def test_tampered_index_detected(self):
        self.add(base())
        with closing(sqlite3.connect(self.db.path)) as db, db:
            db.execute("UPDATE event SET finish=0")
        with self.assertRaisesRegex(ValueError, "event_index"):
            self.db.audit()

    def test_tampered_payload_detected(self):
        self.add(base())
        with closing(sqlite3.connect(self.db.path)) as db, db:
            db.execute("""UPDATE event SET payload=replace(payload,'reviewed','altered')""")
        with self.assertRaisesRegex(ValueError, "chapter_integrity"):
            self.db.audit()


if __name__ == "__main__":
    unittest.main()
