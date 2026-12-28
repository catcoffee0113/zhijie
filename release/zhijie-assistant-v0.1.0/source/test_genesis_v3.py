import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from multimind.genesis import GenesisV3, NarrativeTag


class Roles:
    def __init__(self):
        self.calls = []

    def ask(self, role, rid, prompt, schema, limit):
        self.calls.append(role)
        if role == "muse":
            return {"routes": [
                {"route_id": "migration", "premise": "春季由游春兽迁徙带来", "conditions": "必须存在水源",
                 "limits": "迁徙不能穿越死寂区", "cost": "消耗兽群体力", "daily_effect": "改变播期",
                 "conflict": "边境会限制迁徙", "supported_tags": ["adventure"]},
                {"route_id": "memory", "premise": "春季是可被记忆的生态现象", "conditions": "有人保存春季记忆",
                 "limits": "记忆会衰减", "cost": "失去一段旧记忆", "daily_effect": "居民依赖记忆播种",
                 "conflict": "记忆归属引发争夺", "supported_tags": ["romance"]}]}
        if role == "author":
            return {"selected_route": "1", "rationale": "冒险路线更能承载情感", "overview": "世界以迁徙生态组织春季。",
                    "final_goal": "完成一次跨境追春并决定是否留下", "main_conflict": "追春自由与边境制度冲突",
                    "rules": ["游春兽迁徙不会凭空改变没有水源的土地"],
                    "world_foundation": {"ontology": "世界由迁徙生态和居民共同维持", "geography": "故乡、边境和旧河道构成第一层空间",
                                         "history": "边境曾因迁徙灾害建立封锁制度", "ecology": "游春兽迁徙改变局部季节",
                                         "society": "居民围绕水源和通行权组织生活", "culture": "追春被视为冒险者传统",
                                         "power_structure": "边境议会掌握通行和配给"},
                    "starting_humanities": {"customs": "春前交换储粮", "economy": "水源和粮食交易",
                                            "daily_life": "居民在封锁下等待播期", "beliefs": "相信追春者能带回生机",
                                            "taboos": "禁止私自穿越旧河道", "local_conflict": "年轻人要求开放通道",
                                            "protagonist_entry": "a和b因迁徙记录相遇并决定同行"},
                    "world_conflicts": [{"conflict_id": "border", "sides": "追春者与边境议会",
                                         "root": "资源分配和迁徙控制", "stakes": "决定居民能否获得春季",
                                         "visible_form": "通行许可和配给冲突", "long_term": "影响各区域是否继续封锁"}],
                    "initial_cast": [{"character": "a", "role": "探索者", "relation_to_protagonists": "主角本人",
                                      "desire": "离开故乡寻找春季", "knowledge_boundary": "不知道边境封锁的历史"},
                                     {"character": "b", "role": "记录者", "relation_to_protagonists": "主角同行者",
                                      "desire": "找回失踪家人的路线", "knowledge_boundary": "只知道旧地图"}],
                    "reveal_plan": [{"stage": "开篇", "reveal": "春季迁徙即将错过", "setup": "水源和播期异常",
                                     "conceal": "迁徙受议会控制的原因", "consequence": "主角决定出发"},
                                    {"stage": "卷中", "reveal": "边境封锁源于旧灾害", "setup": "旧河道记录",
                                     "conceal": "灾害与春之机制的关系", "consequence": "主角改变路线"}],
                    "world_axes": [{"axis": "季节生态", "rule": "迁徙带来局部春季", "consequence": "沿途居民必须追随或储存资源"},
                                   {"axis": "边境制度", "rule": "边境可以限制迁徙路线", "consequence": "追春者必须谈判或绕行"}],
                    "core_mechanisms": [{"mechanism_id": "spring_migration", "definition": "游春兽迁徙带来春季",
                                         "operation": "经过有水源地区后改变局部生态", "limits": "不能脱离水源独立发生",
                                         "cost": "迁徙会消耗兽群体力", "conflict": "边境制度与追春需求冲突"}],
                    "resource_system": "水源、迁徙路径和储存粮食共同决定居民能否度过冬季",
                    "institutions": [{"name": "边境议会", "role": "管理迁徙通道", "authority": "发放通行许可",
                                      "impact": "决定谁能追随春天"}],
                    "opening_region": {"name": "故乡北境", "normal_life": "居民依靠储粮等待春季", "conflict": "迁徙通道即将关闭",
                                       "routes": ["北境关口", "旧河道"], "boundaries": ["无水源荒原", "边境封锁"]},
                    "protagonist_links": [{"character": "a", "position": "故乡居民", "resources": "熟悉旧河道",
                                           "lacks": "没有通行许可", "obligation": "保护同行者"},
                                          {"character": "b", "position": "迁徙记录者", "resources": "掌握旧地图",
                                           "lacks": "缺乏边境身份", "obligation": "找到失踪的家人"}],
                    "known_unknowns": ["禁区为何阻拦游春兽", "春季是否可以被人工保存"],
                    "expansion_triggers": ["进入新生态区时补充当地生物", "遇到边境组织时补充制度细节"],
                    "growth": [{"character": "a", "direction": "从依赖同行者到主动选择", "pressure": "必须承担路线后果"}],
                    "foreshadowing": ["禁区为何阻拦游春兽"],
                    "tag_directions": [{"tag_id": "adventure", "direction": "每卷扩大探索边界"},
                                       {"tag_id": "romance", "direction": "在共同选择中发展关系"}],
                    "initial_volumes": [{"volume_id": "v1", "title": "追春", "purpose": "离开故乡并找到迁徙源头",
                                         "start_chapter": 1, "end_chapter": 3, "conflict": "边境封锁"}]}
        raise AssertionError(role)


class GenesisV3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "project.json").write_text(json.dumps({"name": "春行", "creation_mode": "original"}), encoding="utf8")
        self.g = GenesisV3(self.root)
        self.g.create_brief(
            title="逐春之旅",
            tags=[NarrativeTag("adventure", "冒险", "持续发现世界边界", "core"),
                  NarrativeTag("romance", "百合", "关系在共同选择中推进", "goal"),
                  NarrativeTag("fantasy", "玄幻", "世界遵循奇幻生态规则", "setting")],
            narrative_focus="世界探索与双女主关系并行", protagonists=["a", "b"],
            secondary_structure="阶段性同行者", target_reader="喜欢冒险和细腻关系的读者",
            emotional_tone="轻松日常中有沉重选择", ending_tendency="允许开放但要完成核心选择",
            length_policy="卷长由作者按目标决定", core_question="追逐春天是否值得放弃故乡",
            locked_fields=["tags", "protagonists"])

    def test_convene_adopt_and_isolate(self):
        roles = Roles()
        proposal = self.g.convene("确定世界的核心规律", roles)
        self.assertEqual(roles.calls, ["muse", "author"])
        self.assertIsNone(self.g.foundation())
        self.assertEqual(self.g.adopt_foundation(proposal["id"]), 1)
        foundation = self.g.foundation()
        self.assertEqual(foundation["world_rules"], ["游春兽迁徙不会凭空改变没有水源的土地"])
        self.assertEqual(self.g._read(self.g.volumes_path, [])[0]["volume_id"], "v1")
        self.assertEqual(self.g._read(self.g.root / "world.json", {})["entities"], {})
        follow = self.g.convene("调整第一卷终局", roles)
        self.assertEqual(follow["parent"], 1)
        self.assertEqual(self.g.adopt_foundation(proposal["id"]), 1)

    def test_volume_rolling_and_real_observation(self):
        proposal = self.g.convene("核心路线", Roles())
        self.g.adopt_foundation(proposal["id"])
        self.g.set_volume_target(volume_id="v1", title="追春", purpose="找到迁徙源头",
                                 start_chapter=1, end_chapter=6, conflict="边境封锁")
        self.g.save_volume_outline("v1", [
            {"number": 1, "objective": "离开故乡", "required_events": ["发现封锁"]},
            {"number": 2, "objective": "寻找通行路", "required_events": ["付出代价"]},
            {"number": 3, "objective": "选择路线", "required_events": ["改变关系"]},
            {"number": 4, "objective": "进入旧河道", "required_events": ["发现线索"]},
            {"number": 5, "objective": "面对边境议会", "required_events": ["承担代价"]},
            {"number": 6, "objective": "确定追春方向", "required_events": ["跨过边界"]},
        ])
        self.assertTrue(self.g.assess_readiness("v1")["ready"])
        state = self.g.begin_volume("v1")
        self.assertEqual(state.next_chapter, 1)
        state = self.g.record_chapter(1, compression={"events": ["发现封锁"], "state_changes": ["路线受阻"]},
                                      tag_updates={"adventure": {"status": "advancing", "evidence": "发现第一条边界"}})
        self.assertEqual(state.next_chapter, 2)
        self.assertEqual(self.g.rolling().compressed_history[0]["events"], ["发现封锁"])
        self.assertEqual(self.g.completion_report()["status"], "in_progress")

    def test_future_revision_respects_user_locks_and_close_is_explicit(self):
        proposal = self.g.convene("核心路线", Roles())
        self.g.adopt_foundation(proposal["id"])
        with self.assertRaisesRegex(ValueError, "locked_field"):
            self.g.revise_targets({"tags": []}, reason="误改")
        updated = self.g.revise_targets({"final_goal": "在边界建立新的共同体"}, reason="成稿改变了路线")
        self.assertEqual(updated["final_goal"], "在边界建立新的共同体")
        self.g.close_book(reason="作者确认核心标签已完成", author_decision="close")
        self.assertEqual(self.g._read(self.g.root / "book_status.json", {})["status"], "closed")

    def test_incomplete_foundation_cannot_open_book(self):
        proposal = self.g.convene("核心路线", Roles())
        self.g.adopt_foundation(proposal["id"])
        self.g.set_volume_target(volume_id="v1", title="短卷", purpose="试探", start_chapter=1,
                                 end_chapter=2, conflict="未知")
        self.g.save_volume_outline("v1", [{"number": 1, "objective": "开场"},
                                              {"number": 2, "objective": "转折"}])
        report = self.g.assess_readiness("v1")
        self.assertFalse(report["ready"])
        self.assertIn("volume_outline_six_chapters", report["missing"])
        with self.assertRaisesRegex(ValueError, "foundation_not_ready"):
            self.g.begin_volume("v1")

    def test_foundation_enters_world_engine_and_writing_can_request_deepening(self):
        proposal = self.g.convene("核心路线", Roles())
        self.g.adopt_foundation(proposal["id"])
        packet = self.g._read(self.g.root / "world_engine_packet.json", {})
        self.assertEqual(packet["chapter"], 0)
        self.assertIn("world_rules", packet)
        engine = self.g.world_engine()
        self.assertIn("world_axes", engine.abstract_context())
        request = self.g.request_world_deepening(
            chapter=1, requester="AuthorMind", topic="边境议会如何分配迁徙通行权",
            reason="第一卷第二章需要处理通行冲突", required_for="第二章章纲")
        self.assertEqual(self.g.world_deepening_requests(status="open")[0]["request_id"], request.request_id)
        draft = self.g.propose_core("边境议会的通行权规则", Roles(), request_id=request.request_id)
        self.assertEqual(draft["request_id"], request.request_id)
        self.g.resolve_world_deepening(request.request_id, note="会议草案已生成")
        self.assertEqual(self.g.world_deepening_requests()[0]["status"], "resolved")


if __name__ == "__main__":
    unittest.main()
