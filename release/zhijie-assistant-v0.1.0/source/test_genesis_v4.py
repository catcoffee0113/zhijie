"""Comprehensive offline acceptance suite (A1-A4, B1-B3, C1-C4, D1) for Genesis V4.

Runs entirely against real ``GenesisV4``, ``ProductionCoordinator``, ``QwenProductionClient``,
``KnowledgeBase``, ``WorldEngine``, ``ObjectWorld`` and ``expand_volume`` in temporary
directories using deterministic synthetic model responses (zero GPU/network/official data).
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from multimind.genesis import GenesisV4, NarrativeTag
from multimind.genesis.bridge import person_id
from multimind.production import (
    LitMindService,
    ProductionCoordinator,
    QwenProductionClient,
)
from multimind.production.context import compile_writer_context
from multimind.production.narrative import RollingNarrativeStore
from multimind.production.qwen import DYNAMIC_CHAPTER_SCHEMA
from multimind.world_interface import UnifiedWorldInterface


def _make_original_project(base_dir: Path, name: str = "春驿试演") -> Path:
    proj = base_dir / name
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "project.json").write_text(
        json.dumps(
            {
                "name": name,
                "creation_mode": "original",
                "active_pipeline": "genesis_v3",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return proj


def _spring_brief() -> dict:
    return {
        "title": "春驿试演",
        "tags": [
            NarrativeTag("adventure", "冒险", "旅途抉择持续改变可行路线与资源处境", "core"),
            NarrativeTag("exploration", "世界探索", "从驿站生态逐层揭示迁徙异常成因", "core"),
            NarrativeTag("bond", "同伴成长", "两位主角在利益分歧中建立信任", "goal"),
            NarrativeTag("fantasy", "玄幻", "候鸟与兽群迁徙携带可计量的生机春素", "setting"),
        ],
        "narrative_focus": "围绕迁徙兽群与驿站春券争执展开旅途冒险",
        "protagonists": ("林栖", "阿禾"),
        "secondary_structure": "双女主同行，允许阶段性向导同路",
        "target_reader": "偏爱旅途日常与严密因果抉择的读者",
        "emotional_tone": "旅途烟火日常，关键取舍沉重克制",
        "ending_tendency": "查明迁徙改道根源并守住沿途生计",
        "length_policy": "按卷推进，分卷长度随冲突自然收束",
        "core_question": "当生机必须靠追逐获得时，她们愿意为此放弃什么？",
        "locked_fields": ("protagonists", "tags", "ending_tendency"),
        "protagonist_seeds": {
            "林栖": {
                "skill": "辨识迁徙兽迹与实地测绘峡谷",
                "want": "护送驿站药苗渡过倒春寒",
                "keep": "与师姐留下的候音簧信物PRIVATE_LIN",
                "belief": "实测西谷仅宽三丈",
            },
            "阿禾": {
                "skill": "核验驿站账册与民间春券契约",
                "want": "追回佃户被挤占的催芽次序",
                "keep": "阿娘留下的旧春券存根PRIVATE_AHE",
                "belief": "深信旧舆图所载西谷宽十二丈",
            },
        },
        "desired_experiences": [
            "两个持真券的家庭在驿站相遇且双方各有道理",
            "不同认知导致路线判断分歧而非强行降智",
        ],
    }


def _long_prose(chapter: int, extra_sentence: str = "") -> str:
    """Generate >2100 chars of varied Chinese narrative prose so QwenProductionClient.write completes in 1 pass."""
    paragraphs = []
    locations = ["木廊下", "石槽旁", "药圃边", "驿道口", "账房外", "溪桥头", "草坡上", "柴棚前"]
    actions = [
        "林栖蹲下身拨开潮湿的苔藓，仔细比对泥地上残留的蹄印深浅与走向。",
        "阿禾翻开随身的麻纸账册，逐行核对昨日登记的押金数目与农户签押。",
        "冷风顺着山谷吹过木栅，檐角悬挂的铜铃发出清脆而短促的声响。",
        "村正拄着榆木拐杖走过石阶，低声叮嘱伙计把晒干的草料搬进背风处。",
        "远处的雾气渐渐散开，露出蜿蜒通往山口的碎石小径与半塌的界碑。",
        "几名药户围在炭盆旁小声计较今春的墒情，谁也不肯先一步退让。",
        "林栖将水囊系紧在腰侧，抬头望向云层缝隙里透出的一线微光。",
        "阿禾把算筹收进布袋，指尖在桌沿轻轻敲了敲，盘算着下一步的交涉筹码。",
    ]
    for idx in range(24):
        loc = locations[idx % len(locations)]
        act = actions[idx % len(actions)]
        para = (
            f"第{chapter}章第{idx + 1}节，{loc}的晨雾尚未散尽。{act}"
            f"两人交换了一个谨慎的眼神，各自记下眼前的细微变故与路途耗费，"
            f"没有急着在众人面前亮出全部底牌，只把紧要的线索暗暗记在心里。"
        )
        paragraphs.append(para)
    if extra_sentence:
        paragraphs.append(extra_sentence)
    return "\n\n".join(paragraphs)


class SyntheticV4Roles:
    """Configurable deterministic role router recording every actual prompt and schema."""

    def __init__(
        self,
        *,
        actor_marker: str = "ACTOR_HOARDING_COUNTEREXAMPLE_V1",
        valley_width: str = "三丈",
        duplicate_blockers: bool = False,
        extra_blockers: int = 0,
        interrupt_on: tuple[str, str] | None = None,
        volume_end_chapter: int = 8,
        include_uncompiled_method: bool = True,
        plan_world_requests: list[dict] | None = None,
        malicious_delta: bool = False,
        writer_Draft_override: str | None = None,
        binder_claims_override: list[dict] | None = None,
        fail_writer: bool = False,
    ):
        self.calls: list[dict] = []
        self.actor_marker = actor_marker
        self.valley_width = valley_width
        self.duplicate_blockers = duplicate_blockers
        self.extra_blockers = extra_blockers
        self.interrupt_on = interrupt_on
        self.volume_end_chapter = volume_end_chapter
        self.include_uncompiled_method = include_uncompiled_method
        self.plan_world_requests = plan_world_requests if plan_world_requests is not None else []
        self.malicious_delta = malicious_delta
        self.writer_draft_override = writer_Draft_override
        self.binder_claims_override = binder_claims_override
        self.fail_writer = fail_writer

    @staticmethod
    def _extract_packet(prompt: str) -> dict:
        marker = "只输出符合结构的中文结果。\n"
        if marker in prompt:
            raw = prompt.split(marker, 1)[1].strip()
            try:
                return json.loads(raw)
            except ValueError:
                return {}
        return {}

    def ask(self, role: str, rid: str, prompt: str, schema: dict, limit: int):
        self.calls.append({
            "role": role,
            "rid": rid,
            "prompt": prompt,
            "schema": deepcopy(schema),
            "limit": limit,
        })
        pkt = self._extract_packet(prompt)
        issue_id = str(pkt.get("issue_id", ""))
        props = schema.get("properties", {})

        if self.interrupt_on and (issue_id, role) == self.interrupt_on:
            self.interrupt_on = None
            raise RuntimeError("simulated_mid_issue_interruption")

        # --- M1 Discussion & M3 Deepening: Muse ---
        if role == "muse" and "options" in props:
            return {
                "options": [
                    {
                        "option_id": f"{issue_id or 'deep'}.muse.a",
                        "kind": "exclusive_route",
                        "premise": "兽群每季按地脉释放有限春素，草场满两份方可催芽",
                        "conditions": "兽群须与草场同地停留满一夜",
                        "cost": "每次释放消耗兽群1份储量，过度索取致兽群改道",
                        "observable_sign": "草场石槽泛起温雾，药苗芽壳松动",
                        "without_protagonists": "无主角时驿站与药户仍按旧历排号候群，歉年各自抢购路引",
                    },
                    {
                        "option_id": f"{issue_id or 'deep'}.muse.b",
                        "kind": "compatible_detail",
                        "premise": "驿站发行春券调节催芽先后，凭押金登记排序",
                        "conditions": "持券人须在兽群抵达前到驿核验",
                        "cost": "逾期只退押金，不赔误农时损失",
                        "observable_sign": "驿廊木牌每日改挂次序签",
                        "without_protagonists": "行商与佃户围绕木牌次序私下议价转手",
                    },
                ]
            }

        # --- M1 Discussion & M3 Deepening: Actor ---
        if role == "actor" and "perspectives" in props:
            return {
                "perspectives": [
                    {
                        "ref_id": f"{issue_id or 'deep'}.actor.merchant",
                        "party": "行商与大药户",
                        "livelihood_or_stake": "靠批量收购春券垄断首轮催芽",
                        "likely_action": "提前囤积押金买空前排号签",
                        "loophole_or_counterexample": f"若春券承诺包足产量，行商囤券即可逼驿站破产 [{self.actor_marker}]",
                        "loss_borne": "散户佃农即使持真券也排不到春素",
                    },
                    {
                        "ref_id": f"{issue_id or 'deep'}.actor.tenant",
                        "party": "本地佃户与驿卒",
                        "livelihood_or_stake": "靠当季药苗交租糊口",
                        "likely_action": "凑钱雇熟路人去西谷核实南群是否改道",
                        "loophole_or_counterexample": "旧图失修导致众人不敢贸然进谷",
                        "loss_borne": "错过六天窗口药苗即枯损",
                    },
                ]
            }

        # --- M1 Discussion & M3 Deepening: Audience/Reader ---
        if role in ("audience", "reader") and "feedback" in props:
            return {
                "feedback": {
                    "ref_id": f"{issue_id or 'deep'}.reader.1",
                    "desired_scene": "两户持真春券的人在驿廊木牌下对质，各自都有生计苦衷",
                    "manual_risk": "切忌长篇背诵税率条文，要用抢签与验苗动作呈现规则",
                    "missing_for_choice": "必须明确春券究竟保证拿到春素，还是只保证排队次序",
                }
            }

        # --- M1 Discussion: AuthorDecision ---
        if role == "author" and "accepted_refs" in props and "changes" in props:
            phase = str(pkt.get("phase", "sub_issue"))
            return self._build_author_decision(issue_id, phase, pkt)

        # --- M2 Compilation: 3 Binder packets ---
        if role == "binder" and "types" in props and "methods" in props:
            approved_ref = sorted(pkt.get("approved_refs", ["foundation"]))[0]
            methods = [
                {
                    "owner": "迁徙兽群",
                    "name": "释放",
                    "target": "草场",
                    "scope": "local",
                    "steps": [
                        {"op": "consume", "side": "self", "field": "储量", "value": "1"},
                        {"op": "produce", "side": "target", "field": "春素", "value": "1"},
                    ],
                    "source_ref": approved_ref,
                },
                {
                    "owner": "苗圃",
                    "name": "催芽",
                    "target": "草场",
                    "scope": "local",
                    "steps": [
                        {"op": "at_least", "side": "target", "field": "春素", "value": "2"},
                        {"op": "require", "side": "self", "field": "状态", "value": "休眠"},
                        {"op": "set", "side": "self", "field": "状态", "value": "萌发"},
                    ],
                    "source_ref": approved_ref,
                },
            ]
            if self.include_uncompiled_method:
                methods.append({
                    "owner": "苗圃",
                    "name": "越界预测",
                    "target": "草场",
                    "scope": "local",
                    "steps": [
                        {"op": "consume", "side": "target", "field": "不存在字段", "value": "1"},
                    ],
                    "source_ref": approved_ref,
                })
            return {
                "types": [
                    {
                        "name": "迁徙兽群",
                        "base": "thing",
                        "attributes": [{"name": "储量", "value": "2"}],
                        "source_ref": approved_ref,
                    },
                    {
                        "name": "草场",
                        "base": "place",
                        "attributes": [{"name": "春素", "value": "0"}],
                        "source_ref": approved_ref,
                    },
                    {
                        "name": "苗圃",
                        "base": "thing",
                        "attributes": [{"name": "状态", "value": "休眠"}],
                        "source_ref": approved_ref,
                    },
                    {
                        "name": "私造未批类",
                        "base": "thing",
                        "attributes": [],
                        "source_ref": "UNAPPROVED_BINDER_INVENTION",
                    },
                ],
                "methods": methods,
                "text_rules": [
                    {
                        "rule_id": "tr_voucher_order",
                        "content": "春券只登记优先兑付次序，逾期退押金不赔农时",
                        "reason": "社会契约需结合剧情交涉判断",
                        "source_ref": approved_ref,
                    },
                    {
                        "rule_id": "tr_fake_binder",
                        "content": "Binder私自编造的地下皇陵法则",
                        "reason": "越权测试",
                        "source_ref": "UNAPPROVED_BINDER_INVENTION",
                    },
                ],
            }

        if role == "binder" and "entities" in props and "needs" in props:
            approved_ref = sorted(pkt.get("approved_refs", ["foundation"]))[0]
            return {
                "entities": [
                    {
                        "id": "station",
                        "label": "山驿草场",
                        "kind": "地点",
                        "class_name": "草场",
                        "description": "开场山驿公共草场",
                        "attributes": [{"name": "春素", "value": "0"}],
                        "source_ref": approved_ref,
                    },
                    {
                        "id": "west",
                        "label": "西谷",
                        "kind": "地点",
                        "class_name": "草场",
                        "description": "通往南群栖息处的山谷",
                        "attributes": [
                            {"name": "春素", "value": "0"},
                            {"name": "width", "value": self.valley_width},
                        ],
                        "source_ref": approved_ref,
                    },
                    {
                        "id": "北群",
                        "label": "北群",
                        "kind": "事物",
                        "class_name": "迁徙兽群",
                        "description": "停驻山驿草场的兽群",
                        "attributes": [{"name": "储量", "value": "2"}],
                        "source_ref": approved_ref,
                    },
                    {
                        "id": "南群",
                        "label": "南群",
                        "kind": "事物",
                        "class_name": "迁徙兽群",
                        "description": "停驻西谷的兽群",
                        "attributes": [{"name": "储量", "value": "2"}],
                        "source_ref": approved_ref,
                    },
                    {
                        "id": "药苗",
                        "label": "药苗",
                        "kind": "事物",
                        "class_name": "苗圃",
                        "description": "待催芽的驿站药苗",
                        "attributes": [{"name": "状态", "value": "休眠"}],
                        "source_ref": approved_ref,
                    },
                    {
                        "id": "候音簧",
                        "label": "候音簧",
                        "kind": "事物",
                        "class_name": "thing",
                        "description": "测听兽群动向的簧片",
                        "attributes": [],
                        "source_ref": approved_ref,
                    },
                ],
                "relations": [
                    {"subject": "林栖", "predicate": "位于", "object": "station", "source_ref": approved_ref},
                    {"subject": "阿禾", "predicate": "位于", "object": "station", "source_ref": approved_ref},
                    {"subject": "村正", "predicate": "位于", "object": "station", "source_ref": approved_ref},
                    {"subject": "北群", "predicate": "位于", "object": "station", "source_ref": approved_ref},
                    {"subject": "南群", "predicate": "位于", "object": "west", "source_ref": approved_ref},
                    {"subject": "药苗", "predicate": "位于", "object": "station", "source_ref": approved_ref},
                    # Intentionally emit person -> item to verify compiler normalizes 持有 to item -> person!
                    {"subject": "林栖", "predicate": "持有", "object": "候音簧", "source_ref": approved_ref},
                ],
                "needs": [
                    {
                        "consumer": "药苗",
                        "sources": ["北群", "南群"],
                        "delay_days": 6,
                        "source_ref": approved_ref,
                    }
                ],
            }

        if role == "binder" and "component_audience" in props and "initial_memories" in props:
            approved_ref = sorted(pkt.get("approved_refs", ["foundation"]))[0]
            return {
                "entity_visibility": [
                    {"entity_id": "station", "audience": ["*"]},
                    {"entity_id": "west", "audience": ["*"]},
                    {"entity_id": "北群", "audience": ["*"]},
                    {"entity_id": "药苗", "audience": ["*"]},
                ],
                "component_audience": [
                    {"entity_id": "west", "field": "width", "audience": ["林栖", "村正"]},
                ],
                "relation_visibility": [
                    {"subject": "林栖", "predicate": "位于", "object": "station", "audience": ["*"]},
                    {"subject": "阿禾", "predicate": "位于", "object": "station", "audience": ["*"]},
                ],
                "initial_memories": [
                    {
                        "observer": "阿禾",
                        "mode": "相信",
                        "subject": "west",
                        "key": "width",
                        "value": "十二丈",
                        "source_ref": approved_ref,
                    },
                    {
                        "observer": "阿禾",
                        "mode": "推测",
                        "subject": "west",
                        "key": "pass",
                        "value": "车马可并排通行",
                        "source_ref": approved_ref,
                    },
                ],
            }

        # --- M3 Immediate WorldDelta + Updated ChapterPlan ---
        if role == "author" and "world_delta" in props and "updated_beats" in props:
            beats = [
                {
                    "id": f"imm_b{i}",
                    "purpose": f"按急补渡口规则推进第{i}步",
                    "trigger": f"承接第{i - 1}步变化" if i > 1 else "抵达急流渡口",
                    "action": f"林栖与阿禾依新规核验押签步骤{i}",
                    "obstacle": "渡户要求当场验看木签印记",
                    "constraint": "严守已采纳春券次序与渡口押签制",
                    "consequence": f"完成第{i}阶段交涉并推进过河准备",
                }
                for i in range(1, 6)
            ]
            return {
                "world_delta": {
                    "resolved_trigger_id": str(pkt.get("trigger_id", "trig_urgent")),
                    "rationale": "当章急补渡口押签规则并直接融入本章五拍执行计划",
                    "added_sub_rules": [
                        {
                            "rule_id": "r_ferry_pledge",
                            "content": "急流渡口凭双人联保木签方可夜间放船",
                            "disclosure": "public",
                        }
                    ],
                    "new_classes": [],
                    "new_cards": [],
                    "new_relations": [],
                    "new_methods": [],
                    "needs": [],
                    "visibility": [],
                    "future_outline_patches": [],
                },
                "updated_objective": "依新补联保木签规则完成夜间渡河交涉",
                "updated_hard_constraints": ["急流渡口凭双人联保木签方可夜间放船"],
                "updated_beats": beats,
                "updated_new_state_changes": ["取得渡口夜间联保放船资格"],
                "updated_planned_events": ["双人联保验签夜渡"],
            }

        # --- M3 Inter-Chapter WorldDelta ---
        if role == "author" and "resolved_trigger_id" in props and "added_sub_rules" in props:
            delta = {
                "resolved_trigger_id": str(pkt.get("trigger_id", "trig_flower_market")),
                "rationale": "补齐花市牙行验资子规则，并预登记远方花市牙人秦掌柜卡片",
                "added_sub_rules": [
                    {
                        "rule_id": "r_market_pass",
                        "content": "花市外围验路引须先核对山驿木牌次序",
                        "disclosure": "public",
                    },
                    {
                        "rule_id": "r_qin_secret_ledger",
                        "content": "秦掌柜暗中替大药行截留三成远期春素暗账SECRET_RULE",
                        "disclosure": "author_only",
                    },
                ],
                "new_classes": [],
                "new_cards": [
                    {
                        "id": "broker_qin",
                        "label": "秦掌柜",
                        "kind": "人物",
                        "class_name": "person",
                        "description": "掌管远方花市春素交割的牙人",
                        "attributes": [{"name": "立场", "value": "唯利是图"}],
                    }
                ],
                "new_relations": [],
                "new_methods": [],
                "needs": [],
                "visibility": [
                    {
                        "target_id": "broker_qin",
                        "field": "*",
                        "audience": [],
                        "disclosure": "on_contact",
                    }
                ],
                "future_outline_patches": [
                    {
                        "target_outline_id": "v1.ch.003",
                        "number": 3,
                        "objective": "按花市路引新规核验山驿木牌并追查牙行线索",
                        "required_events": ["核验花市路引木牌"],
                        "route_constraints": ["秦掌柜尚未现身山驿"],
                        "requires_fact": "无",
                        "fallback_objective": "无",
                    }
                ],
            }
            if self.malicious_delta:
                # Smuggle unauthorized top-level keys AND a past/consumed chapter patch!
                delta["initial_volumes"] = [{"volume_id": "v_hijack", "start_chapter": 1, "end_chapter": 99}]
                delta["final_goal"] = "被非法篡改的终局"
                delta["ending"] = "被非法篡改的终局"
                delta["future_outline_patches"].insert(
                    0,
                    {
                        "target_outline_id": "v1.ch.001",
                        "number": 1,
                        "objective": "非法覆盖已写完的第一章纲目",
                        "required_events": ["篡改历史"],
                        "route_constraints": [],
                        "requires_fact": "无",
                        "fallback_objective": "无",
                    },
                )
            return delta

        # --- Production Volume Outline Expander ---
        if role == "author" and "chapters" in props and "original-" in rid:
            s, e = map(int, rid.split("original-")[-1].split("-"))
            return {
                "chapters": [
                    {
                        "number": i,
                        "objective": f"第{i}章推进春券次序与谷道核查",
                        "required_events": [f"事件_{i}_核查谷道与春券"],
                        "route_constraints": ["不得提前泄露远方未登场设定"],
                        "cast": [
                            {"character_id": "林栖", "role": "测绘", "action": f"测绘行动{i}"},
                            {"character_id": "阿禾", "role": "核账", "action": f"核账行动{i}"},
                        ],
                        "pov_character": "林栖" if i % 2 == 1 else "阿禾",
                        "character_goals": [{"character_id": "林栖", "goal": "保住药苗"}],
                        "relationship_changes": ["合作加深"],
                        "scene_anchor": f"山驿节点{i}",
                    }
                    for i in range(s, e + 1)
                ]
            }

        if role == "author" and all(k.isdigit() for k in props):
            return {
                n: {
                    "before": f"第{n}章前驿站局面",
                    "question": f"第{n}章如何抉择春券与谷道",
                    "after": f"第{n}章后局势推进",
                }
                for n in props
            }

        # --- Production Chapter Roles (QwenProductionClient) ---
        if role == "muse" and "candidates" in props:
            max_items = props["candidates"].get("maxItems", 4)
            cands = [
                {
                    "route_id": "r_measure",
                    "premise": "林栖带候音簧实测谷口，阿禾在驿廊稳住持券佃户",
                    "emotional_direction": "克制默契",
                    "novelty": "分头验证春素与账册",
                    "risks": ["耽搁半日行程"],
                    "reader_payoff": "展现两人互补本领",
                    "world_impact": "确认北群当前真实储量",
                    "creative_assets": [
                        {
                            "kind": "道具",
                            "name": "木牌签",
                            "purpose": "核对排队次序",
                            "constraints": ["仅限本驿有效"],
                            "dependencies": [],
                            "introduction_hint": "挂在驿廊柱上",
                        }
                    ],
                },
                {
                    "route_id": "r_negotiate",
                    "premise": "村正出面调停两户春券次序，林栖夜间巡查草场",
                    "emotional_direction": "紧绷周旋",
                    "novelty": "借村规缓冲行商逼压",
                    "risks": ["打草惊蛇"],
                    "reader_payoff": "双方各有道理的对质",
                    "world_impact": "稳住驿站当夜秩序",
                    "creative_assets": [
                        {
                            "kind": "规则",
                            "name": "夜巡签",
                            "purpose": "约束夜入草场",
                            "constraints": ["需村正画押"],
                            "dependencies": [],
                            "introduction_hint": "村正口头申明",
                        }
                    ],
                },
            ]
            return {"candidates": cands[:max_items]}

        if role == "actor" and "advice" in props:
            cid_enum = (
                props["advice"]["items"]["properties"]
                .get("character_id", {})
                .get("enum", ["林栖"])
            )
            cid = cid_enum[0] if cid_enum else "林栖"
            return {
                "advice": [
                    {
                        "character_id": cid,
                        "knows": ["当前山驿春素紧缺"],
                        "goal": "核实北群储量并守住次序",
                        "fear": "错过催芽窗口",
                        "proposed_action": "先查石槽与木牌签再做决断",
                        "constraint": "仅凭本人已知线索行动",
                        "possible_deviation": "遇突发争执先护住药苗",
                        "planned_growth": "学会与同伴分工互信",
                        "planned_relationship_change": "从互相提防转向配合",
                        "required_experience": "共同应对驿廊对质",
                        "emotional_trajectory": "审慎到笃定",
                        "arc_stage": "起步磨合",
                    }
                ]
            }

        if role == "author" and "beats" in props:
            call_num = sum(1 for c in self.calls if c["role"] == "author" and "beats" in c["schema"].get("properties", {}))
            beats = [
                {
                    "id": f"b{i}",
                    "purpose": f"推进第{call_num}次规划节点{i}",
                    "trigger": f"承接节点{i - 1}结果" if i > 1 else "晨雾中驿廊开牌",
                    "action": f"林栖与阿禾执行第{call_num}章具体核验动作{i}",
                    "obstacle": f"现场春素与号签限制{i}",
                    "constraint": "严守春券只保次序与各自知情边界",
                    "consequence": f"产生不可逆的新状态变化{call_num}_{i}",
                }
                for i in range(1, 6)
            ]
            res = {
                "objective": f"落实第{call_num}章春素查验与次序交涉",
                "beats": beats,
                "character_goals": [{"character_id": "林栖", "goal": "查清储量"}],
                "character_growth": [{"character_id": "林栖", "planned_growth": "建立默契"}],
                "relationship_changes": [f"第{call_num}章分工配合推进"],
                "hard_constraints": ["春券只保兑付次序"],
                "inspiration_notes": ["注重驿站日常烟火细节"],
                "selected_route_id": "r_measure",
                "selected_cast": [
                    {"character_id": "林栖", "role": "主角"},
                    {"character_id": "阿禾", "role": "主角"},
                ],
                "actor_decisions": [
                    {"character_id": "林栖", "decision": "adopt", "reason": "符合实地测绘特长"},
                    {"character_id": "阿禾", "decision": "adopt", "reason": "符合契约核账特长"},
                ],
                "volume_progress": f"推进第一卷第{call_num}步核查",
                "book_progress": f"逼近迁徙异常线索第{call_num}环",
                "resolved_threads": [],
                "advanced_threads": [f"西谷路况核查线_{call_num}"],
                "new_state_changes": [f"确认第{call_num}阶段山驿储量状态"],
                "planned_events": [f"第{call_num}章驿廊核签与草场查验"],
                "repetition_risk": "避免重复描写晨雾开牌",
            }
            if "outline_decision" in props:
                res["outline_decision"] = {
                    "last_action_quote": "",
                    "knowledge_gap": "阿禾尚未亲眼丈量西谷真实宽度",
                    "missed_actions": "",
                    "new_development": f"第{call_num}章查明当场储量变化",
                    "reason": "按预定卷纲稳步推进当前条目",
                    "action": "follow",
                    "revision": "无需改纲",
                    "opening_action": "林栖在石槽旁查看北群留下的温雾",
                    "carry_forward": "待后续核查南群路线",
                }
            if "world_requests" in props:
                res["world_requests"] = deepcopy(self.plan_world_requests)
            return res

        if role == "writer":
            if self.fail_writer:
                raise RuntimeError("simulated_writer_failure")
            if self.writer_draft_override is not None:
                return {"正文": self.writer_draft_override}
            w_num = sum(1 for c in self.calls if c["role"] == "writer")
            return {"正文": _long_prose(w_num, f"北群在寒夜先散出一份春素，石槽旁记录北群储量只剩1份（第{w_num}章实证）。")}

        if role == "binder" and "claims" in props:
            if self.binder_claims_override is not None:
                return {
                    "hard_conflicts": [],
                    "warnings": [],
                    "claims": deepcopy(self.binder_claims_override),
                }
            return {
                "hard_conflicts": [],
                "warnings": [],
                "claims": [],
            }

        if role == "reader" and "macro_summary" in props:
            c_num = sum(1 for c in self.calls if c["role"] == "reader" and "macro_summary" in c["schema"].get("properties", {}))
            return {
                "ending_quote": "只把紧要的线索暗暗记在心里",
                "ending_state": f"林栖与阿禾完成第{c_num}章草场与账册查验",
                "macro_summary": f"第{c_num}章两人核对山驿木牌次序并查验北群春素余量。",
                "events": [f"完成第{c_num}章驿站核签与储量查验"],
                "state_changes": [f"记录第{c_num}章山驿状态更新"],
                "causal_consequences": ["为下一步西谷路线决断提供依据"],
                "open_threads": ["南群在西谷的真实动向待查"],
                "new_entities": [],
                "resolved_threads": [],
                "repetition_keys": [f"核签查验_{c_num}"],
            }

        raise AssertionError(f"Unhandled role={role} rid={rid} props={list(props)}")

    def _build_author_decision(self, issue_id: str, phase: str, pkt: dict) -> dict:
        actor_blob = json.dumps(pkt.get("actor_perspectives", []), ensure_ascii=False)
        upstream_blob = json.dumps(pkt.get("accepted_upstream_decisions", []), ensure_ascii=False)

        if phase == "world_operation":
            return {
                "accepted_refs": [f"{issue_id}.muse.a", f"{issue_id}.reader.1"],
                "rejected_notes": [{"ref_id": f"{issue_id}.muse.b", "reason": "留待第二轮社会制度细化"}],
                "response_to": [f"{issue_id}.actor.tenant", f"{issue_id}.reader.1"],
                "rationale": "确立迁徙兽群释放春素的物理阈值、同地限制与六天断供窗口",
                "changes": [
                    {
                        "change_id": "chg.world.overview",
                        "scope": "world_overview",
                        "target_key": "overview",
                        "summary": "群山驿道依赖迁徙兽群携春素催发药苗，地脉寒冷令春素成为紧缺生机。",
                        "details": [],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                    {
                        "change_id": "chg.world.rule1",
                        "scope": "world_rules",
                        "target_key": "spring_threshold",
                        "summary": "草场须同地积累至少两份春素方可催发休眠药苗，每次释放消耗兽群一份储量。",
                        "details": [],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                    {
                        "change_id": "chg.world.foundation",
                        "scope": "world_foundation",
                        "target_key": "ontology",
                        "summary": "春素随兽群迁徙沿山谷流转",
                        "details": [
                            {"k": "ontology", "v": "春素是可计量的迁徙生机介质"},
                            {"k": "geography", "v": "山驿草场与西谷由险峻山道相连"},
                            {"k": "history", "v": "三十年前寒潮后各驿改靠兽群迎春"},
                            {"k": "ecology", "v": "北群与南群互为药苗的替代春素供应源，全断六日后药苗受损"},
                        ],
                        "source_refs": [f"{issue_id}.muse.a", f"{issue_id}.actor.tenant"],
                    },
                    {
                        "change_id": "chg.world.axis1",
                        "scope": "world_axes",
                        "target_key": "迁徙节律轴",
                        "summary": "兽群储量有限且受惊改道",
                        "details": [
                            {"k": "axis", "v": "迁徙节律轴"},
                            {"k": "rule", "v": "同地释放扣减储量，异地无法隔空催芽"},
                            {"k": "consequence", "v": "任何额外催芽都意味着另一片草场延误"},
                        ],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                    {
                        "change_id": "chg.world.mech1",
                        "scope": "core_mechanisms",
                        "target_key": "spring_release",
                        "summary": "春素释放与催芽机制",
                        "details": [
                            {"k": "mechanism_id", "v": "spring_release"},
                            {"k": "definition", "v": "迁徙兽群在驻留草场释放春素催发休眠药苗"},
                            {"k": "operation", "v": "同地释放每次耗1份储量增1份春素，满2份催芽"},
                            {"k": "limits", "v": "异地无效，储量归零即止，断供6日进入风险期"},
                            {"k": "cost", "v": "消耗兽群有限储量并推迟下游驿站迎春"},
                            {"k": "conflict", "v": "多户药苗争抢有限春素次序"},
                        ],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                ],
                "consequences": ["下游社会制度必须解决春素不足两份时的分配次序"],
                "blocking_questions": [],
                "deferred": [],
                "resolved_ids": [issue_id],
            }

        if phase == "society_operation":
            blockers = [
                {
                    "question_id": "q.voucher.redemption",
                    "question": "春券兑付担保的是足额春素产量还是仅担保优先排队次序？",
                    "target_object": "春券制度",
                    "conflict_condition": "兽群储量不足以兑付全部有效春券",
                    "decision_needed": "界定春券兑付权利与逾期损失归属",
                    "urgency": "foundation_blocker",
                    "needed_for": "首卷驿站持券双方争执",
                    "trigger_condition": "开篇即触发",
                },
                {
                    "question_id": "q.distant.flower_market",
                    "question": "三百里外州城花市的远期春素抵押行规如何结算？",
                    "target_object": "远方花市",
                    "conflict_condition": "跨州春券贴现与牙行抽成",
                    "decision_needed": "花市牙行验资与违约分担细则",
                    "urgency": "distant_future",
                    "needed_for": "后续抵达花市或接触花市路引时",
                    "trigger_condition": "剧情推进至花市路引或州城交易线时唤醒",
                },
            ]
            if self.duplicate_blockers:
                blockers.append({
                    "question_id": "q.voucher.redemption.dup",
                    "question": "再次重复提问：春券到底保产量还是只保次序？",
                    "target_object": "春券制度",
                    "conflict_condition": "兽群储量不足以兑付全部有效春券",
                    "decision_needed": "界定春券兑付权利与逾期损失归属",
                    "urgency": "opening_blocker",
                    "needed_for": "首卷争执",
                    "trigger_condition": "开篇",
                })
            for idx in range(self.extra_blockers):
                blockers.append({
                    "question_id": f"q.extra.{idx + 1}",
                    "question": f"额外阻塞测试问题{idx + 1}：边地税卡如何折算旧银？",
                    "target_object": f"边地税卡_{idx + 1}",
                    "conflict_condition": f"折算争议_{idx + 1}",
                    "decision_needed": f"折算比例_{idx + 1}",
                    "urgency": "opening_blocker",
                    "needed_for": "边地通行",
                    "trigger_condition": "过卡时",
                })
            return {
                "accepted_refs": [f"{issue_id}.muse.b"],
                "rejected_notes": [],
                "response_to": [f"{issue_id}.actor.merchant", f"{issue_id}.reader.1"],
                "rationale": f"回应演员反例（{self.actor_marker if self.actor_marker in actor_blob else '套利反例'}），建立山驿春券登记制并就兑付缺口发起子议题",
                "changes": [
                    {
                        "change_id": "chg.soc.resource",
                        "scope": "resource_system",
                        "target_key": "spring_voucher_flow",
                        "summary": "药户缴纳押金向山驿申领春券，按木牌登记顺序使用草场春素。",
                        "details": [],
                        "source_refs": [f"{issue_id}.muse.b"],
                    },
                    {
                        "change_id": "chg.soc.inst1",
                        "scope": "institutions",
                        "target_key": "山驿公房",
                        "summary": "负责挂牌排号与保管押金的基层驿站机构",
                        "details": [
                            {"k": "name", "v": "山驿公房"},
                            {"k": "role", "v": "核验春券押金、维护草场排号木牌"},
                            {"k": "authority", "v": "有权封存争议草场但无力强令兽群留驻"},
                            {"k": "impact", "v": "短缺时优先保全驿站官苗与前排契约"},
                        ],
                        "source_refs": [f"{issue_id}.muse.b", f"{issue_id}.actor.merchant"],
                    },
                    {
                        "change_id": "chg.soc.wf",
                        "scope": "world_foundation",
                        "target_key": "society",
                        "summary": "山驿农户、药户与行商围绕迁徙季结成契约社会",
                        "details": [
                            {"k": "society", "v": "佃户靠早春药苗完租，行商跨驿收购优先签"},
                            {"k": "culture", "v": "迎春挂签礼俗与忌惊扰驻群的乡规"},
                            {"k": "power_structure", "v": "山驿公房管排号、村正调停乡邻、药行掌握现银"},
                        ],
                        "source_refs": [f"{issue_id}.muse.b"],
                    },
                    {
                        "change_id": "chg.soc.conflict1",
                        "scope": "world_conflicts",
                        "target_key": "voucher_shortage",
                        "summary": "行商囤签与本地佃户救苗的紧迫冲突",
                        "details": [
                            {"k": "conflict_id", "v": "voucher_shortage"},
                            {"k": "sides", "v": "囤券行商 vs 急需催芽的本地佃户与护苗人"},
                            {"k": "root", "v": "单群春素储量有限而持券需求超额"},
                            {"k": "stakes", "v": "六日内得不到春素的药苗将彻底失收"},
                            {"k": "visible_form", "v": "驿廊木牌下的排号对质与抢探西谷南群"},
                            {"k": "long_term", "v": "牵出上游兽群改道与跨州春素买断暗流"},
                        ],
                        "source_refs": [f"{issue_id}.actor.merchant", f"{issue_id}.actor.tenant"],
                    },
                ],
                "consequences": ["兑付边界待子议题裁定后合入首卷冲突"],
                "blocking_questions": blockers,
                "deferred": [
                    {
                        "topic_id": "trig_flower_market",
                        "topic": "远方州城花市春素远期交割与牙人暗账规矩",
                        "trigger_condition": "当章纲推进到查验花市路引或接触花市来客时唤醒",
                        "needed_for": "花市支线与跨驿交易",
                    }
                ],
                "resolved_ids": [issue_id],
            }

        if phase == "sub_issue":
            return {
                "accepted_refs": [f"{issue_id}.muse.b"],
                "rejected_notes": [{"ref_id": f"{issue_id}.muse.a", "reason": "包足产量会导致驿站破产，不可行"}],
                "response_to": [f"{issue_id}.actor.merchant", f"{issue_id}.reader.1"],
                "rationale": "采纳春券只保兑付次序原则，堵住囤券逼赔漏洞并保留农时紧迫感",
                "changes": [
                    {
                        "change_id": "chg.sub.order_only",
                        "scope": "local_constraint",
                        "target_key": "voucher_order_only",
                        "summary": "春券只保兑付次序不保足额春素，逾期可退押金但误农时损失自负。",
                        "details": [
                            {"k": "rule", "v": "春券只保兑付次序不保足额春素"},
                            {"k": "effect", "v": "后排药户必须设法探明西谷南群才能自救"},
                        ],
                        "source_refs": [f"{issue_id}.muse.b", f"{issue_id}.actor.merchant"],
                    }
                ],
                "consequences": ["行商无法靠逼赔获利，后排佃户只能冒险请主角核实西谷南群路线"],
                "blocking_questions": [],
                "deferred": [],
                "resolved_ids": ["q.voucher.redemption"],
            }

        if phase == "characters_direction":
            return {
                "accepted_refs": [f"{issue_id}.muse.a"],
                "rejected_notes": [],
                "response_to": [f"{issue_id}.actor.tenant", f"{issue_id}.reader.1"],
                "rationale": "赋予林栖实地测绘与阿禾契约核账的互补条件，锁定分卷与终局方向",
                "changes": [
                    {
                        "change_id": "chg.char.lin",
                        "scope": "protagonist_links",
                        "target_key": "林栖",
                        "summary": "林栖掌握候音簧与西谷实测经验",
                        "details": [
                            {"k": "character", "v": "林栖"},
                            {"k": "position", "v": "山驿巡路测绘人"},
                            {"k": "resources", "v": "持有候音簧，知晓西谷实宽三丈"},
                            {"k": "lacks", "v": "不擅官面契约与账册交涉"},
                            {"k": "obligation", "v": "护住驿站药苗不致断绝"},
                        ],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                    {
                        "change_id": "chg.char.ahe",
                        "scope": "protagonist_links",
                        "target_key": "阿禾",
                        "summary": "阿禾熟悉春券账册但依赖旧舆图",
                        "details": [
                            {"k": "character", "v": "阿禾"},
                            {"k": "position", "v": "替佃户核账申诉的账房学徒"},
                            {"k": "resources", "v": "掌握历年春券存根与押金细账"},
                            {"k": "lacks", "v": "未曾亲入西谷，暂据旧图以为谷宽十二丈"},
                            {"k": "obligation", "v": "替后排佃户争回一线催芽生机"},
                        ],
                        "source_refs": [f"{issue_id}.muse.b"],
                    },
                    {
                        "change_id": "chg.char.growth.lin",
                        "scope": "character_growth",
                        "target_key": "林栖",
                        "summary": "从独行隐忍到学会与同伴共担抉择代价",
                        "details": [
                            {"k": "character", "v": "林栖"},
                            {"k": "direction", "v": "敢于公开实测真相并承担改道责任"},
                            {"k": "pressure", "v": "公开窄谷真相会令部分药户放弃旧路"},
                        ],
                        "source_refs": [f"{issue_id}.reader.1"],
                    },
                    {
                        "change_id": "chg.char.growth.ahe",
                        "scope": "character_growth",
                        "target_key": "阿禾",
                        "summary": "从只信纸面旧契到直面山野实情",
                        "details": [
                            {"k": "character", "v": "阿禾"},
                            {"k": "direction", "v": "跳出旧图成见，用新契约协调众人自救"},
                            {"k": "pressure", "v": "春券只保次序令纸面争辩无法凭空变出春素"},
                        ],
                        "source_refs": [f"{issue_id}.reader.1"],
                    },
                    {
                        "change_id": "chg.char.goal",
                        "scope": "final_goal",
                        "target_key": "book_ending",
                        "summary": "查明上游兽群改道根源，重建不牺牲底层生计的迎春秩序。",
                        "details": [],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                    {
                        "change_id": "chg.char.conflict",
                        "scope": "main_conflict",
                        "target_key": "main_conflict",
                        "summary": "有限春素次序争夺与上游迁徙异常之间的矛盾。",
                        "details": [],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                    {
                        "change_id": "chg.char.fs1",
                        "scope": "foreshadowing",
                        "target_key": "fs_reed_echo",
                        "summary": "候音簧在北群驻留时出现异常双频回响，暗示上游水脉变动",
                        "details": [
                            {"k": "setup", "v": "山驿草场测听北群回响异常"},
                            {"k": "expected_payoff", "v": "揭示上游花市截流春素真相"},
                        ],
                        "source_refs": [f"{issue_id}.muse.a"],
                    },
                    {
                        "change_id": "chg.char.vol1",
                        "scope": "initial_volumes",
                        "target_key": "v1",
                        "summary": "第一卷围绕山驿春券次序争执与西谷探路展开",
                        "details": [
                            {"k": "volume_id", "v": "v1"},
                            {"k": "title", "v": "山驿争春"},
                            {"k": "purpose", "v": "解决山驿药苗催芽燃眉之急并核实西谷南群路线"},
                            {"k": "start_chapter", "v": "1"},
                            {"k": "end_chapter", "v": str(self.volume_end_chapter)},
                            {"k": "conflict", "v": "春券只保次序下后排佃户与囤签行商的去留抉择"},
                        ],
                        "source_refs": [f"{issue_id}.muse.a", f"{issue_id}.reader.1"],
                    },
                ],
                "consequences": ["首卷必须在山驿与西谷之间围绕次序规则做出路线选择"],
                "blocking_questions": [],
                "deferred": [],
                "resolved_ids": [issue_id],
            }

        # opening_region (Round 4)
        order_rule_active = "只保兑付次序" in upstream_blob
        conflict_text = (
            "因春券只保兑付次序，后排药户押金退回仍救不了药苗，只能争相雇人冒险进西谷引南群"
            if order_rule_active
            else "药户围绕春素分配发生一般争执"
        )
        return {
            "accepted_refs": [f"{issue_id}.muse.a", f"{issue_id}.muse.b"],
            "rejected_notes": [],
            "response_to": [f"{issue_id}.actor.tenant", f"{issue_id}.reader.1"],
            "rationale": "结合上游已采纳的次序规则，落地山驿草场与西谷路径、配角村正知情边界及两层揭示计划",
            "changes": [
                {
                    "change_id": "chg.open.region",
                    "scope": "opening_region",
                    "target_key": "山驿草场",
                    "summary": conflict_text,
                    "details": [
                        {"k": "name", "v": "山驿草场"},
                        {"k": "normal_life", "v": "平日驿卒喂马晒药，农户按木牌次序领水育苗"},
                        {"k": "conflict", "v": conflict_text},
                        {"k": "routes", "v": "山驿草场至驿廊公房步行一刻；山驿草场经碎石坡至西谷口半日路程"},
                        {"k": "boundaries", "v": "西谷以西风雪封山，未经核实路宽车马难行"},
                    ],
                    "source_refs": [f"{issue_id}.muse.a"],
                },
                {
                    "change_id": "chg.open.humanities",
                    "scope": "starting_humanities",
                    "target_key": "daily_life",
                    "summary": "山驿居民按候鸟与木牌节律劳作",
                    "details": [
                        {"k": "customs", "v": "迎春挂木牌签，开槽前敬热茶"},
                        {"k": "economy", "v": "药苗育种、车马脚力与春券押金流转"},
                        {"k": "daily_life", "v": "晨起核牌验槽，午后修补篱笆晾晒药根"},
                        {"k": "beliefs", "v": "信奉顺应兽道不强拦迁徙"},
                        {"k": "taboos", "v": "严禁夜里在驻留草场鸣锣惊群"},
                        {"k": "local_conflict", "v": conflict_text},
                        {"k": "protagonist_entry", "v": "林栖巡草场测储量，阿禾携佃户旧券到驿廊核牌相遇"},
                    ],
                    "source_refs": [f"{issue_id}.muse.b"],
                },
                {
                    "change_id": "chg.open.cast.elder",
                    "scope": "initial_cast",
                    "target_key": "村正",
                    "summary": "熟悉早年山崩实情的老村正",
                    "details": [
                        {"k": "character", "v": "村正"},
                        {"k": "role", "v": "山驿乡邻调停人"},
                        {"k": "relation_to_protagonists", "v": "委托林栖巡路、劝阿禾勿轻信旧图"},
                        {"k": "desire", "v": "保住全村药苗不闹出械斗"},
                        {"k": "knowledge_boundary", "v": "与林栖一样知晓西谷塌方后实宽三丈，不知花市暗账"},
                    ],
                    "source_refs": [f"{issue_id}.actor.tenant"],
                },
                {
                    "change_id": "chg.open.reveal1",
                    "scope": "reveal_plan",
                    "target_key": "开篇层",
                    "summary": "先通过驿廊木牌对质展现春券只保次序与北群储量紧缺",
                    "details": [
                        {"k": "stage", "v": "开篇层"},
                        {"k": "reveal", "v": "北群储量仅够催发一处药苗且春券只保排队次序"},
                        {"k": "setup", "v": "两户持真券药农在木牌下相遇"},
                        {"k": "conceal", "v": "西谷真实宽度与上游改道远因暂不揭破"},
                        {"k": "consequence", "v": "迫使两人决定是否去西谷探查南群"},
                    ],
                    "source_refs": [f"{issue_id}.reader.1"],
                },
                {
                    "change_id": "chg.open.reveal2",
                    "scope": "reveal_plan",
                    "target_key": "卷中层",
                    "summary": "实地勘测揭开旧图十二丈与实宽三丈的认知落差",
                    "details": [
                        {"k": "stage", "v": "卷中层"},
                        {"k": "reveal", "v": "西谷塌方后仅宽三丈，大车无法通行只能轻装引群"},
                        {"k": "setup", "v": "阿禾携带旧图与林栖同行至谷口核验"},
                        {"k": "conceal", "v": "远方州城花市截留暗账留待后续卷触发"},
                        {"k": "consequence", "v": "改用轻装分引方案化解首卷危机"},
                    ],
                    "source_refs": [f"{issue_id}.reader.1"],
                },
            ],
            "consequences": ["开场地区建卡清单齐备，可进入3包Binder编译与试演"],
            "blocking_questions": [],
            "deferred": [],
            "resolved_ids": [issue_id],
        }


class GenesisV4AcceptanceTests(unittest.TestCase):
    """Executable acceptance tests mapping directly to A1-A4, B1-B3, C1-C4, and D1."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)

    # ------------------------------------------------------------------
    # A1: Project isolation & continuation rejection
    # ------------------------------------------------------------------
    def test_A1_project_isolation_and_continuation_rejection(self):
        proj_a = _make_original_project(self.tmp_path / "root_a", name="同名测试书")
        proj_b = _make_original_project(self.tmp_path / "root_b", name="同名测试书")

        ga = GenesisV4(proj_a)
        gb = GenesisV4(proj_b)

        brief_a = _spring_brief()
        brief_a["title"] = "同名测试书"
        brief_b = _spring_brief()
        brief_b["title"] = "同名测试书"
        brief_b["core_question"] = "另一根目录完全独立的命题"

        ga.create_brief(**brief_a)
        gb.create_brief(**brief_b)

        run_a = ga.start_genesis(seed="seed_root_a", extra_budget=1)
        run_b = gb.start_genesis(seed="seed_root_b", extra_budget=2)

        roles_a = SyntheticV4Roles(actor_marker="MARKER_ONLY_IN_A", valley_width="三丈")
        roles_b = SyntheticV4Roles(actor_marker="MARKER_ONLY_IN_B", valley_width="五丈")

        res_a = ga.continue_genesis(run_a["id"], roles_a)
        res_b = gb.continue_genesis(run_b["id"], roles_b)

        draft_a = ga.compile_opening(res_a["id"], roles_a)
        ed_a = ga.adopt_opening(draft_a["id"])
        self.assertEqual(ed_a, 1)
        self.assertEqual(gb.current()[0], 0)
        self.assertIsNone(gb.foundation())
        self.assertNotIn("MARKER_ONLY_IN_A", json.dumps(res_b, ensure_ascii=False))
        self.assertNotIn("MARKER_ONLY_IN_B", json.dumps(res_a, ensure_ascii=False))

        # Imported / continuation project must be rejected by GenesisV4.
        cont_proj = self.tmp_path / "imported_cont"
        cont_proj.mkdir()
        (cont_proj / "project.json").write_text(
            json.dumps({"name": "旧续写书", "creation_mode": "continuation", "imported": True}),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "original_project_required"):
            GenesisV4(cont_proj)

        source_proj = _make_original_project(self.tmp_path / "with_source", name="伪原创")
        (source_proj / "volume1_source.txt").write_text("已有第一卷原文", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "original_project_required"):
            GenesisV4(source_proj)

    # ------------------------------------------------------------------
    # A2: Four-round serial order, Reader/Actor isolation & untouched KB
    # ------------------------------------------------------------------
    def test_A2_four_round_backbone_and_reader_actor_isolation(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())

        events = []
        run = g.start_genesis(seed="游春兽迁徙与春素", extra_budget=0)
        roles = SyntheticV4Roles(actor_marker="UNIQUE_ACTOR_SECRET_TOKEN_7788")
        final_run = g.continue_genesis(run["id"], roles, notify=lambda **kw: events.append(kw))

        self.assertEqual(final_run["status"], "converged")
        self.assertTrue(final_run["stage1_readiness"]["ready"])
        # Mid-meeting and pre-adoption: KB has zero chapters and no foundation.json exists yet!
        self.assertFalse(g.foundation_path.exists())
        self.assertFalse((g.root / "knowledge").exists())

        # Group actual recorded model calls by issue_id.
        by_issue: dict[str, list[dict]] = {}
        for call in roles.calls:
            pkt = roles._extract_packet(call["prompt"])
            iid = pkt.get("issue_id", "")
            by_issue.setdefault(iid, []).append(call)

        self.assertEqual(
            list(by_issue.keys()),
            ["world.01", "society.02", "characters.03", "opening.04"],
        )

        prev_decision_id = ""
        for iid in ("world.01", "society.02", "characters.03", "opening.04"):
            seq_roles = [c["role"] for c in by_issue[iid]]
            # In characters.03, actor runs per protagonist, still strictly between muse and audience!
            self.assertEqual(seq_roles[0], "muse")
            self.assertEqual(seq_roles[-2], "audience")
            self.assertEqual(seq_roles[-1], "author")
            self.assertTrue(all(r == "actor" for r in seq_roles[1:-2]))

            reader_prompt = by_issue[iid][-2]["prompt"]
            author_prompt = by_issue[iid][-1]["prompt"]
            self.assertNotIn("UNIQUE_ACTOR_SECRET_TOKEN_7788", reader_prompt)
            self.assertIn("UNIQUE_ACTOR_SECRET_TOKEN_7788", author_prompt)
            self.assertIn(f"{iid}.reader.1", author_prompt)

            if iid == "characters.03":
                actor_calls = by_issue[iid][1:-2]
                self.assertEqual(len(actor_calls), 2)
                self.assertIn("PRIVATE_LIN", actor_calls[0]["prompt"])
                self.assertNotIn("PRIVATE_AHE", actor_calls[0]["prompt"])
                self.assertIn("PRIVATE_AHE", actor_calls[1]["prompt"])
                self.assertNotIn("PRIVATE_LIN", actor_calls[1]["prompt"])

            if prev_decision_id:
                self.assertIn(prev_decision_id, by_issue[iid][0]["prompt"])
            dec = next(d for d in final_run["decisions"] if d["issue_id"] == iid)
            prev_decision_id = dec["decision_id"]

        # Verify notify events include required structured fields.
        self.assertTrue(any(e["status"] == "request_started" and e["run_id"] == run["id"] for e in events))
        self.assertTrue(any(e["status"] == "reply_saved" and e["artifact_id"] for e in events))
        self.assertTrue(any(e["status"] == "decision_adopted" and e["artifact_id"].startswith("dec.") for e in events))

    # ------------------------------------------------------------------
    # A3: Sub-issue recursion on voucher gap, distant flower market deferred,
    #     and Actor counterexample replacement changing actual Author prompt
    # ------------------------------------------------------------------
    def test_A3_sub_issue_recursion_deferred_trigger_and_counterexample_replacement(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())

        run = g.start_genesis(seed="春券囤积与兑付测试", extra_budget=2)
        roles_v1 = SyntheticV4Roles(actor_marker="HOARDING_LOOPHOLE_ALPHA")
        done_v1 = g.continue_genesis(run["id"], roles_v1)

        issue_ids = [i["id"] for i in done_v1["issues"]]
        # Only 1 sub-issue created (for voucher redemption), NOT for distant flower market!
        self.assertIn("society.02.sub.01", issue_ids)
        self.assertEqual(done_v1["extra_used"], 1)
        sub_issue = next(i for i in done_v1["issues"] if i["id"] == "society.02.sub.01")
        self.assertEqual(sub_issue["parent_id"], "society.02")
        self.assertIn("兑付", sub_issue["question"])

        # Parent issue recovered with supplement reference, without re-running society.02's models.
        soc_dec = next(d for d in done_v1["decisions"] if d["issue_id"] == "society.02")
        self.assertEqual(soc_dec["supplemented_by"], ["society.02.sub.01"])
        soc_author_calls = [
            c for c in roles_v1.calls
            if c["role"] == "author" and roles_v1._extract_packet(c["prompt"]).get("issue_id") == "society.02"
        ]
        self.assertEqual(len(soc_author_calls), 1)

        # First-volume conflict/choice genuinely reflects the sub-issue's "只保兑付次序" rule!
        assembled = done_v1["assembled_foundation"]
        self.assertIn("只保兑付次序", assembled["opening_region"]["conflict"])
        self.assertTrue(any("只保兑付次序" in r for r in assembled["world_rules"]))

        # Distant flower market remained a trigger/unknown only, not a sub-meeting.
        trigger_ids = [t["trigger_id"] for t in assembled["structured_triggers"]]
        self.assertIn("trig_flower_market", trigger_ids)
        self.assertFalse(any("花市" in i["question"] for i in done_v1["issues"] if i["phase"] == "sub_issue"))

        # Replace Actor counterexample in society.02 and verify selective invalidation + Author input change!
        inv = g.invalidate_step(run["id"], "society.02", "actor")
        self.assertNotIn("world.01", inv["invalidated_issues"])
        self.assertIn("society.02", inv["invalidated_issues"])

        roles_v2 = SyntheticV4Roles(actor_marker="REPLACED_COUNTEREXAMPLE_BETA_99")
        done_v2 = g.continue_genesis(run["id"], roles_v2)
        self.assertEqual(done_v2["status"], "converged")

        called_issues_v2 = [roles_v2._extract_packet(c["prompt"]).get("issue_id") for c in roles_v2.calls]
        # world.01 was NOT re-called at all!
        self.assertNotIn("world.01", called_issues_v2)
        # society.02 muse and audience were reused from step checkpoint, while actor and author ran!
        soc_roles_v2 = [
            c["role"] for c in roles_v2.calls
            if roles_v2._extract_packet(c["prompt"]).get("issue_id") == "society.02"
        ]
        self.assertEqual(soc_roles_v2, ["actor", "author"])
        soc_author_prompt_v2 = next(
            c["prompt"] for c in roles_v2.calls
            if c["role"] == "author" and roles_v2._extract_packet(c["prompt"]).get("issue_id") == "society.02"
        )
        self.assertIn("REPLACED_COUNTEREXAMPLE_BETA_99", soc_author_prompt_v2)
        self.assertNotIn("HOARDING_LOOPHOLE_ALPHA", soc_author_prompt_v2)

    # ------------------------------------------------------------------
    # A4: Dedup, budget cap, visible unresolved gaps & step-level resume
    # ------------------------------------------------------------------
    def test_A4_dedup_budget_cap_and_mid_issue_checkpoint_resume(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())

        run = g.start_genesis(seed="中断恢复与预算上限", extra_budget=1)
        roles_1 = SyntheticV4Roles(
            duplicate_blockers=True,
            extra_blockers=2,
            interrupt_on=("society.02", "audience"),
        )
        with self.assertRaisesRegex(RuntimeError, "simulated_mid_issue_interruption"):
            g.continue_genesis(run["id"], roles_1)

        # Reopen in a brand-new GenesisV4 instance and resume!
        g_reopened = GenesisV4(proj)
        roles_2 = SyntheticV4Roles(duplicate_blockers=True, extra_blockers=2)
        resumed = g_reopened.continue_genesis(run["id"], roles_2)

        self.assertEqual(resumed["status"], "converged")
        # Completed roles before interruption (all of world.01 + society.02 muse & actor) must NOT repeat!
        resumed_pairs = [
            (roles_2._extract_packet(c["prompt"]).get("issue_id"), c["role"])
            for c in roles_2.calls
        ]
        self.assertNotIn(("world.01", "muse"), resumed_pairs)
        self.assertNotIn(("world.01", "author"), resumed_pairs)
        self.assertNotIn(("society.02", "muse"), resumed_pairs)
        self.assertNotIn(("society.02", "actor"), resumed_pairs)
        self.assertEqual(resumed_pairs[0], ("society.02", "audience"))

        # Duplicate blocking question was deduplicated; sub-issues strictly capped at extra_budget == 1!
        self.assertEqual(resumed["extra_used"], 1)
        self.assertEqual(len([i for i in resumed["issues"] if i["phase"] == "sub_issue"]), 1)
        self.assertGreaterEqual(len(resumed["deduplicated_questions"]), 1)
        # Budget-overflow questions remain explicitly visible in unresolved_gaps!
        self.assertEqual(len(resumed["unresolved_gaps"]), 2)
        self.assertEqual(len(resumed["assembled_foundation"]["unresolved_gaps"]), 2)
        # Zero monolithic AUTHOR_FOUNDATION calls occurred.
        for c in [*roles_1.calls, *roles_2.calls]:
            self.assertNotIn("world_foundation", c["schema"].get("properties", {}))

    # ------------------------------------------------------------------
    # B1: Pre-adoption compile from approved decisions only, T0 views & reopen
    # ------------------------------------------------------------------
    def test_B1_pre_adoption_compile_t0_views_and_persistence_across_reopen(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())
        roles = SyntheticV4Roles()
        run = g.continue_genesis(g.start_genesis(seed="建卡与T0测试")["id"], roles)

        draft = g.compile_opening(run["id"], roles)
        # Unapproved Binder rules/classes must be quarantined, never compiled!
        quar_reasons = [q["reason"] for q in draft["quarantined"]]
        self.assertIn("unapproved_source_ref", quar_reasons)
        self.assertIn("unapproved_binder_rule", quar_reasons)
        self.assertNotIn("私造未批类", draft["definition"]["types"])

        # Pre-adoption: still no foundation.json or sealed KB!
        self.assertFalse(g.foundation_path.exists())
        self.assertFalse((g.root / "knowledge").exists())

        # Adopt opening -> establishes T0 BEFORE volume outline generation!
        edition = g.adopt_opening(draft["id"])
        self.assertEqual(edition, 1)
        kb = g.knowledge_base()
        self.assertEqual(kb.head(), 0)
        self.assertTrue(kb.has_opening())
        with self.assertRaises(ValueError):
            kb.append(0, "伪造零章原文", [], expected=0)

        # Read T0 per-character views and initial locations BEFORE volume outline exists!
        world_pkt, actor_views = kb.world_and_actors(chapter=0)
        self.assertIn("林栖", actor_views)
        self.assertIn("阿禾", actor_views)
        self.assertIn("村正", actor_views)

        eng = g.world_engine()
        self.assertEqual(len(eng.state.events), 0)
        self.assertEqual(eng.state.visible("林栖").location("林栖"), "station")
        self.assertEqual(eng.state.visible("阿禾").location("阿禾"), "station")
        # Verify 持有 relation direction was normalized to item -> person (候音簧 -> 林栖).
        holding_edges = [
            r for r in world_pkt["relations"]
            if r["key"] == "持有" and r["subject"] == "候音簧" and r["target"] == "林栖"
        ]
        self.assertEqual(len(holding_edges), 1)

        # Reopen fresh GenesisV4 instance: derived types, attributes, methods and permissions persist!
        g2 = GenesisV4(proj)
        defn2 = g2.active_definition()
        self.assertIsNotNone(defn2)
        self.assertIn("迁徙兽群", defn2.types)
        self.assertIn("草场", defn2.types)
        self.assertIn("苗圃", defn2.types)
        self.assertEqual({m["name"] for m in defn2.methods}, {"释放", "催芽"})
        self.assertEqual(defn2.entities["北群"]["components"]["储量"], 2)
        self.assertEqual(set(defn2.component_audience["west"]["width"]), {"林栖", "村正"})

    # ------------------------------------------------------------------
    # B2: Appendix trials, shortage delay, live KB update & uncompiled guard
    # ------------------------------------------------------------------
    def test_B2_sandbox_trials_shortage_live_kb_overlay_and_uncompiled_method_guard(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())
        roles = SyntheticV4Roles(include_uncompiled_method=True)
        run = g.continue_genesis(g.start_genesis(seed="附录试演验证")["id"], roles)
        draft = g.compile_opening(run["id"], roles)
        g.adopt_opening(draft["id"])

        give = {"actor": "北群", "method": "释放", "target": "station"}
        remote_give = {"actor": "南群", "method": "释放", "target": "station"}
        sprout = {"actor": "药苗", "method": "催芽", "target": "station"}

        # 1. Remote release fails with different_location
        r_remote = g.trial_actions([remote_give])
        self.assertFalse(r_remote["succeeded"])
        self.assertIn("different_location", r_remote["reason"])

        # 2. Single release + sprout fails with below_threshold
        r_low = g.trial_actions([give, sprout])
        self.assertFalse(r_low["succeeded"])
        self.assertIn("below_threshold", r_low["reason"])

        # 3. Triple release fails with insufficient
        r_insuff = g.trial_actions([give, give, give])
        self.assertFalse(r_insuff["succeeded"])
        self.assertIn("insufficient", r_insuff["reason"])

        # 4. Double local release + sprout succeeds in sandbox without mutating KB!
        r_ok = g.trial_actions([give, give, sprout])
        self.assertTrue(r_ok["succeeded"])
        self.assertEqual(r_ok["status"], "hypothesis")
        self.assertEqual(r_ok["state"]["entities"]["北群"]["components"]["储量"], 0)
        self.assertEqual(r_ok["state"]["entities"]["药苗"]["components"]["状态"], "萌发")
        self.assertEqual(g.knowledge_base().head(), 0)
        self.assertEqual(
            g.knowledge_base().view(chapter=0, story=0, role="world").value("北群", "储量"),
            2,
        )

        # 5. Supply shortage: losing 北群 alone does not trigger 药苗 shortage; losing both affects 药苗 at day 6.
        s_one = g.analyze_shortage(["北群"], horizon=10)
        self.assertNotIn("药苗", s_one["affected_from_day"])
        s_both = g.analyze_shortage(["北群", "南群"], horizon=10)
        self.assertEqual(s_both["affected_from_day"].get("药苗"), 6)

        # 6. Uncompiled method MUST NOT report trial success!
        r_uncompiled = g.trial_actions([{"actor": "药苗", "method": "越界预测", "target": "station"}])
        self.assertFalse(r_uncompiled["succeeded"])
        self.assertEqual(r_uncompiled["status"], "compile_failed")
        self.assertIn("uncompiled_method", r_uncompiled["reason"])

        # 7. Commit a real prose chapter updating 北群.储量 -> 1, then verify trial reads live value 1!
        g.generate_volume_outline("v1", roles)
        g.begin_volume("v1")
        quote_line = "石槽旁记录北群储量只剩1份（第1章实证）。"
        roles.binder_claims_override = [
            {
                "subject": "北群",
                "kind": "component",
                "key": "储量",
                "value": 1,
                "quote": quote_line,
                "audience": ["林栖", "阿禾"],
                "reader": True,
                "materiality": "major",
                "epistemic": "fact",
            }
        ]
        from test_production_architecture import _FakeLitMind
        kb = g.knowledge_base()
        client = QwenProductionClient(roles, advisory_only=True)
        co = ProductionCoordinator(
            kb,
            branch=kb.MAIN,
            litmind=LitMindService(_FakeLitMind()),
            planner=client.plan,
            writer=client.write,
            binder=client.bind,
            compressor=client.compress_chapter,
            muse=client.muse,
            actor=client.actor,
            narrative_slice_provider=g.narrative_slice,
            advisory_only=True,
        )

        ch1 = g.run_original_chapter(co, roles)
        self.assertEqual(ch1.committed_version, 1, ch1.error)
        self.assertEqual(kb.view(chapter=1, story=99999, role="world").value("北群", "储量"), 1)

        # Now 2 releases must FAIL with insufficient because live KB has 储量 == 1!
        r_after_ch1 = g.trial_actions([give, give, sprout])
        self.assertFalse(r_after_ch1["succeeded"])
        self.assertIn("insufficient:储量", r_after_ch1["reason"])
        # Single release leaves 0!
        r_single_after_ch1 = g.trial_actions([give])
        self.assertTrue(r_single_after_ch1["succeeded"])
        self.assertEqual(r_single_after_ch1["state"]["entities"]["北群"]["components"]["储量"], 0)

    # ------------------------------------------------------------------
    # B3: Epistemic non-interference ("三丈" vs "一丈") & belief transitions
    # ------------------------------------------------------------------
    def test_B3_epistemic_noninterference_and_belief_transitions(self):
        def build_world(subdir: str, width_val: str):
            p = _make_original_project(self.tmp_path / subdir, name="西谷认知试演")
            gv = GenesisV4(p)
            gv.create_brief(**_spring_brief())
            r = SyntheticV4Roles(valley_width=width_val)
            run = gv.continue_genesis(gv.start_genesis(seed="认知隔离")["id"], r)
            draft = gv.compile_opening(run["id"], r)
            gv.adopt_opening(draft["id"])
            return gv, r

        g_three, roles_three = build_world("w_three", "三丈")
        g_one, roles_one = build_world("w_one", "一丈")

        kb_three = g_three.knowledge_base()
        kb_one = g_one.knowledge_base()

        # Public place "west" is shared in both worlds for 阿禾, while width is hidden.
        pkt_ahe_3 = kb_three.view(chapter=0, story=0, role="actor", actor="阿禾").packet()
        pkt_ahe_1 = kb_one.view(chapter=0, story=0, role="actor", actor="阿禾").packet()
        self.assertIn("west", pkt_ahe_3["entities"])
        self.assertEqual(
            json.dumps(pkt_ahe_3, ensure_ascii=False, sort_keys=True),
            json.dumps(pkt_ahe_1, ensure_ascii=False, sort_keys=True),
        )
        # Meanwhile 林栖 is authorized to know width, so 林栖's views differ!
        pkt_lin_3 = kb_three.view(chapter=0, story=0, role="actor", actor="林栖").packet()
        pkt_lin_1 = kb_one.view(chapter=0, story=0, role="actor", actor="林栖").packet()
        self.assertNotEqual(
            json.dumps(pkt_lin_3, ensure_ascii=False, sort_keys=True),
            json.dumps(pkt_lin_1, ensure_ascii=False, sort_keys=True),
        )

        # Verify actual QwenProductionClient.actor prompt strings for 阿禾 are byte-identical!
        def capture_actor_prompt(gv: GenesisV4, actor_name: str) -> str:
            kb = gv.knowledge_base()
            api = UnifiedWorldInterface(kb, branch=kb.MAIN, litmind=None)
            probe_roles = SyntheticV4Roles()
            client = QwenProductionClient(probe_roles)
            ctx = api.actor_context(
                actor=actor_name,
                chapter=1,
                task="评估西谷通行方案",
                recent_text="旁白不应泄露的秘密文本",
            )
            client.actor(
                replace(
                    ctx,
                    narrative_slice={
                        "mode": "volume_rolling",
                        "compressed_history": [{"events": ["全局摘要隐藏秘密"]}],
                    },
                )
            )
            return probe_roles.calls[-1]["prompt"]

        prompt_ahe_3 = capture_actor_prompt(g_three, "阿禾")
        prompt_ahe_1 = capture_actor_prompt(g_one, "阿禾")
        self.assertEqual(prompt_ahe_3, prompt_ahe_1)
        self.assertIn("十二丈", prompt_ahe_3)
        self.assertIn("相信", prompt_ahe_3)
        for forbidden in ("三丈", "一丈", "旁白不应泄露", "全局摘要隐藏秘密", "误信", "false_belief"):
            self.assertNotIn(forbidden, prompt_ahe_3)

        prompt_lin_3 = capture_actor_prompt(g_three, "林栖")
        self.assertIn("三丈", prompt_lin_3)
        self.assertNotIn("车马可并排通行", prompt_lin_3)

        # Verify 听闻 -> 相信 transitions without mutating objective world width!
        g_three.generate_volume_outline("v1", roles_three)
        g_three.begin_volume("v1")
        from multimind.production.ledger import build_entries
        api3 = UnifiedWorldInterface(kb_three, branch=kb_three.MAIN, litmind=None)
        client3 = QwenProductionClient(roles_three)

        # Chapter 1: 听闻三丈 -> adds hearsay memory, stance remains 十二丈!
        draft1 = "阿禾在廊下听村正说起西谷如今只宽三丈。"
        roles_three.binder_claims_override = [
            {
                "subject": "west",
                "key": "width",
                "value": "三丈",
                "kind": "component",
                "quote": draft1,
                "memory_observer": "阿禾",
                "memory_mode": "听闻",
                "memory_speaker": "村正",
                "epistemic": "fact",
                "reader": False,
                "audience": [],
                "materiality": "major",
            }
        ]
        ctx1 = compile_writer_context(api3.snapshot(chapter=0), chapter=1, task="绑定")
        prop1 = client3.bind(draft1, ctx1, ())
        entries1 = build_entries(book=kb_three.book, chapter=1, draft=draft1, claims=prop1.claims, story_base=kb_three.story_head())
        g_three.record_chapter(1, draft=draft1, entries=entries1, compression={"events": ["阿禾听闻谷宽三丈"]})
        view_ch1 = kb_three.view(chapter=1, story=9999, role="actor", actor="阿禾")
        self.assertEqual(view_ch1.memories[-1].mode, "听闻")
        self.assertEqual(view_ch1.memories[-1].speaker, "村正")
        self.assertEqual(view_ch1.stance("west", "width").value, "十二丈")
        self.assertIsNone(view_ch1.value("west", "width"))

        # Chapter 2: 采信（相信）三丈 -> changes stance to 三丈, objective world value remains 三丈!
        draft2 = "阿禾核对崩石界桩后终于相信西谷只宽三丈。"
        roles_three.binder_claims_override = [
            {
                "subject": "west",
                "key": "width",
                "value": "三丈",
                "kind": "component",
                "quote": draft2,
                "memory_observer": "阿禾",
                "memory_mode": "相信",
                "epistemic": "fact",
                "reader": False,
                "audience": [],
                "materiality": "major",
            }
        ]
        ctx2 = compile_writer_context(api3.snapshot(chapter=1), chapter=2, task="绑定")
        prop2 = client3.bind(draft2, ctx2, ())
        entries2 = build_entries(book=kb_three.book, chapter=2, draft=draft2, claims=prop2.claims, story_base=kb_three.story_head())
        g_three.record_chapter(2, draft=draft2, entries=entries2, compression={"events": ["阿禾采信谷宽三丈"]})
        view_ch2 = kb_three.view(chapter=2, story=9999, role="actor", actor="阿禾")
        self.assertEqual(view_ch2.stance("west", "width").value, "三丈")
        self.assertEqual(kb_three.view(chapter=2, story=9999, role="world").value("west", "width"), "三丈")

    # ------------------------------------------------------------------
    # C1: Real expand_volume 8-chapter (6+2) + non-adventure 7-chapter (6+1)
    # ------------------------------------------------------------------
    def test_C1_real_segmented_expander_variable_lengths_and_non_adventure_genre(self):
        # Part 1: 8-chapter volume -> 6+2 segments, per-chapter Muse, authorized Actor views
        proj8 = _make_original_project(self.tmp_path / "vol8")
        g8 = GenesisV4(proj8)
        g8.create_brief(**_spring_brief())
        roles8 = SyntheticV4Roles(volume_end_chapter=8)
        run8 = g8.continue_genesis(g8.start_genesis(seed="八章分批测试")["id"], roles8)
        g8.adopt_opening(g8.compile_opening(run8["id"], roles8)["id"])

        roles8.calls.clear()
        seg_events = []
        vol8 = g8.generate_volume_outline("v1", roles8, notify=lambda **kw: seg_events.append(kw))
        self.assertEqual(len(vol8.chapters), 8)
        self.assertEqual([c.outline_id for c in vol8.chapters], [f"v1.ch.{i:03d}" for i in range(1, 9)])

        seg_ranges = sorted({(e["segment_start"], e["segment_end"]) for e in seg_events if "segment_start" in e})
        self.assertEqual(seg_ranges, [(1, 6), (7, 8)])
        outline_muse_calls = [c for c in roles8.calls if c["role"] == "muse"]
        outline_actor_calls = [c for c in roles8.calls if c["role"] == "actor"]
        self.assertEqual(len(outline_muse_calls), 8)
        self.assertGreaterEqual(len(outline_actor_calls), 4)
        # Verify 阿禾's outline actor call did NOT leak hidden objective valley width "三丈"!
        ahe_outline_prompts = [c["prompt"] for c in outline_actor_calls if '"actor_id":"阿禾"' in c["prompt"]]
        self.assertTrue(ahe_outline_prompts)
        for p_txt in ahe_outline_prompts:
            self.assertNotIn("三丈", p_txt)

        g8.begin_volume("v1")
        slice1 = g8.narrative_slice(1)
        self.assertEqual(slice1["chapter_target"]["number"], 1)
        # 4-chapter preview window = current chapter_target (1) + 3 preview chapters (2, 3, 4)!
        self.assertEqual([x["number"] for x in slice1["outline_preview"]], [2, 3, 4])

        # Part 2: Non-adventure genre (urban theatre troupe rehearsal roster) with 7-chapter volume (6+1)!
        troupe_proj = _make_original_project(self.tmp_path / "theatre", name="夜戏排演录")
        gt = GenesisV4(troupe_proj)
        gt.create_brief(
            title="夜戏排演录",
            tags=[
                NarrativeTag("workplace", "剧团职场", "台前排演名次与幕后出资契约博弈", "core"),
                NarrativeTag("ensemble", "群像成长", "青年编剧与首席青衣在排演危机中磨合", "goal"),
                NarrativeTag("modern", "近代都市", "戏院票房账房与报馆风评联动", "setting"),
            ],
            narrative_focus="围绕何时公开新戏排演名单及AB角替补规则展开剧团博弈",
            protagonists=("沈知微", "顾青衣"),
            secondary_structure="双视角剧团日常与公演倒计时",
            target_reader="喜欢行业细节与人物心理博弈的读者",
            emotional_tone="排练场烟火气与上台前的紧绷抉择",
            ending_tendency="守住新戏完整剧本并确立公开透明的排演章程",
            length_policy="首卷七章完成首演定角",
            core_question="在票房压力下何时公开排演名单才不辜负戏与人？",
            locked_fields=("protagonists", "tags"),
            protagonist_seeds={
                "沈知微": {"skill": "改本救场", "want": "保住新戏尾场原词", "keep": "初稿手札"},
                "顾青衣": {"skill": "压台唱功", "want": "替年轻副角争取公开试戏", "keep": "师门戏牌"},
            },
        )
        # Adapt synthetic router names dynamically for the theatre troupe project.
        troupe_roles = SyntheticV4Roles(volume_end_chapter=7, include_uncompiled_method=False)
        orig_build = troupe_roles._build_author_decision

        def troupe_author(iid, phase, pkt):
            res = orig_build(iid, phase, pkt)
            if phase == "characters_direction":
                for ch in res["changes"]:
                    if ch["target_key"] == "林栖":
                        ch["target_key"] = "沈知微"
                        ch["details"] = [{"k": d["k"], "v": "沈知微" if d["v"] == "林栖" else d["v"]} for d in ch["details"]]
                    elif ch["target_key"] == "阿禾":
                        ch["target_key"] = "顾青衣"
                        ch["details"] = [{"k": d["k"], "v": "顾青衣" if d["v"] == "阿禾" else d["v"]} for d in ch["details"]]
            return res

        troupe_roles._build_author_decision = troupe_author
        orig_ask = troupe_roles.ask

        def troupe_ask(role, rid, prompt, schema, limit):
            out = orig_ask(role, rid, prompt, schema, limit)
            s = json.dumps(out, ensure_ascii=False).replace("林栖", "沈知微").replace("阿禾", "顾青衣")
            return json.loads(s)

        troupe_roles.ask = troupe_ask

        t_run = gt.continue_genesis(gt.start_genesis(seed="何时公开剧团排演名单", extra_budget=1)["id"], troupe_roles)
        t_draft = gt.compile_opening(t_run["id"], troupe_roles)
        gt.adopt_opening(t_draft["id"])

        t_segs = []
        t_vol = gt.generate_volume_outline("v1", troupe_roles, notify=lambda **kw: t_segs.append(kw))
        self.assertEqual(len(t_vol.chapters), 7)
        t_ranges = sorted({(e["segment_start"], e["segment_end"]) for e in t_segs if "segment_start" in e})
        self.assertEqual(t_ranges, [(1, 6), (7, 7)])

        gt.begin_volume("v1")
        t_kb = gt.knowledge_base()
        t_client = QwenProductionClient(troupe_roles, advisory_only=True)
        from test_production_architecture import _FakeLitMind
        t_co = ProductionCoordinator(
            t_kb,
            branch=t_kb.MAIN,
            litmind=LitMindService(_FakeLitMind()),
            planner=t_client.plan,
            writer=t_client.write,
            binder=t_client.bind,
            compressor=t_client.compress_chapter,
            muse=t_client.muse,
            actor=t_client.actor,
            narrative_slice_provider=gt.narrative_slice,
            advisory_only=True,
        )
        troupe_roles.calls.clear()
        t_res = gt.run_original_chapter(t_co, troupe_roles)
        self.assertEqual(t_res.committed_version, 1, t_res.error)
        # Single whole-chapter writer call!
        self.assertEqual(sum(1 for c in troupe_roles.calls if c["role"] == "writer"), 1)

    # ------------------------------------------------------------------
    # C2: Real QwenProductionClient.plan requests, failed chapter non-enqueue,
    #     ordinary prop filtering, and clean Writer/Actor/Compressor/Binder prompts
    # ------------------------------------------------------------------
    def test_C2_author_world_requests_via_real_qwen_plan_and_coordinator(self):
        schema_snapshot_before = deepcopy(DYNAMIC_CHAPTER_SCHEMA)
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())
        roles = SyntheticV4Roles()
        run = g.continue_genesis(g.start_genesis(seed="作者主动提会验证")["id"], roles)
        g.adopt_opening(g.compile_opening(run["id"], roles)["id"])
        g.generate_volume_outline("v1", roles)
        g.begin_volume("v1")

        from test_production_architecture import _FakeLitMind
        kb = g.knowledge_base()
        client = QwenProductionClient(roles, advisory_only=True)
        co = ProductionCoordinator(
            kb,
            branch=kb.MAIN,
            litmind=LitMindService(_FakeLitMind()),
            planner=client.plan,
            writer=client.write,
            binder=client.bind,
            compressor=client.compress_chapter,
            muse=client.muse,
            actor=client.actor,
            narrative_slice_provider=g.narrative_slice,
            advisory_only=True,
        )

        # 1. Empty world_requests -> 0 meetings, 0 requests queued!
        roles.calls.clear()
        roles.plan_world_requests = []
        r1 = g.run_original_chapter(co, roles)
        self.assertEqual(r1.committed_version, 1, r1.error)
        self.assertEqual(g.v4_world_requests(), [])
        self.assertEqual(DYNAMIC_CHAPTER_SCHEMA, schema_snapshot_before)

        # 2. Failed chapter emitting a flower-market request -> MUST NOT enter request queue!
        roles.plan_world_requests = [
            {
                "trigger_id": "trig_flower_market",
                "target_chapter": 3,
                "target_outline_id": "v1.ch.003",
                "question": "花市外围路引验印规则如何运作？",
                "required_for": "第3章查验花市路引",
                "references": ["trig_flower_market"],
                "fallback": "暂不进市",
            }
        ]
        roles.fail_writer = True
        r2_fail = g.run_original_chapter(co, roles)
        self.assertIsNone(r2_fail.committed_version)
        self.assertEqual(g.v4_world_requests(), [])
        self.assertEqual(g.world_deepening_requests(), [])

        # 3. Committed chapter emitting BOTH an ordinary teacup prop AND the real flower-market request!
        roles.fail_writer = False
        roles.plan_world_requests = [
            {
                "trigger_id": "ordinary_teacup_prop",
                "target_chapter": 3,
                "target_outline_id": "v1.ch.003",
                "question": "驿廊茶摊上的粗瓷茶碗是什么普通物件花纹？",
                "required_for": "单场喝茶细节",
                "references": [],
                "fallback": "普通粗瓷碗",
            },
            {
                "trigger_id": "trig_flower_market",
                "target_chapter": 3,
                "target_outline_id": "v1.ch.003",
                "question": "花市外围路引验印与牙人交割规则如何运作？",
                "required_for": "第3章查验花市路引",
                "references": ["trig_flower_market", "山驿公房"],
                "fallback": "暂按普通集市验契处理",
            },
        ]
        roles.calls.clear()
        r2_ok = g.run_original_chapter(co, roles)
        self.assertEqual(r2_ok.committed_version, 2, r2_ok.error)

        queued = g.v4_world_requests()
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["trigger_id"], "trig_flower_market")
        self.assertEqual(queued[0]["requester"], "author")
        self.assertEqual(queued[0]["source_chapter"], 2)
        self.assertEqual(queued[0]["target_outline_id"], "v1.ch.003")

        # Verify Author plan prompt had relevant_triggers & next_three_outlines,
        # while Writer, Actor, Compressor and Binder final prompt strings had ZERO meeting fields or hidden width!
        author_plan_prompt = next(c["prompt"] for c in roles.calls if c["role"] == "author")
        self.assertIn("relevant_triggers", author_plan_prompt)
        self.assertIn("next_three_outlines", author_plan_prompt)

        for non_author_role in ("writer", "actor", "reader", "binder"):
            role_prompts = [c["prompt"] for c in roles.calls if c["role"] == non_author_role]
            self.assertTrue(role_prompts, f"expected call for {non_author_role}")
            for p_str in role_prompts:
                for forbidden_meeting_key in (
                    "world_requests",
                    "relevant_triggers",
                    "allow_world_requests",
                    "next_three_outlines",
                    "ordinary_teacup_prop",
                ):
                    self.assertNotIn(forbidden_meeting_key, p_str)

    # ------------------------------------------------------------------
    # C3: WorldDelta adoption, quarantine of smuggled resets, and staged
    #     distant character debut binding to the exact pre-registered ID
    # ------------------------------------------------------------------
    def test_C3_world_delta_adoption_quarantine_and_staged_character_debut(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())
        roles = SyntheticV4Roles()
        run = g.continue_genesis(g.start_genesis(seed="增量补丁与新人物绑定")["id"], roles)
        g.adopt_opening(g.compile_opening(run["id"], roles)["id"])
        g.generate_volume_outline("v1", roles)
        g.begin_volume("v1")

        from test_production_architecture import _FakeLitMind
        kb = g.knowledge_base()
        client = QwenProductionClient(roles, advisory_only=True)
        co = ProductionCoordinator(
            kb,
            branch=kb.MAIN,
            litmind=LitMindService(_FakeLitMind()),
            planner=client.plan,
            writer=client.write,
            binder=client.bind,
            compressor=client.compress_chapter,
            muse=client.muse,
            actor=client.actor,
            narrative_slice_provider=g.narrative_slice,
            advisory_only=True,
        )

        # Chapter 1 emits a WorldRequest targeting Chapter 2 (v1.ch.002).
        roles.plan_world_requests = [
            {
                "trigger_id": "trig_flower_market",
                "target_chapter": 2,
                "target_outline_id": "v1.ch.002",
                "question": "花市路引验印子规则与远方牙人设定是什么？",
                "required_for": "第2章铺垫花市路引",
                "references": ["trig_flower_market"],
                "fallback": "保守核牌",
            }
        ]
        ch1 = g.run_original_chapter(co, roles)
        self.assertEqual(ch1.committed_version, 1)
        triple_before = g.version_triple()
        orig_ending = g.foundation()["final_goal"]
        orig_ch1_outline = g.rolling().volume_target["chapters"][0]["objective"]

        # Turn on malicious_delta: smuggles initial_volumes, final_goal/ending reset, AND past Ch 1 overwrite,
        # alongside valid local rule, hidden author_only rule, and distant character card broker_qin ("秦掌柜")!
        roles.malicious_delta = True
        patches = g.process_world_requests(roles)
        self.assertEqual(len(patches), 1)
        patch_info = patches[0]

        # Repeated call does NOT re-open meeting!
        roles.calls.clear()
        self.assertEqual(g.process_world_requests(roles), [])
        self.assertEqual(roles.calls, [])

        # Verify version triple separation: definition_version incremented, committed_chapter & story_clock unchanged!
        triple_after = g.version_triple()
        self.assertEqual(triple_after["definition_version"], triple_before["definition_version"] + 1)
        self.assertEqual(triple_after["committed_chapter"], triple_before["committed_chapter"])
        self.assertEqual(triple_after["story_clock"], triple_before["story_clock"])

        # Verify illegal smuggled fields were quarantined with logged reasons, leaving active volume & ending intact!
        quar_reasons = [q["reason"] for q in patch_info["quarantined"]]
        self.assertTrue(any("initial_volumes" in r for r in quar_reasons))
        self.assertTrue(any("final_goal" in r for r in quar_reasons))
        self.assertTrue(any("immutable_consumed_or_written_outline:v1.ch.001" in r for r in quar_reasons))
        self.assertEqual(g.foundation()["final_goal"], orig_ending)
        self.assertEqual(g.rolling().volume_target["chapters"][0]["objective"], orig_ch1_outline)
        # Future unconsumed chapter 3 outline WAS legally updated!
        self.assertIn("花市路引新规", g.rolling().volume_target["chapters"][2]["objective"])

        # Before 秦掌柜 debuts in prose: KB has NO broker_qin!
        self.assertNotIn("broker_qin", kb.view(chapter=1, story=99999, role="world").packet()["entities"])
        self.assertIn("broker_qin", g.active_definition().staged_entities)

        # Run Chapter 2 (no contact with 秦掌柜 yet):
        # Author sees BOTH public & author_only rules + broker_qin; Actor & Writer NEVER see SECRET_RULE or 秦掌柜!
        roles.plan_world_requests = []
        roles.calls.clear()
        ch2 = g.run_original_chapter(co, roles)
        self.assertEqual(ch2.committed_version, 2, ch2.error)

        ch2_author_prompt = next(c["prompt"] for c in roles.calls if c["role"] == "author")
        ch2_writer_prompt = next(c["prompt"] for c in roles.calls if c["role"] == "writer")
        ch2_actor_prompts = [c["prompt"] for c in roles.calls if c["role"] == "actor"]

        self.assertIn("花市外围验路引须先核对山驿木牌次序", ch2_author_prompt)
        self.assertIn("SECRET_RULE", ch2_author_prompt)
        self.assertIn("秦掌柜", ch2_author_prompt)

        self.assertIn("花市外围验路引须先核对山驿木牌次序", ch2_writer_prompt)
        self.assertNotIn("SECRET_RULE", ch2_writer_prompt)
        self.assertNotIn("秦掌柜", ch2_writer_prompt)
        for ap in ch2_actor_prompts:
            self.assertNotIn("SECRET_RULE", ap)
            self.assertNotIn("秦掌柜", ap)

        # Chapter 3: 秦掌柜 debuts in actual prose -> Binder binds to pre-registered ID "broker_qin"!
        debut_line = "秦掌柜终于现身山驿廊下，亮出花市牙行木牌核验了路引。"
        roles.writer_draft_override = _long_prose(3, debut_line)
        roles.binder_claims_override = [
            {
                "subject": "秦掌柜",
                "kind": "component",
                "key": "status",
                "value": "现身山驿核验路引",
                "quote": debut_line,
                "audience": ["林栖", "阿禾"],
                "reader": True,
                "materiality": "major",
                "epistemic": "fact",
            }
        ]
        ch3 = g.run_original_chapter(co, roles)
        self.assertEqual(ch3.committed_version, 3, ch3.error)

        world_ch3 = kb.view(chapter=3, story=99999, role="world").packet()["entities"]
        self.assertIn("broker_qin", world_ch3)
        self.assertEqual(world_ch3["broker_qin"]["label"], "秦掌柜")
        self.assertEqual(world_ch3["broker_qin"]["components"]["status"]["value"], "现身山驿核验路引")
        # Confirm no duplicate person_... card was created for 秦掌柜!
        qin_ids = [eid for eid, ent in world_ch3.items() if ent.get("label") == "秦掌柜"]
        self.assertEqual(qin_ids, ["broker_qin"])
        self.assertNotIn("broker_qin", g.active_definition().staged_entities)

        # Replaying old Chapters 1 & 2 has ZERO trace of future debut character broker_qin!
        self.assertNotIn("broker_qin", kb.view(chapter=1, story=99999, role="world").packet()["entities"])
        self.assertNotIn("broker_qin", kb.view(chapter=2, story=99999, role="world").packet()["entities"])

    # ------------------------------------------------------------------
    # C4: Immediate pre-writer deepening, cursor recalculation across
    #     insert/merge/skip, and zero useless meetings on volume switch
    # ------------------------------------------------------------------
    def test_C4_immediate_pre_writer_deepening_volume_switch_and_cursor_recalculation(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())
        roles = SyntheticV4Roles(volume_end_chapter=6)
        run = g.continue_genesis(g.start_genesis(seed="当章急需与动态游标")["id"], roles)
        g.adopt_opening(g.compile_opening(run["id"], roles)["id"])
        g.generate_volume_outline("v1", roles)
        g.begin_volume("v1")

        from test_production_architecture import _FakeLitMind
        kb = g.knowledge_base()
        client = QwenProductionClient(roles, advisory_only=True)
        co = ProductionCoordinator(
            kb,
            branch=kb.MAIN,
            litmind=LitMindService(_FakeLitMind()),
            planner=client.plan,
            writer=client.write,
            binder=client.bind,
            compressor=client.compress_chapter,
            muse=client.muse,
            actor=client.actor,
            narrative_slice_provider=g.narrative_slice,
            advisory_only=True,
        )

        # 1. Immediate current-chapter request (target_chapter=1, target_outline_id="v1.ch.001")
        # plus two future requests targeting v1.ch.004 and v1.ch.005!
        roles.plan_world_requests = [
            {
                "trigger_id": "trig_urgent_ferry",
                "target_chapter": 1,
                "target_outline_id": "v1.ch.001",
                "question": "急流渡口夜间放船需要什么联保凭据规则？",
                "required_for": "本章渡口交涉",
                "references": ["station"],
                "fallback": "白日再渡",
            },
            {
                "trigger_id": "trig_ch4_rule",
                "target_chapter": 4,
                "target_outline_id": "v1.ch.004",
                "question": "西谷中段避风棚的使用章程是什么？",
                "required_for": "第4纲目宿营",
                "references": ["west"],
                "fallback": "露宿",
            },
            {
                "trigger_id": "trig_ch5_rule",
                "target_chapter": 5,
                "target_outline_id": "v1.ch.005",
                "question": "谷底分水闸的开启权限归谁？",
                "required_for": "第5纲目引水",
                "references": ["west"],
                "fallback": "绕行",
            },
        ]
        roles.calls.clear()
        ch1 = g.run_original_chapter(co, roles)
        self.assertEqual(ch1.committed_version, 1, ch1.error)

        # Verify: immediate meeting ran ONCE before Writer, no second standalone plan() call, and Writer ran ONCE!
        call_roles = [c["role"] for c in roles.calls]
        writer_idx = call_roles.index("writer")
        self.assertEqual(call_roles.count("writer"), 1)
        # Immediate meeting author call ("world_delta" in schema) happened BEFORE writer_idx!
        imm_author_indices = [
            idx for idx, c in enumerate(roles.calls)
            if c["role"] == "author" and "world_delta" in c["schema"].get("properties", {})
        ]
        self.assertEqual(len(imm_author_indices), 1)
        self.assertLess(imm_author_indices[0], writer_idx)
        # Standalone chapter plan author call ("beats" in schema) also ran only ONCE!
        plan_author_indices = [
            idx for idx, c in enumerate(roles.calls)
            if c["role"] == "author" and "beats" in c["schema"].get("properties", {})
        ]
        self.assertEqual(len(plan_author_indices), 1)
        self.assertIn("急流渡口凭双人联保木签方可夜间放船", g.foundation()["world_rules"])

        # 2. Verify dynamic due-point recalculation across insert, merge, and skip!
        # Currently: next_chapter=2, outline_cursor=2. v1.ch.004 is due at prose chapter 4.
        reqs_after_1 = {r["target_outline_id"]: r for r in g.v4_world_requests(status="open")}
        self.assertEqual(reqs_after_1["v1.ch.004"]["schedule"]["effective_due_chapter"], 4)
        self.assertFalse(reqs_after_1["v1.ch.004"]["schedule"]["is_due"])

        # Commit prose Ch 2 with action="insert" (cursor stays 2, next_chapter becomes 3) -> due shifts 4 -> 5!
        g.record_chapter(
            2,
            draft="第2章插入过渡铺垫。",
            compression={"events": ["过渡准备"]},
            plan_metadata={"outline_decision": {"action": "insert", "cursor": 2, "advance": 0, "next_cursor": 2, "volume_start": 1}},
        )
        reqs_after_insert = {r["target_outline_id"]: r for r in g.v4_world_requests(status="open")}
        self.assertEqual(reqs_after_insert["v1.ch.004"]["schedule"]["effective_due_chapter"], 5)
        self.assertFalse(reqs_after_insert["v1.ch.004"]["schedule"]["is_due"])

        # Commit prose Ch 3 with action="merge" (cursor 2 -> 4, next_chapter becomes 4) -> v1.ch.004 is NOW DUE!
        g.record_chapter(
            3,
            draft="第3章合并推进两条纲目。",
            compression={"events": ["合并推进"]},
            plan_metadata={"outline_decision": {"action": "merge", "cursor": 2, "advance": 2, "next_cursor": 4, "volume_start": 1}},
        )
        reqs_after_merge = {r["target_outline_id"]: r for r in g.v4_world_requests(status="open")}
        self.assertTrue(reqs_after_merge["v1.ch.004"]["schedule"]["is_due"])
        self.assertEqual(reqs_after_merge["v1.ch.004"]["schedule"]["effective_due_chapter"], 4)

        # Resolve v1.ch.004 meeting now.
        resolved_ch4 = g.process_world_requests(roles)
        self.assertEqual(len(resolved_ch4), 1)

        # Commit prose Ch 4 at cursor=4 with action="skip" -> cursor jumps 4 -> 6, skipping past v1.ch.005!
        g.record_chapter(
            4,
            draft="第4章跳过第4条直接完成第5条。",
            compression={"events": ["跳过完成"]},
            plan_metadata={"outline_decision": {"action": "skip", "cursor": 4, "advance": 2, "next_cursor": 6, "volume_start": 1}},
        )
        roles.calls.clear()
        # Processing requests now cancels v1.ch.005 without running ANY model calls!
        self.assertEqual(g.process_world_requests(roles), [])
        self.assertEqual(roles.calls, [])
        ch5_req = next(r for r in g.v4_world_requests() if r["target_outline_id"] == "v1.ch.005")
        self.assertEqual(ch5_req["status"], "deferred")
        self.assertIn("outline_passed_or_skipped", ch5_req["cancel_reason"])

        # Finish remaining outline 6 of v1, then switch to v2 with NO matching triggers -> 0 meetings!
        g.record_chapter(
            5,
            draft="第5章收束第一卷末条纲目。",
            compression={"events": ["第一卷收束"]},
            plan_metadata={"outline_decision": {"action": "follow", "cursor": 6, "advance": 1, "next_cursor": 7, "volume_start": 1}},
        )
        self.assertTrue(g.rolling().outline_exhausted())
        g.set_volume_target(
            volume_id="v2",
            title="第二卷北岭",
            purpose="追查北岭水源",
            start_chapter=7,
            end_chapter=12,
            conflict="北岭封山",
        )
        g.save_volume_outline(
            "v2",
            [{"number": i, "objective": f"第二卷推进{i}", "required_events": [f"北岭事件{i}"]} for i in range(7, 13)],
        )
        roles.calls.clear()
        v2_state = g.begin_volume("v2", roles=roles)
        self.assertEqual(roles.calls, [])
        self.assertEqual(v2_state.volume_target["volume_id"], "v2")

    # ------------------------------------------------------------------
    # D1: Crash after SQLite stage before JSON export finishes, idempotent
    #     re-apply, volume carryover, and V3 pending_commit compatibility
    # ------------------------------------------------------------------
    def test_D1_crash_recovery_mid_release_idempotency_and_v3_pending_commit(self):
        proj = _make_original_project(self.tmp_path)
        g = GenesisV4(proj)
        g.create_brief(**_spring_brief())
        roles = SyntheticV4Roles(volume_end_chapter=6)
        run = g.continue_genesis(g.start_genesis(seed="崩溃恢复测试")["id"], roles)
        g.adopt_opening(g.compile_opening(run["id"], roles)["id"])
        g.generate_volume_outline("v1", roles)
        g.begin_volume("v1")

        # Commit Chapters 1 & 2 first.
        g.record_chapter(
            1,
            draft="第一章正式记录。",
            compression={"events": ["第一章完成"], "ending_state": "山驿夜宿"},
            plan_metadata={"outline_decision": {"action": "follow", "cursor": 1, "advance": 1, "next_cursor": 2, "volume_start": 1}},
        )
        g.record_chapter(
            2,
            draft="第二章正式记录。",
            compression={"events": ["第二章完成"], "ending_state": "草场验槽"},
            plan_metadata={"outline_decision": {"action": "follow", "cursor": 2, "advance": 1, "next_cursor": 3, "volume_start": 1}},
        )

        # Register an open request due at cursor=3 (v1.ch.003).
        v3_req = g.request_world_deepening(
            chapter=2,
            requester="author",
            topic="花市路引补丁",
            reason="target=v1.ch.003",
            required_for="第3章",
        )
        delta_payload = {
            "resolved_trigger_id": "trig_flower_market",
            "rationale": "崩溃恢复幂等验证补丁",
            "added_sub_rules": [
                {
                    "rule_id": "r_crash_safe_rule",
                    "content": "跨驿春券须盖山驿骑缝木印方为有效",
                    "disclosure": "public",
                }
            ],
            "new_classes": [],
            "new_cards": [],
            "new_relations": [],
            "new_methods": [],
            "needs": [],
            "visibility": [],
            "future_outline_patches": [
                {
                    "target_outline_id": "v1.ch.004",
                    "number": 4,
                    "objective": "按骑缝木印新规核验跨驿春券",
                    "required_events": ["核验骑缝木印"],
                    "route_constraints": [],
                    "requires_fact": "无",
                    "fallback_objective": "无",
                }
            ],
        }

        orig_ending = g.foundation()["final_goal"]
        orig_ch1_outline = g.rolling().volume_target["chapters"][0]["objective"]
        real_write = g._write
        write_counter = {"n": 0}

        def crash_after_first_json(path, data):
            write_counter["n"] += 1
            real_write(path, data)
            if write_counter["n"] == 1:
                # Crash right after foundation.json wrote, BEFORE volume_targets.json / rolling_state.json / world.json!
                raise OSError("simulated_crash_mid_json_export")

        with patch.object(g, "_write", side_effect=crash_after_first_json):
            with self.assertRaisesRegex(OSError, "simulated_crash_mid_json_export"):
                g.apply_world_delta(v3_req.request_id, delta_payload)

        # Verify SQLite recorded 'staged' while volume_targets.json on disk still lacks the new Ch 4 objective!
        raw_vols_on_disk = json.loads(g.volumes_path.read_text(encoding="utf-8"))
        self.assertNotIn("骑缝木印", raw_vols_on_disk[0]["chapters"][3]["objective"])

        # Reopen GenesisV4 -> _reconcile_releases() must self-heal all JSON files before any read!
        g_recovered = GenesisV4(proj)
        self.assertEqual(g_recovered.patches()[-1]["commit_state"], "published")
        self.assertEqual(g_recovered.current()[0], 2)
        self.assertEqual(g_recovered.active_definition().definition_version, 2)
        self.assertIn("跨驿春券须盖山驿骑缝木印方为有效", g_recovered.foundation()["world_rules"])
        self.assertIn("骑缝木印", g_recovered.rolling().volume_target["chapters"][3]["objective"])
        self.assertIn("跨驿春券须盖山驿骑缝木印方为有效", g_recovered.narrative_slice(3)["book_foundation"]["world_rules"])

        # Re-applying the exact same patch is strictly idempotent (takes effect ONCE)!
        reapplied = g_recovered.apply_world_delta(v3_req.request_id, delta_payload)
        self.assertTrue(reapplied["already_applied"])
        self.assertEqual(g_recovered.current()[0], 2)
        self.assertEqual(g_recovered.active_definition().definition_version, 2)
        self.assertEqual(
            g_recovered.foundation()["world_rules"].count("跨驿春券须盖山驿骑缝木印方为有效"),
            1,
        )

        # Verify old commits, written outlines, ending and active cursor remained 100% intact!
        state_rec = g_recovered.rolling()
        self.assertEqual(state_rec.next_chapter, 3)
        self.assertEqual(state_rec.outline_cursor, 3)
        self.assertEqual(len(state_rec.completed_chapters), 2)
        self.assertEqual(g_recovered.foundation()["final_goal"], orig_ending)
        self.assertEqual(state_rec.volume_target["chapters"][0]["objective"], orig_ch1_outline)

        # Also verify V3 pending_commit.json recovery still works on GenesisV4 reopen!
        with patch.object(RollingNarrativeStore, "save", side_effect=OSError("simulated_rolling_save_crash")):
            with self.assertRaisesRegex(OSError, "simulated_rolling_save_crash"):
                g_recovered.record_chapter(
                    3,
                    draft="第三章待恢复正文。",
                    compression={"events": ["第三章事件"]},
                    plan_metadata={"outline_decision": {"action": "follow", "cursor": 3, "advance": 1, "next_cursor": 4, "volume_start": 1}},
                )
        self.assertTrue((g_recovered.root / "pending_commit.json").exists())
        g_after_pending = GenesisV4(proj)
        self.assertFalse((g_after_pending.root / "pending_commit.json").exists())
        self.assertEqual(g_after_pending.rolling().next_chapter, 4)

        # Finish v1 and confirm v2 inherits the deepened foundation and rules!
        for ch_n in (4, 5, 6):
            g_after_pending.record_chapter(
                ch_n,
                draft=f"第{ch_n}章正文推进。",
                compression={"events": [f"第{ch_n}章完成"]},
                plan_metadata={"outline_decision": {"action": "follow", "cursor": ch_n, "advance": 1, "next_cursor": ch_n + 1, "volume_start": 1}},
            )
        g_after_pending.set_volume_target(
            volume_id="v2",
            title="第二卷州城",
            purpose="进入州城核查总账",
            start_chapter=7,
            end_chapter=12,
            conflict="州城牙行阻挠",
        )
        g_after_pending.save_volume_outline(
            "v2",
            [{"number": i, "objective": f"州城推进{i}", "required_events": [f"州城事件{i}"]} for i in range(7, 13)],
        )
        v2_rolling = g_after_pending.begin_volume("v2")
        self.assertIn("跨驿春券须盖山驿骑缝木印方为有效", v2_rolling.book_foundation["world_rules"])
        self.assertEqual(v2_rolling.book_foundation["final_goal"], orig_ending)

    # ------------------------------------------------------------------
    # D2: End-to-end offline synthetic demo verification
    # ------------------------------------------------------------------
    def test_D2_offline_demo_end_to_end_verification(self):
        import demo_genesis_v4
        info = demo_genesis_v4.run_demo()
        self.assertEqual(info["t0_head"], 0)
        self.assertEqual(len(info["t0_observers"]), 3)
        self.assertEqual(info["commits"], [1, 2, 3])
        self.assertEqual(info["version_triple"]["definition_version"], 2)
        self.assertEqual(info["version_triple"]["committed_chapter"], 3)
        self.assertIn("batches=[(1, 6), (7, 8)]", info["volume_outline"])
        self.assertIn("repeat_meetings=0", info["patch"])
        self.assertIn("ch1_replay_has_broker_qin=False", info["view_diff"])
        self.assertIn("ch3_debut_has_broker_qin=True", info["view_diff"])


if __name__ == "__main__":
    unittest.main()
