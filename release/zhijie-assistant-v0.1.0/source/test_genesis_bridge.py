"""Synthetic Genesis V3 cross-module checks. No GPU, network or project database."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

import test_genesis_v3 as fixture
from multimind.genesis.v3 import GenesisV3
from multimind.production import AbstractWorldInput, BookFoundation, QwenProductionClient
from multimind.production.context import compile_writer_context
from multimind.production.reading_support import volume_cast
from multimind.production.ledger import build_entries
from multimind.production.state import snapshot_from_kb
from multimind.world_interface import UnifiedWorldInterface
from zhijie_modes import meeting_prompt


class FakeRoles:
    def __init__(self):
        self.requests = []

    def ask(self, role, rid, prompt, schema, limit):
        self.requests.append((role,prompt))
        fields = schema["properties"]
        if role == "actor":
            return {"advice":[]}
        if role == "muse":
            return {"candidates":[{"premise":"从村民处求证","novelty":"村民受损"},
                                  {"premise":"实测山路","novelty":"旅途耽搁"}]}
        if role == "binder":
            return {"claims":[self.claim]}
        if role == "author" and "chapters" in fields:
            s,e = map(int,rid.split("original-")[-1].split("-"))
            return {"chapters":[dict(number=i,objective=f"走访{i}",required_events=[f"访{i}"],
                    cast=[{"character_id":"a"}],scene_anchor=f"路标{i}") for i in range(s,e+1)]}
        if role == "author":
            return {n:dict(before="进村",question="问路"+n,after="找到路"+n) for n in fields}
        raise AssertionError(role)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        t = fixture.GenesisV3Tests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.g = g = t.g
        self.root = t.root
        class More(fixture.Roles):
            def ask(self, role, *args):
                r=super().ask(role,*args)
                if role=="author":
                    r["initial_cast"].append(dict(character="村正",role="向导",desire="护村",
                        relation_to_protagonists="初见",knowledge_boundary="只知本村"))
                return r
        proposal=g.convene("西谷",More())
        g.adopt_foundation(proposal["id"],opening_cards=[
            dict(id="west",kind="地点",label="西谷",components={"width":"三丈"},
                 component_audience={"width":["a","村正"]})],
            initial_memories=[dict(observer="b",mode="相信",subject="west",key="width",value="十二丈"),
                              dict(observer="b",mode="推测",subject="west",key="pass",value="可能通行")])
        g.set_volume_target(volume_id="v1", title="石桥村", purpose="送药",
                            start_chapter=1,end_chapter=8,conflict="绕路")

    def start(self):
        self.g.save_volume_outline("v1",[dict(number=i,objective=f"旧{i}",
           required_events=[f"旧事件{i}"],cast=[dict(character_id="a")]) for i in range(1,9)])
        self.g.begin_volume("v1")

    def test_opening_and_actor(self):
        self.start()
        g=self.g
        eng=g.world_engine()
        self.assertEqual(len(eng.state.events),0)
        self.assertIn("村正",eng.state.visible(None).entities)
        self.assertTrue(eng.state.visible("a").location("a"))
        self.assertIsNone(eng.state.visible("b").entities["west"].component("width"))
        self.assertEqual(eng.state.visible("a").entities["west"].component("width"),"三丈")
        AbstractWorldInput.from_engine_input(eng.abstract_context())
        kb=g.knowledge_base()
        self.assertEqual(kb.head(),0)
        with self.assertRaises(ValueError):
            kb.append(0,"伪章节",[],expected=0)
        api=UnifiedWorldInterface(kb,branch="original",litmind=None)
        roles=FakeRoles()
        client=QwenProductionClient(roles)
        def actor(ident):
            ctx=api.actor_context(actor=ident,chapter=kb.head()+1,task="行动",recent_text="不可见旁白")
            client.actor(replace(ctx,narrative_slice={"mode":"volume_rolling",
                         "compressed_history":[{"events":["不应出现的秘密"]}]}))
            return roles.requests[-1][1]
        self.assertIn("三丈",actor("a"))
        self.assertNotIn("三丈",actor("missing"))
        before=actor("b")
        self.assertIn("十二丈",before)
        self.assertIn("相信",before)
        self.assertIn("可能通行",before)
        self.assertNotIn("可能通行",actor("a"))
        for marker in ("三丈","不可见旁白","不应出现的秘密","误信","不知道边境","false_belief","unknown","未知","audience","quote"):
            self.assertNotIn(marker,before)
        for n,mode,value in [(1,"听闻","三丈"),(2,"相信","三丈"),(3,"撤回","三丈")]:
            draft=f"她{mode}谷宽{value}。"
            roles.claim=dict(subject="west",key="width",value=value,kind="component",
                    quote=draft,memory_observer="b",memory_mode=mode,epistemic="fact",
                    memory_speaker="村正",reader=False,audience=[],materiality="major")
            ctx=compile_writer_context(api.snapshot(chapter=n-1),chapter=n,task="绑定")
            proposal=client.bind(draft,ctx,())
            entries=build_entries(book=kb.book,chapter=n,draft=draft,claims=proposal.claims,
                                  story_base=kb.story_head())
            self.assertEqual(len(entries),1)
            self.assertFalse(entries[0].changes)
            g.record_chapter(n,draft=draft,entries=entries,compression={"events":["听闻"]})
            view=kb.view(chapter=n,story=999,role="actor",actor="b")
            self.assertEqual(view.memories[-1].speaker,"村正")
            self.assertEqual(view.stance("west","width").value if n<3 else view.stance("west","width"),
                             {1:"十二丈",2:"三丈",3:None}[n])
            self.assertIn("三丈",actor("b"))
            self.assertIsNone(view.value("west","width"))
            self.assertEqual(kb.view(chapter=n,story=999,role="world").value("west","width"),"三丈")
        self.assertEqual(GenesisV3(self.root).world_engine().abstract_context()["chapter"],3)

    def test_hidden_width_noninterference(self):
        from multimind.genesis.bridge import seed_records
        from multimind.knowledge197 import KnowledgeBase
        g = self.g
        packet = g.world_engine_packet()
        packet["entity_cards"]["west"]["components"]["width"] = "一丈"
        other = KnowledgeBase(g.root / "alternative", g.book)
        other.seed_opening(*seed_records(packet))
        def observe(kb, actor):
            return json.dumps(kb.view(chapter=0,story=0,role="actor",actor=actor).packet(),
                              ensure_ascii=False).encode()
        self.assertEqual(observe(g.knowledge_base(),"b"),observe(other,"b"))
        self.assertNotEqual(observe(g.knowledge_base(),"a"),observe(other,"a"))

    def test_plan_recovery(self):
        self.start()
        g=self.g
        for n in (1,2): g.record_chapter(n,draft=f"第{n}次行进。",compression={"events":[str(n)]})
        data=dict(draft="送阿禾到村。",compression={"events":["送阿禾到村"],"ending_state":"石桥村夜宿"},
                  tag_updates={"adventure":{"status":"advancing","evidence":"到村"}},
                  deepening_requests=[dict(requester="author",topic="西谷",reason="窄谷",required_for="第4章")],
                  plan_metadata={"outline_decision":{"action":"adapt"}})
        with patch.object(g,"request_world_deepening",side_effect=OSError("模拟中断")):
            with self.assertRaises(OSError):g.record_chapter(3,**data)
        g=GenesisV3(self.root)
        self.assertEqual(g.rolling().next_chapter,3)
        self.assertEqual(g.knowledge_base().head(),3)
        self.assertEqual(g.recover_pending().next_chapter,4)
        self.assertFalse((g.root / "pending_commit.json").exists())
        self.assertEqual(g.recover_pending().next_chapter,4)
        g.record_chapter(3,**data)
        hist=g.rolling().completed_chapters
        self.assertEqual(hist[-1]["outline_decision"]["action"],"adapt")
        g.revise_targets({"final_goal":"新终局"},reason="路线变化")
        self.assertEqual(GenesisV3(self.root).current()[1]["ending"],"新终局")
        g.save_volume_outline("v1",[dict(number=4,objective="新四"),dict(number=5,objective="新五"),
            dict(number=6,objective="绕边滩避官卡",requires_fact="周主簿寄出协查信",fallback_objective="走正门")])
        req=g.world_deepening_requests()[0]
        class AddedRule(fixture.Roles):
            def ask(self, role, *args):
                row = super().ask(role,*args)
                if role == "author":
                    row["rules"].append("谷口冰融才能通行")
                return row
        p=g.convene("新规则",AddedRule(),request_id=req["request_id"])
        g.adopt_foundation(p["id"])
        state=g.begin_volume("v1")
        self.assertEqual(state.next_chapter,4)
        self.assertEqual(len(state.volume_target["chapters"]),8)
        self.assertEqual(len(state.completed_chapters),3)
        self.assertEqual(state.completed_chapters,hist)
        pkt=state.volume_packet_for_chapter(4)
        self.assertEqual(pkt["chapter_target"]["objective"],"新四")
        self.assertIn("谷口冰融才能通行",pkt["book_foundation"]["world_rules"])
        self.assertEqual(g.knowledge_base().head(),3)
        self.assertEqual(g.world_engine().abstract_context()["timeline"]["knowledge_head"],3)
        self.assertNotIn("新四",str(pkt["repetition_registry"]))
        self.assertEqual(json.loads(g.rolling_path.read_text("utf8"))["book_foundation"],pkt["book_foundation"])
        self.assertEqual([x["objective"] for x in pkt["outline_preview"]],["新五","走正门","旧7"])
        self.assertEqual(pkt["book_foundation"]["final_goal"],"新终局")
        self.assertEqual(pkt["last_commit"]["ending_state"],"石桥村夜宿")
        g=GenesisV3(self.root)
        self.assertEqual(g.record_chapter(3,**data).volume_packet_for_chapter(),pkt)
        self.assertEqual(g.foundation()["tags"][0]["evidence"].count("第3章"),1)
        with self.assertRaisesRegex(ValueError,"chapter_already_sealed"):
            g.record_chapter(3,compression={"events":["篡改"]})
        for i in range(4,9):
            if i==6:self.assertNotIn("避官卡",str(g.rolling().volume_packet_for_chapter()))
            g.record_chapter(i,draft=f"第{i}次行进。",compression={"events":["行进"]})
        g.set_volume_target(volume_id="v2",title="新卷",purpose="继续",start_chapter=9,end_chapter=14,conflict="争议")
        g.save_volume_outline("v2",[dict(number=i,objective="抵达") for i in range(9,15)])
        state=g.begin_volume("v2")
        self.assertEqual(state.book_foundation["ending"],"新终局")
        self.assertEqual(len(state.compressed_history),8)

    def test_cursor_and_confirmed_condition(self):
        self.start()
        g = self.g
        with self.assertRaisesRegex(ValueError, "duplicate_outline_chapter"):
            g.save_volume_outline("v1", [{"number":2},{"number":2}])
        g.save_volume_outline("v1", [dict(number=5,objective="绕边滩",requires_fact="已寄信")])
        for n, action in enumerate(("merge","skip","adapt","insert","follow","merge"),1):
            g.record_chapter(n,compression={"events":["已寄信"] if n==2 else []},
                             plan_metadata={"outline_decision":{"action":action}})
            if n == 2:
                self.assertEqual(g.narrative_slice(3)["chapter_target"]["objective"],"绕边滩")
        self.assertTrue(g.rolling().outline_exhausted())
        g.set_volume_target(volume_id="v2",title="新卷",purpose="继续",start_chapter=9,end_chapter=14,conflict="争议")
        g.save_volume_outline("v2",[dict(number=i,objective="抵达") for i in range(9,15)])
        self.assertEqual(g.begin_volume("v2").next_chapter,7)
        packet = g.narrative_slice(7)
        self.assertTrue(packet["is_volume_start"])
        self.assertEqual(packet["outline_cursor"],9)

    def test_coordinator_to_next_chapter(self):
        from multimind.production import (ChapterPlan, PlanBeat, LedgerProposal, LedgerClaim,
                                         EvidenceSpan, ProductionCoordinator, LitMindService)
        from test_production_architecture import _FakeLitMind
        self.start()
        kb = self.g.knowledge_base()
        def planner(ctx):
            self.assertIn("西谷", str(ctx.known_entities))
            self.assertEqual(ctx.narrative_slice["chapter_target"]["objective"], "旧1")
            return ChapterPlan("抵达村落", (PlanBeat("b1","赶路","进村","过桥","抵达"),),
                               outline_decision={"action":"insert"})
        def binder(draft, ctx, candidates):
            return LedgerProposal(claims=(LedgerClaim(EvidenceSpan(0,len(draft),draft),
                "a","status","已抵村",audience=("a",)),), candidates=tuple(candidates))
        co = ProductionCoordinator(kb, branch=kb.MAIN, litmind=LitMindService(_FakeLitMind()),
            planner=planner, writer=lambda ctx: "她已经到村了。", binder=binder,
            compressor=lambda *args: {"macro_summary":"过桥进村","events":["到村"]},
            narrative_slice_provider=self.g.narrative_slice)
        result = co.run_chapter(chapter=1,task="抵达村落")
        self.assertEqual(result.committed_version,1,result.error)
        with self.assertRaisesRegex(ValueError,"uncommitted_chapter_result"):
            self.g.record_result(replace(result,draft="另一篇正文"))
        self.g.record_result(result)
        g = GenesisV3(self.root)
        self.assertEqual(g.record_result(result).next_chapter,2)
        self.assertEqual(g.knowledge_base().head(),1)
        world = g.world_engine().state
        self.assertEqual(world.entity("a").component("status"),"已抵村")
        self.assertIn("村正",world.visible(None).entities)
        self.assertEqual(world.visible("a").entities["a"].component("status"),"已抵村")
        self.assertIsNone(world.visible("b").entities["a"].component("status"))
        self.assertEqual(g.narrative_slice(2)["last_commit"]["macro_summary"],"过桥进村")
        self.assertEqual(g.rolling().outline_cursor,1)
        self.assertEqual(g.narrative_slice(2)["chapter_target"]["objective"],"旧1")
        self.assertIn("已抵村",str(snapshot_from_kb(kb,branch=kb.MAIN,chapter=1).entities))

        def heard(draft, ctx, candidates):
            return LedgerProposal(claims=(LedgerClaim(EvidenceSpan(0,len(draft),draft),
                "west","width","四丈",memory_observer="b",memory_mode="听闻",
                memory_speaker="村正",memory_only=True),))
        def next_plan(ctx):
            self.assertIn("已抵村",str(ctx.known_entities))
            self.assertEqual(ctx.narrative_slice["last_commit"]["macro_summary"],"过桥进村")
            return ChapterPlan("询问村正", (PlanBeat("b2","停步","询问","口音","听到传言"),))
        co2 = ProductionCoordinator(g.knowledge_base(), branch=kb.MAIN, litmind=LitMindService(_FakeLitMind()),
            planner=next_plan, writer=lambda ctx:"村正说谷宽四丈。", binder=heard,
            compressor=lambda *args:{"macro_summary":"村正提供未经核实的说法"},
            narrative_slice_provider=g.narrative_slice, advisory_only=True)
        second = co2.run_chapter(chapter=2,task="询问村正")
        self.assertEqual(second.committed_version,2,second.error)
        g.record_result(second)
        self.assertEqual(g.world_engine().state.entity("west").component("width"),"三丈")
        self.assertEqual(kb.view(chapter=2,story=999,role="actor",actor="b").memories[-1].value,"四丈")
        kb.audit()

    def test_original_outline_no_forced_retry(self):
        class Interrupted(FakeRoles):
            def ask(self, role, *args):
                self.requests.append(role)
                raise ValueError("incomplete_response")
        roles = Interrupted()
        with self.assertRaisesRegex(ValueError, "incomplete_response"):
            self.g.generate_volume_outline("v1",roles)
        self.assertEqual(roles.requests,["author"])
        self.assertFalse(self.g.rolling_path.exists())

    def test_real_expander_offline(self):
        g=self.g
        roles=FakeRoles()
        v=g.generate_volume_outline("v1",roles)
        self.assertEqual(len(v.chapters),8)
        names=[name for name,_ in roles.requests]
        self.assertEqual(names.count("muse"),8)
        self.assertEqual(names.count("author"),4)
        self.assertGreaterEqual(names.count("actor"),4)
        self.assertNotIn("消毒水",str(roles.requests))
        self.assertNotIn("原文伤害",str(roles.requests))
        packet=g.begin_volume("v1").volume_packet_for_chapter()
        f=BookFoundation.from_dict(g.foundation())
        self.assertEqual(f.character_growth[0]["character_id"],"a")
        self.assertTrue(f.foreshadowing)
        self.assertEqual(volume_cast(packet)[0]["label"],"a")
        prompt=meeting_prompt("original",{"__project_root":str(self.root),"worldview":"过期值"},"会议")
        self.assertNotIn("过期值",prompt)
        self.assertIn(g.foundation()["world_overview"],prompt)

