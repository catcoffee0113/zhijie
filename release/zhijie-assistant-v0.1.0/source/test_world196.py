import json
import unittest
from concurrent.futures import ThreadPoolExecutor

from multimind.world196 import Evidence, WorldEngine


class World196Test(unittest.TestCase):
    def setUp(self):
        self.w = WorldEngine("demo")
        self.w.define_class("Container", "thing", components=("container", "open"), methods=("open",))
        self.w.define_class("Body", "thing", components=("body", "physical_state"))
        self.w.define_class("Relic", "thing", components=("durability",))
        self.ev = Evidence.from_text("demo", 1, 0, "开篇证据")

    def _people(self):
        tx = self.w.begin((1, 0), self.ev, "建卡")
        tx.create("p:one", "甲", "person")
        tx.create("p:two", "乙", "person")
        return tx

    def test_inherited_components_are_preserved(self):
        self.w.define_class("Bag", "Container", components=("transferable",), methods=("put",))
        self.w.define_class("BlueBag", "Bag", components=("colour",))
        tx = self._people()
        tx.create("box", "蓝包", "BlueBag", components={"open": False, "colour": "蓝"})
        tx.relate("box", "持有", "p:one").container("open", "p:one", "box")
        event = tx.commit()
        box = self.w.state.entity("box")
        self.assertEqual(box.kind, "事物")
        self.assertIs(box.component("container"), True)
        self.assertIs(box.component("open"), True)
        self.assertTrue(box.has_component("transferable"))
        self.assertIsNone(box.component("transferable"))
        self.assertEqual(self.w.factory.resolve("BlueBag").methods, ("open", "put"))
        self.assertEqual(event.version, 1)

    def test_unknown_transfer_target_is_rejected_without_write(self):
        tx = self._people()
        tx.create("relic", "戒指", "Relic", components={"durability": "完整"})
        tx.commit()
        tx = self.w.begin((2, 0), Evidence.from_text("demo", 1, 10, "递出戒指"), "错误交接")
        with self.assertRaisesRegex(ValueError, "unknown_entity"):
            tx.transfer("relic", "p:one", "p:missing")
        self.assertEqual(self.w.state.version, 1)
        self.assertEqual(self.w.state.active_relations("relic", "持有"), ())

    def test_unknown_initial_holder_requires_explicit_anchor(self):
        tx = self._people()
        tx.create("relic", "戒指", "Relic")
        tx.commit()
        tx = self.w.begin((2, 0), Evidence.from_text("demo", 1, 10, "甲拿到戒指"), "首次持有")
        with self.assertRaisesRegex(ValueError, "unknown_holder"):
            tx.transfer("relic", "p:one", "p:two")
        with self.assertRaisesRegex(ValueError, "transaction_closed"):
            tx.commit()
        self.w.begin((2, 0), Evidence.from_text("demo", 1, 10, "甲拿到戒指"), "确认持有").relate(
            "relic", "持有", "p:one").relate("relic", "所有者", "p:one").commit()
        self.w.begin((2, 1), Evidence.from_text("demo", 1, 15, "甲把戒指借给了乙"), "借出").transfer(
            "relic", "p:one", "p:two").commit()
        self.assertEqual(self.w.state.active_relations("relic", "持有")[0].object, "p:two")
        self.assertEqual(self.w.state.active_relations("relic", "所有者")[0].object, "p:one")

    def test_body_exchange_is_atomic_and_injury_stays_on_body(self):
        tx = self._people()
        tx.create("body:a", "身体甲", "Body", components={"body": True})
        tx.create("body:b", "身体乙", "Body", components={"body": True})
        tx.set_component("body:a", "physical_state", "左手包扎")
        tx.relate("p:one", "使用身体", "body:a")
        tx.relate("p:two", "使用身体", "body:b")
        tx.commit()
        tx = self.w.begin((2, 0), Evidence.from_text("demo", 2, 0, "两人交换身体"), "交换身体")
        tx.swap_bodies("p:one", "p:two")
        tx.commit()
        current = self.w.state.active_relations(predicate="使用身体")
        self.assertEqual({(r.subject, r.object) for r in current}, {("p:one", "body:b"), ("p:two", "body:a")})
        self.assertEqual(self.w.state.entity("body:a").component("physical_state"), "左手包扎")

    def test_private_component_and_reveal_are_separate(self):
        tx = self._people()
        tx.create("secret", "秘密", "thing", components={"秘密内容": "未公开"})
        tx.set_component("secret", "秘密内容", "甲知道", audience=("p:one",))
        event = tx.commit()
        self.assertFalse(self.w.state.visible("p:two").entities["secret"].has_component("秘密内容"))
        self.assertEqual(self.w.state.visible("p:one").entities["secret"].component("秘密内容"), "甲知道")
        tx = self.w.begin((2, 0), Evidence.from_text("demo", 2, 0, "甲告诉乙"), "告知")
        tx.reveal("p:two", event.id)
        tx.commit()
        self.assertIn(event.id, self.w.state.visible("p:two").known_events)

    def test_branch_and_replay_are_isolated(self):
        tx = self._people()
        tx.commit()
        branch = self.w.branch()
        tx = branch.begin((2, 0), Evidence.from_text("demo", 2, 0, "乙离开"), "分支")
        tx.set_component("p:two", "位置", "门外")
        tx.commit()
        self.assertEqual(self.w.state.version, 1)
        self.assertEqual(branch.state.version, 2)
        replay = branch.replay(1)
        self.assertEqual(replay.state.version, 1)
        self.assertIsNone(replay.state.entity("p:two").component("位置"))

    def test_transaction_proposal_replays_as_one_event(self):
        tx = self._people()
        tx.create("a", "甲的物品", "thing")
        tx.set_component("a", "位置", "桌面")
        state = tx.simulate()
        self.assertEqual(state.version, 1)
        self.assertEqual(state.entity("a").component("位置"), "桌面")
        tx.commit()
        self.assertEqual(self.w.state.version, 1)
        self.assertEqual(len(self.w.state.events), 1)

    def test_nested_values_and_history_are_immutable(self):
        original = {"记录": ["旧伤"]}
        tx = self._people().set_component("p:one", "病史", original)
        original["记录"].append("伪造")
        tx.commit()
        state = self.w.state
        self.assertEqual(state.entity("p:one").component("病史")["记录"], ("旧伤",))
        with self.assertRaises(TypeError):
            state.entities["x"] = None
        with self.assertRaises(TypeError):
            state.entity("p:one").component("病史")["记录"] = ()
        with self.assertRaises(TypeError):
            state.knowledge["p:one"] = set()
        self.assertEqual(self.w.replay().state, state)

    def test_private_identity_edges_and_quotes(self):
        tx = self._people()
        tx.create("letter", "密信", audience=("p:one",))
        tx.relate("letter", "持有", "p:one")
        tx.relate("p:one", "猜疑", "p:two", audience=("p:one",))
        tx.set_component("p:one", "表情", "微笑")
        tx.set_component("p:one", "意图", "试探", audience=("p:one",))
        tx.commit()
        self.w.begin((1, 1), self.ev, "仍保密").set_component("p:one", "意图", "隐藏").commit()
        other = self.w.state.visible("p:two")
        self.assertEqual(len(other.relations), 0)
        self.assertNotIn("letter", other.entities)
        self.assertFalse(other.entities["p:one"].has_component("意图"))
        self.assertEqual(other.entities["p:one"].component("表情"), "微笑")
        self.assertNotIn(self.ev.quote, repr(other))
        self.assertEqual(len(self.w.state.visible("p:one").relations), 2)

    def test_reveal_prevents_foreign_future_and_unknown_audiences(self):
        self._people().commit()
        fork = self.w.branch()
        event = fork.begin((2, 0), self.ev, "分支").create("x", "信").commit()
        tx = self.w.begin((2, 0), self.ev, "尝试越界")
        with self.assertRaisesRegex(ValueError, "unknown_event"):
            tx.reveal("p:one", event.id)
        with self.assertRaisesRegex(ValueError, "unknown_entity"):
            self.w.begin((2, 0), self.ev, "错误受众").set_component(
                "p:one", "证言", "不在场", audience=("nobody",))
        self.assertEqual(self.w.state.knowledge, {})

    def test_two_branches_have_distinct_events_and_registries(self):
        self._people().commit()
        a, b = self.w.branch(), self.w.branch()
        a.define_class("Potion", components=("magic",))
        x = a.begin((2, 0), self.ev, "路线甲").create("x", "药", "Potion").commit()
        y = b.begin((2, 0), self.ev, "路线乙").create("x", "瓶").commit()
        self.assertNotEqual(x.id, y.id)
        self.assertNotIn("Potion", b.factory.specs)
        self.assertNotIn("Potion", self.w.factory.specs)
        self.assertNotIn("x", self.w.state.entities)
        self.assertNotIn("Potion", a.replay(0).factory.specs)
        self.assertEqual(a.replay().state, a.state)
        self.assertEqual(WorldEngine.restore("demo", a.export_log()).state, a.state)

    def test_private_changes_do_not_erase_another_observers_last_knowledge(self):
        self._people().create("x", "信", components={"封口": "未拆"}).relate(
            "x", "持有", "p:one").commit()
        remembered = self.w.state.visible("p:two")
        tx = self.w.begin((2, 0), self.ev, "甲私下拆信并将信藏起")
        tx.set_component("x", "封口", "已拆", audience=("p:one",))
        tx.end_relation("x", "持有", "p:one", audience=("p:one",)).commit()
        self.assertEqual(self.w.state.entity("x").component("封口"), "已拆")
        self.assertEqual(self.w.state.visible("p:one").relations, {})
        other = self.w.state.visible("p:two")
        self.assertEqual(remembered.entities, other.entities)
        self.assertEqual(remembered.relations, other.relations)
        self.assertEqual(self.w.replay().state.visible("p:two"), other)
        self.w.begin((3, 0), self.ev, "乙收到信").relate("x", "持有", "p:two").commit()
        self.assertEqual(list(self.w.state.visible("p:two").relations), [("x", "持有", "p:two")])

    def test_composite_item_state_is_local_to_the_piece(self):
        t = self._people().create("pair", "玉佩")
        for k in ("a", "b"):
            t.create(k, "半块玉").relate(k, "部件属于", "pair")
        t.set_component("a", "损坏", True).commit()
        self.assertIsNone(self.w.state.entity("b").component("损坏"))
        self.assertIsNone(self.w.state.entity("pair").component("损坏"))
        with self.assertRaisesRegex(ValueError, "part_cycle"):
            self.w.begin((1, 1), self.ev, "循环归属").relate("pair", "部件属于", "a").commit()
        self.assertEqual(self.w.state.version, 1)

    def test_failed_action_cancels_entire_transaction(self):
        self._people().create("x", "包").relate("x", "持有", "p:two").commit()
        before = self.w.state
        tx = self.w.begin((2, 0), self.ev, "假交接")
        tx.set_component("x", "颜色", "红色")
        with self.assertRaisesRegex(ValueError, "wrong_holder"):
            tx.transfer("x", "p:one", "p:two")
        with self.assertRaisesRegex(ValueError, "transaction_closed"):
            tx.commit()
        self.assertIs(before, self.w.state)

    def test_rollback_and_concurrent_version_check(self):
        self._people().commit()
        def make(label):
            return self.w.begin((1, 1), self.ev, label).create("x", label)
        tx = make("取消")
        tx.simulate()
        tx.rollback()
        with self.assertRaisesRegex(ValueError, "transaction_closed"):
            tx.commit()
        contenders = [make(str(i)) for i in range(8)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [pool.submit(t.commit) for t in contenders]
        errors = [str(r.exception()) for r in results if r.exception()]
        self.assertEqual(errors, ["stale_transaction"] * 7)
        self.assertEqual(self.w.state.version, 2)

    def test_unknown_unchanged_fields_and_repeated_mention(self):
        self._people().create("a", "戒指").create("b", "戒指").commit()
        self.w.begin((2, 0), self.ev, "新增能力").set_component("a", "自主意识", True).commit()
        self.assertFalse(self.w.state.entity("b").has_component("自主意识"))
        with self.assertRaisesRegex(ValueError, "component_precondition"):
            self.w.begin((2, 1), self.ev, "基于错误前态").set_component(
                "a", "自主意识", True, expected=False)
        with self.assertRaisesRegex(ValueError, "identity_collision"):
            self.w.begin((2, 1), self.ev, "重复建卡").create("a", "戒指")

    def test_no_silent_overwrite_of_unique_relations(self):
        self._people().create("body", "躯体", "Body").create("x", "盒").relate(
            "p:one", "使用身体", "body").relate("x", "持有", "p:one").commit()
        for args, error in [
            (("p:two", "使用身体", "body"), "body_in_use"),
            (("p:two", "使用身体", "x"), "invalid_body"),
            (("x", "持有", "p:two"), "relation_conflict"),
            (("p:one", "持有", "p:two"), "wrong_entity_kind"),
        ]:
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, error):
                self.w.begin((2, 0), self.ev, "冲突").relate(*args)

    def test_passengers_and_cargo_follow_boat_until_disembarkation(self):
        tx = self._people().create("boat", "小船", components={"carrier": True})
        tx.create("river", "江心", "place").create("dock", "码头", "place")
        tx.create("x", "包").relate("x", "持有", "p:one").relate("boat", "位于", "river")
        for p in ("p:one", "p:two"):
            tx.relate(p, "乘坐", "boat")
        tx.commit()
        self.w.begin((2, 0), self.ev, "靠岸").move("boat", "river", "dock").commit()
        self.assertEqual(self.w.state.location("x"), "dock")
        self.assertEqual(len(self.w.state.active_relations(predicate="乘坐")), 2)
        self.w.begin((2, 1), self.ev, "甲上岸").end_relation("p:one", "乘坐", "boat").relate(
            "p:one", "位于", "dock").commit()
        self.w.begin((3, 0), self.ev, "离岸").move("boat", "dock", "river").commit()
        self.assertEqual(self.w.state.location("x"), "dock")
        self.assertEqual(self.w.state.location("p:two"), "river")
        self.assertEqual(self.w.replay(1).state.location("x"), "river")

    def test_capacity_cycle_method_and_type_safety(self):
        self.w.define_class("Chest", "Container", methods=("close", "put", "take"))
        tx = self._people().create("box", "箱子", "Chest", components={"open": False, "capacity": 1})
        tx.create("x", "戒指").create("bag", "小包", "Container")
        for ident in ("box", "x", "bag"):
            tx.relate(ident, "持有", "p:one")
        tx.commit()
        def new():
            return self.w.begin((2, 0), self.ev, "尝试")
        with self.assertRaisesRegex(ValueError, "method_not_allowed"):
            new().container("put", "p:one", "bag", "x")
        with self.assertRaisesRegex(ValueError, "box_not_open"):
            new().container("put", "p:one", "box", "x")
        with self.assertRaisesRegex(ValueError, "capacity_exceeded"):
            new().container("open", "p:one", "box").container("put", "p:one", "box", "x").container(
                "put", "p:one", "box", "bag").commit()
        self.assertIs(self.w.state.entity("box").component("open"), False)
        with self.assertRaisesRegex(ValueError, "spatial_cycle"):
            new().end_relation("box", "持有", "p:one").end_relation("bag", "持有", "p:one").relate(
                "bag", "置于", "box").relate("box", "置于", "bag").commit()
        new().container("open", "p:one", "box").container("put", "p:one", "box", "x").commit()
        self.w.begin((3, 0), self.ev, "取出").container("take", "p:one", "box", "x").commit()
        self.assertEqual(self.w.state.active_relations("x")[0].object, "p:one")

    def test_source_order_and_evidence_binding(self):
        ev = Evidence.from_text("demo", 2, 1, "乙", "甲乙")
        ev.verify("甲乙")
        with self.assertRaisesRegex(ValueError, "evidence_mismatch"):
            ev.verify("丙乙")
        with self.assertRaisesRegex(ValueError, "evidence_mismatch"):
            Evidence.from_text("demo", 2, 0, "乙", "甲乙")
        with self.assertRaisesRegex(ValueError, "wrong_book"):
            WorldEngine("other").begin((1, 0), ev, "错误作品")
        self.w.begin((1, 0), ev, "观察").create("x", "信").commit()
        with self.assertRaisesRegex(ValueError, "event_order"):
            self.w.begin((1, 0), ev, "重复")
        with self.assertRaisesRegex(ValueError, "chapter_order"):
            self.w.begin((1, 1), self.ev, "倒退").create("y", "伞").commit()

    def test_log_reload_and_corruption(self):
        init = self._people().create("box", "盒", "Container").commit()
        self.w.begin((2, 0), self.ev, "获知").reveal("p:one", init.id).commit()
        log = json.loads(json.dumps(self.w.export_log()))
        fresh = WorldEngine.restore("demo", log)
        self.assertEqual(fresh.state, self.w.state)
        self.assertEqual(fresh.export_log(), log)
        with self.assertRaisesRegex(ValueError, "wrong_book"):
            WorldEngine.restore("other", log)
        log["payload"]["events"][0]["label"] = "篡改"
        with self.assertRaisesRegex(ValueError, "log_checksum"):
            WorldEngine.restore("demo", log)


if __name__ == "__main__":
    unittest.main()
