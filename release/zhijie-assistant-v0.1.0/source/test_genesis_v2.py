"""No model weights required. Fixtures never enter a live project."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from multimind.genesis import Genesis, GenesisV2, opening, shortage
from multimind.genesis.objects import assemble, resolve_types
from multimind.genesis.world import world_view
from multimind.production.narrative import VolumePlan


def attrs(**values):
    return [dict(name=k,value=str(v)) for k,v in values.items()]


def kind(name,base,**defaults):
    return dict(name=name,base=base,attributes=attrs(**defaults))


def card(key,name,base="事物",**values):
    return dict(id=key,label=key,kind=base,class_name=name,description=key+"的说明",attributes=attrs(**values))


def link(a,r,b):
    return dict(subject=a,predicate=r,object=b)


def method(owner,name,target,*steps,scope="local"):
    return dict(owner=owner,name=name,target=target,scope=scope,
                steps=[dict(op=op,side=s,field=f,value=v) for op,s,f,v in steps])


def action(a,m,b):
    return dict(actor=a,method=m,target=b)


def design():
    return dict(route="1",overview="游春兽释放春素",rules=["春素达到阈值才萌发"],
        rationale="保留延迟",tradeoff="过境权留待讨论",questions=["过境权由谁授予？"],
        classes=[kind("游春兽","迁徙动物",储量=2),kind("迁徙动物","动物",食性="草食"),
                 kind("动物","thing",寿命="?"),kind("草地","place",浓度=0),
                 kind("植物","thing",状态="休眠")],
        cards=[card("北群","游春兽"),card("南群","游春兽",储量=3),
               card("东","草地","地点"),card("西","草地","地点"),card("芽","植物")],
        behaviors=["迁徙后释放春素"])


def program():
    return dict(links=[link("北群","位于","西"),link("南群","位于","西"),link("芽","位于","东")],
        needs=[dict(consumer="芽",sources=["北群","南群"],delay_days=6)],
        methods=[method("迁徙动物","迁徙","place",("move","self","-","-"),scope="remote"),
                 method("游春兽","释放","草地",("consume","self","储量","1"),("produce","target","浓度","1")),
                 method("植物","萌发","草地",("at_least","target","浓度","2"),
                        ("require","self","状态","休眠"),("set","self","状态","萌发")),
                 method("动物","繁殖","草地",("spawn","self","-","幼兽"))],
        trial=[action("北群","迁徙","东"),action("北群","释放","东"),
               action("北群","释放","东"),action("芽","萌发","东")])


class Models:
    def __init__(self):
        self.calls = []
        self.second = False
        self.fail = False

    def ask(self,role,rid,prompt,schema,limit):
        self.calls.append((role,json.loads(prompt.splitlines()[-1]),schema))
        if self.fail and role=="author":
            raise TimeoutError()
        if role=="muse":
            return dict(routes=[dict(name=n,mechanism=n,prerequisite="春素",cost="能量",everyday="选地")
                               for n in ("唤醒","延迟")])
        if role=="actor":
            return dict(positions=[dict(identity=n,interest=n,action="争路") for n in ("商人","骑士")])
        if role=="audience":
            return dict(attraction="人兽相遇",concern="如何入冬？")
        if role=="verifier":
            return dict(tensions=[],unknowns=["谁管理道路？"])
        if role=="author":
            d=design()
            if self.second:
                d.update(classes=[kind("动物","thing",寿命=30),kind("制度","thing",有效期=3)],
                         cards=[card("路权","制度")],questions=[],behaviors=["试演"])
            return d
        if role=="interpreter":
            if self.second:
                return dict(links=[link("路权","约束","北群")],methods=[],needs=[],trial=[])
            return program()
        raise AssertionError(role)


class TestV2(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        (self.root/"project.json").write_text('{"name":"甲","creation_mode":"original"}',encoding="utf8")
        self.g=GenesisV2(self.root)
        self.roles=Models()

    def start(self):
        return self.g.propose("春",self.roles)

    def world(self):
        return assemble("甲",self.g.current()[1],design(),program())[1]

    def test_inheritance_instance_scope_and_replay(self):
        world=self.world()
        state=world.read()
        self.assertEqual(state["entities"]["南群"]["components"]["储量"],3)
        self.assertIn("迁徙",state["entities"]["南群"]["methods"])
        self.assertEqual(state["entities"]["北群"]["components"]["食性"],"草食")
        self.assertEqual(world.engine.factory.kind("游春兽"),"事物")
        self.assertEqual(world.engine.replay().state.digest(),state["digest"])
        out=world.trial(program()["trial"]+[action("北群","繁殖","东")])
        cards=out["state"]["entities"]
        self.assertEqual(cards["芽"]["components"]["状态"],"萌发")
        self.assertEqual(cards["北群"]["components"]["储量"],0)
        self.assertEqual(cards["南群"]["components"]["储量"],3)
        self.assertEqual(cards[out["history"][-1]["changes"][0]["created"]]["class_name"],"游春兽")
        self.assertEqual(world.read(),state)

    def test_counterfactual_and_rollback(self):
        world=self.world()
        baseline=world.read()
        steps=program()["trial"]
        for path,error in ((steps[1:2],"different_location"),(steps[:2]+steps[-1:],"below_threshold"),
                (steps[:3]+steps[1:2],"insufficient"),([action("芽","迁徙","西")],"method_not_allowed"),
                ([action("北群","释放","芽")],"method_not_allowed")):
            with self.assertRaisesRegex(ValueError,error):
                world.trial(path)
            self.assertEqual(world.read(),baseline)

    def test_unsupported_methods_and_wrong_type(self):
        for error in ("unknown_operation","wrong_class_kind","unknown_or_cyclic_base","undeclared_field"):
            d,p=design(),program()
            if error=="unknown_operation": p["methods"][0]["steps"][0]["op"]="eval"
            if error=="wrong_class_kind": d["cards"][0]["kind"]="人物"
            if error=="unknown_or_cyclic_base": d["classes"][2]["base"]="游春兽"
            if error=="undeclared_field": p["methods"][1]["steps"][0]["field"]="未定义"
            with self.assertRaisesRegex(ValueError,error):
                assemble("甲",self.g.current()[1],d,p)

    def test_deepening_and_explicit_adoption(self):
        first=self.start()
        self.assertEqual(first["simulation"]["status"],"hypothesis")
        self.assertEqual(first["agenda"][0]["topic"],"过境权由谁授予？")
        self.roles.second=True
        second=GenesisV2(self.root).explore(first["id"],self.roles,rounds=1)
        self.assertEqual(self.g.current()[0],0)
        self.assertNotIn("路权",first["candidate"]["entities"])
        self.assertEqual(self.roles.calls[6][1]["research_only"][0]["choice"]["tradeoff"],"过境权留待讨论")
        self.assertEqual(self.roles.calls[6][1]["research_only"][0]["simulation"]["status"],"hypothesis")
        self.assertNotIn("research_only",self.roles.calls[7][1])
        self.assertEqual(self.roles.calls[7][1]["entities"]["芽"]["components"]["状态"],"休眠")
        self.assertEqual(len(self.g.research(second["id"])),2)
        self.assertNotIn(first["agenda"][0]["topic"],[q["topic"] for q in second["agenda"]])
        self.assertEqual(self.g.adopt(second["id"]),1)
        self.assertEqual(self.g.adopt(second["id"]),1)
        self.assertRaises(ValueError,self.g.adopt,first["id"])
        w=self.g.current()[1]
        self.assertNotIn("simulation",w)
        self.assertEqual(world_view("甲",w).read()["entities"]["北群"]["components"]["寿命"],30)
        self.assertEqual(shortage("甲",w,["南群"],horizon=10)["affected_from_day"],{"南群":0})
        self.assertEqual(shortage("甲",w,["南群","北群"],horizon=10)["affected_from_day"]["芽"],6)
        handoff=opening("甲",w,title="春",conflict="争路",ending="回家",volumes=[VolumePlan("a","a","a",1,5,"b")])
        self.assertEqual(handoff["snapshot"].head,0)
        self.assertEqual(handoff["outline_inputs"]["boundary"]["methods"],w["methods"])
        self.assertEqual(handoff["outline_inputs"]["entity_cards"]["北群"]["class_name"],"游春兽")
        self.assertEqual(handoff["outline_inputs"]["event_cards"],{})

    def test_research_after_adoption_and_stale_draft(self):
        first=self.start()
        self.g.adopt(first["id"])
        self.roles.second=True
        self.assertRaises(ValueError,self.g.propose,"春",self.roles,revisit=first["id"])
        other=self.g.propose("谁能征税",self.roles)
        self.assertEqual(other["source"],first["id"])
        self.assertEqual(len(self.g.research(other["id"])),2)
        self.assertEqual(self.g.adopt(other["id"]),2)

    def test_cache_resume_and_compatibility(self):
        self.roles.fail=True
        self.assertRaises(TimeoutError,self.start)
        self.roles.fail=False
        p=self.start()
        self.assertEqual(len(self.roles.calls),7)
        self.assertEqual(self.start()["id"],p["id"])
        self.assertEqual(len(self.roles.calls),7)
        self.assertEqual([s.name for s in (self.root/"runs").iterdir()],["genesis_v2"])
        (self.root/"volume1_source.txt").touch()
        self.assertRaises(ValueError,self.start)
        self.assertRaises(ValueError,self.g.adopt,p["id"])

    def test_local_routes(self):
        with patch("multimind.long205.runtime.SingleSlot"),patch("multimind.long205.runtime.Roles",
                return_value=self.roles) as roles:
            self.g.propose_local("春")
        routes=roles.call_args.args[1]["routes"]
        self.assertEqual(routes["interpreter"],routes["verifier"])
        self.assertEqual(routes["author"]["size"],"3.5-9")
        self.assertNotIn("writer",routes)
        self.assertEqual(self.roles.calls[-1][2]["properties"]["links"]["items"]["properties"]["object"]["enum"],
                         sorted(c["id"] for c in design()["cards"]))

    def test_only_new_card_kind_is_derived_and_auditable(self):
        design1=design()
        design1["classes"][2]["base"]="Thing"
        design1["cards"][0]["kind"]="人物"
        resolved,log=resolve_types(self.g.current()[1],design1)
        self.assertEqual([item["field"] for item in log],["base","kind"])
        self.assertEqual(resolved,design())
        self.assertEqual(design1["cards"][0]["kind"],"人物")
        previous=assemble("甲",self.g.current()[1],resolved,program())[0]
        resolved,log=resolve_types(previous,design1)
        self.assertRaisesRegex(ValueError,"identity_changed",assemble,"甲",previous,resolved,program())

    def test_builtin_alias_only_when_no_matching_custom_type(self):
        d=design()
        d["cards"].append(card("站","Place","地点"))
        resolved,log=resolve_types(self.g.current()[1],d)
        self.assertEqual(log,[dict(name="站",field="class_name",old="Place",new="place")])
        self.assertEqual(resolved["cards"][-1]["class_name"],"place")
        d["classes"].append(kind("Place","place",道数=2))
        same,log=resolve_types(self.g.current()[1],d)
        self.assertEqual(same,d)
        self.assertEqual(log,[])

    def test_invalid_conditional_does_not_abort_research_or_write_effects(self):
        original=self.roles.ask
        def no_change(role,rid,prompt,schema,limit):
            if role!="interpreter":
                return original(role,rid,prompt,schema,limit)
            packet=json.loads(prompt.splitlines()[-1])
            if "change_options" not in packet:
                bad=program()
                bad["methods"][0]["steps"]=[dict(op="require",side="self",field="食性",value="草食")]
                return bad
            key=next(i for i,row in packet["change_options"].items() if row["instance"]=="芽")
            return dict(actor="北群",method="释放",change=key,after="休眠",links=[link("芽","位于","东")])
        with patch.object(self.roles,"ask",side_effect=no_change):
            p=self.start()
        self.assertEqual(p["simulation"],dict(status="blocked",reason="unchanged_effect",history=[]))
        self.assertEqual(p["conditional_trial"]["compile_error"],"unchanged_effect")
        self.assertEqual(p["conditional_trial"]["selection"]["after"],"休眠")
        self.assertFalse(any(p["program"].values()))
        self.assertEqual(p["candidate"]["relations"],[])
        self.assertEqual(p["candidate"]["methods"],[])
        self.roles.second=True
        next_round=self.g.explore(p["id"],self.roles,rounds=1)
        self.assertEqual(next_round["source"],p["id"])
        self.assertEqual(self.g.current()[0],0)

    def test_blocked_trial_and_empty_type_are_research_not_facts(self):
        d,p=design(),program()
        d["classes"].append(kind("空类","thing"))
        p["trial"]=p["trial"][1:]
        with patch(__name__+".design",return_value=d),patch(__name__+".program",return_value=p):
            item=self.start()
        self.assertEqual(item["simulation"]["status"],"blocked")
        self.assertEqual(item["agenda"][0]["origin"],"trial")
        self.assertTrue(any("空类" in q for q in item["object_questions"]))
        self.assertEqual(self.g.current()[0],0)
        self.assertNotIn("simulation",item["candidate"])

    def test_conditional_fallback_is_research_only_even_after_adoption(self):
        original=self.roles.ask
        def incomplete(role,rid,prompt,schema,limit):
            if role!="interpreter":
                return original(role,rid,prompt,schema,limit)
            packet=json.loads(prompt.splitlines()[-1])
            if "change_options" not in packet:
                p=program()
                p["methods"][0]["steps"]=[dict(op="require",side="self",field="食性",value="草食")]
                return p
            key=next(i for i,row in packet["change_options"].items() if row["instance"]=="芽")
            return dict(actor="北群",method="释放",change=key,after="萌发",
                        links=[link("北群","位于","东"),link("芽","位于","东")])
        with patch.object(self.roles,"ask",side_effect=incomplete):
            p=self.start()
        self.assertEqual(p["simulation"]["status"],"hypothesis")
        self.assertEqual(p["simulation"]["history"][0]["changes"][0]["after"],"萌发")
        self.assertEqual(p["agenda"][0]["origin"],"trial")
        self.g.adopt(p["id"])
        data=self.g.current()[1]
        self.assertEqual(data["methods"],[])
        self.assertEqual(data["relations"],[])
        self.assertEqual(world_view("甲",data).read()["entities"]["芽"]["components"]["状态"],"休眠")
        self.assertTrue(self.g.research(p["id"])[0]["conditional_trial"]["assumes_external_conditions"])

    def test_v1_reference_is_read_only_and_not_an_instance(self):
        from test_genesis import Scripted
        old=Genesis(self.root)
        legacy=old.propose("先前灵感",Scripted())
        original=(old.root/"studio.sqlite").read_bytes()
        new=self.g.propose("新设定",self.roles,reference_v1=legacy["id"])
        self.assertEqual(self.roles.calls[0][1]["research_only"][0]["choice"]["tradeoff"],"暂缓温度假说")
        self.assertNotIn("research_only",self.roles.calls[1][1])
        self.assertNotIn("herd",new["candidate"]["entities"])
        self.assertEqual((old.root/"studio.sqlite").read_bytes(),original)
        self.assertEqual(self.g.current()[0],0)


if __name__=="__main__":
    unittest.main()
