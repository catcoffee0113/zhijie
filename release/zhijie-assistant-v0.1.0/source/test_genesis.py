"""Offline fixture. These data never enter an actual creative meeting."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from multimind.genesis import Genesis, opening, shortage
from multimind.genesis.world import world_view
from multimind.production.narrative import VolumePlan


SEED = "假如春天是一种动物，春天是否也会灭绝？"


class Scripted:
    def __init__(self):
        self.requests = []
        self.fail = None
        self.expansion = False
        self.bad = False

    def ask(self, role, rid, task, schema, limit):
        self.requests.append((role, task))
        if role == self.fail:
            raise TimeoutError(role)
        if role == "muse":
            return dict(routes=[dict(mechanism=x, cost="由牧民承担", everyday="改变播期")
                                for x in ("迁徙催芽","蜕皮改变温度")])
        if role == "actor":
            return dict(positions=[dict(identity=x, interest="越冬", action=a)
                                   for x,a in (("牧人","封路"),("农民","引路"))])
        if role == "audience":
            return dict(attraction="期待看到两种历法", concern="主人公缺少选择")
        if role == "verifier":
            return dict(tensions=["越冬草场可能不足"], unknowns=["迁徙速度待测"])
        if role != "author":
            raise AssertionError("unexpected role")
        cards = [dict(id=k, kind=t, label=n, description="公开设定"+n) for k,t,n in (
            ("herd","事物","游春兽"),("crop","事物","作物"),("stock","事物","备用粮仓"),
            ("east","地点","东村"),("west","地点","西村"),("a","人物","候春人"))]
        def need(key, days, *sources):
            return dict(consumer=key, sources=list(sources), delay_days=days)
        return dict(route="1", rationale="迁徙导致地域差异", tradeoff="暂缓温度假说",
                    overview="迁徙带来春季", rules=["群落可以代耕"] if self.expansion else ["依靠兽群催芽"],
                    cards=[] if self.expansion else cards,
                    links=[] if self.expansion else [dict(subject="herd",predicate="催芽",
                                                        object="missing" if self.bad else "crop")],
                    needs=[] if self.expansion else [need("crop",6,"herd"),need("east",4,"crop"),
                        need("west",4,"crop","stock"),need("herd",5,"crop")],
                    questions=["如何改变日常饮食？"])


class GenesisTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.meta = self.root / "project.json"
        self.meta.write_text(json.dumps(dict(name="甲",creation_mode="original")), encoding="utf8")
        (self.root/"world.json").write_text("旧草案保留", encoding="utf8")
        self.mock = Scripted()

    def test_reject_continuation_before_creating_files(self):
        self.meta.write_text('{"creation_mode":"continuation"}', encoding="utf8")
        with self.assertRaisesRegex(ValueError,"original_project_required"):
            Genesis(self.root)
        self.assertFalse((self.root/"runs").exists())

    def test_partial_recovery_and_isolation(self):
        g = Genesis(self.root)
        self.mock.fail = "audience"
        with self.assertRaises(TimeoutError):
            g.propose(SEED,self.mock)
        self.assertEqual(g.current()[0],0)
        self.mock.fail = None
        p = Genesis(self.root).propose(SEED,self.mock)
        self.assertEqual([k for k,t in self.mock.requests],
                         ["muse","actor","audience","audience","verifier","author"])
        for term in ("游春兽","偷春蝶","引春大坝","旧草案保留","与妹妹换身"):
            self.assertNotIn(term, self.mock.requests[0][1])
        for term in ("封路","两种历法","越冬草场","迁徙催芽"):
            self.assertIn(term, self.mock.requests[-1][1])
        self.assertEqual(g.current()[0],0)
        self.assertEqual(g.draft(p["id"]),p)
        other = g.propose("另一种设想",self.mock)
        p["candidate"]["rules"].append("篡改")
        self.assertEqual(g.adopt(p["id"]),1)
        self.assertEqual(g.adopt(p["id"]),1)
        with self.assertRaisesRegex(ValueError,"stale_proposal"):
            g.adopt(other["id"])
        self.assertNotIn("篡改",g.current()[1]["rules"])
        self.mock.expansion = True
        follow = g.propose(p["decision"]["questions"][0],self.mock)
        self.assertIn("游春兽",self.mock.requests[-5][1])
        self.assertNotIn("暂缓温度假说",self.mock.requests[-5][1])
        self.assertEqual(g.adopt(follow["id"]),2)
        self.assertEqual(len(g.current()[1]["rules"]),2)
        self.assertEqual((self.root/"world.json").read_text("utf8"),"旧草案保留")
        self.assertEqual([f.name for f in (self.root/"runs").iterdir()],["genesis_v1"])

    def test_world_trial_and_planning_bridge(self):
        g = Genesis(self.root)
        g.adopt(g.propose(SEED,self.mock)["id"])
        _, w = g.current()
        view = world_view(g.book,w).read()
        self.assertEqual(view["entities"]["herd"]["class_name"],"thing")
        self.assertEqual(view["relations"][0]["object"],"crop")
        def trial(keys, days=10):
            return shortage(g.book,w,keys,horizon=days)["affected_from_day"]
        self.assertEqual(trial(["herd"],5), {"herd":0})
        self.assertEqual(trial(["herd"]), {"herd":0,"crop":6,"east":10})
        self.assertEqual(trial(["stock","herd"])["west"],10)
        self.assertEqual(trial(["stock"]), {"stock":0})
        self.assertEqual(g.current(),(1,w))
        self.assertEqual(world_view(g.book,w).read()["digest"],view["digest"])
        def start(n):
            return opening(g.book,w,title="候春",conflict="争路",ending="开路",
                           volumes=[VolumePlan("v1","北行","查明去向",n,n+8,"旧路被封")])
        with self.assertRaisesRegex(ValueError,"volume_gap"):
            start(61)
        handoff=start(1)
        self.assertEqual(handoff["snapshot"].head,0)
        self.assertEqual(handoff["rolling"].next_chapter,1)
        self.assertEqual(handoff["rolling"].completed_chapters,[])
        self.assertEqual(handoff["batches"],[(1,6),(7,9)])
        self.assertNotIn("previous_chapter_ending",handoff["outline_inputs"])
        self.assertEqual(handoff["outline_inputs"]["event_cards"],{})
        self.assertEqual(handoff["growth"],[dict(character_id="a")])

    def test_unknown_relation_target(self):
        g=Genesis(self.root)
        self.mock.bad=True
        with self.assertRaises(ValueError):
            g.propose(SEED,self.mock)
        self.assertEqual(g.current()[0],0)

    def test_debate_before_adoption(self):
        g = Genesis(self.root)
        p = g.propose(SEED,self.mock)
        q = g.propose("保留北方人的选择",self.mock,revisit=p["id"])
        self.assertIn("暂缓温度假说",self.mock.requests[-5][1])
        self.assertNotIn("暂缓温度假说",self.mock.requests[-4][1])
        self.assertIn("暂缓温度假说",self.mock.requests[-1][1])
        self.assertTrue(q["revisit"]==p["id"])
        self.assertEqual(g.current()[0],0)
        g.adopt(q["id"])
        self.assertEqual([v["adopted"] for v in Genesis(self.root).history()],[None,1])
        with self.assertRaisesRegex(ValueError,"stale_proposal"):
            g.propose("继续讨论",self.mock,revisit=p["id"])

    def test_local_role_routes_without_loading_gpu(self):
        g=Genesis(self.root)
        with patch("multimind.long205.runtime.SingleSlot") as slot, \
             patch("multimind.long205.runtime.Roles", return_value=self.mock) as roles:
            g.propose_local(SEED)
        routes=roles.call_args.args[1]["routes"]
        self.assertEqual(routes["author"]["size"],"3.5-9")
        self.assertEqual({k for k,v in routes.items() if v["size"]=="4"},
                         {"actor","audience","verifier","muse"})
        self.assertNotIn("writer",routes)
        slot.return_value.release.assert_called_once()


if __name__=="__main__":
    unittest.main()
