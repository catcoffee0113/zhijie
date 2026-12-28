"""M2/M3: Versioned object definitions, dual T0/sandbox projections and live-KB trials.

Maintains a single factual source of truth in ``KnowledgeBase`` while persisting
derived class hierarchies, declarative methods, supply-delay graphs (``needs``),
and visibility rules across editions. Dynamic ``ObjectWorld`` trials overlay the
latest committed ``KnowledgeBase`` state onto the active class/method definitions
without ever reverting to T0 or mutating canonical history.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..world196 import BASE_CLASSES
from .bridge import person_id
from .objects import OPS, ObjectWorld, attributes, resolve_types, scalar
from .world import shortage


REASON_EXPLANATIONS = {
    "different_location": "行动者与目标不在同一已知地点，无法执行 local 作用域方法",
    "below_threshold": "目标当前属性值未达到方法要求的最低阈值 (at_least)",
    "insufficient": "消耗量超过当前可用储量，状态不能扣减为负数 (consume)",
    "precondition": "当前状态值与方法要求的前置状态不匹配 (require)",
    "method_not_allowed": "该类型实例未获准对目标类型执行此方法",
    "unknown_quantity": "目标属性当前为未知值而非确定整数，无法执行数值增减",
    "wrong_origin": "移动起点与当前实际所在位置不符",
}


def explain_trial_error(reason: str) -> str:
    code = str(reason or "").split(":", 1)[0].strip()
    detail = REASON_EXPLANATIONS.get(code, "不满足对象方法或引擎图约束")
    return f"{detail} ({reason})"


@dataclass(frozen=True)
class WorldDefinition:
    """Versioned schema of classes, methods, supply needs and visibility policies."""

    definition_version: int
    effective_from_chapter: int
    types: Mapping[str, Mapping[str, Any]]
    methods: tuple[Mapping[str, Any], ...]
    uncompiled_methods: tuple[Mapping[str, Any], ...]
    entities: Mapping[str, Mapping[str, Any]]
    relations: tuple[Mapping[str, Any], ...]
    needs: tuple[Mapping[str, Any], ...]
    entity_visibility: Mapping[str, tuple[str, ...]]
    component_audience: Mapping[str, Mapping[str, tuple[str, ...]]]
    relation_visibility: tuple[Mapping[str, Any], ...]
    initial_memories: tuple[Mapping[str, Any], ...]
    text_rules: tuple[Mapping[str, Any], ...]
    rule_disclosure: Mapping[str, str] = field(default_factory=dict)
    staged_entities: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "definition_version": self.definition_version,
            "effective_from_chapter": self.effective_from_chapter,
            "types": deepcopy(dict(self.types)),
            "methods": [deepcopy(dict(m)) for m in self.methods],
            "uncompiled_methods": [deepcopy(dict(m)) for m in self.uncompiled_methods],
            "entities": deepcopy(dict(self.entities)),
            "relations": [deepcopy(dict(r)) for r in self.relations],
            "needs": [deepcopy(dict(n)) for n in self.needs],
            "entity_visibility": {k: list(v) for k, v in self.entity_visibility.items()},
            "component_audience": {
                eid: {fk: list(fv) for fk, fv in fmap.items()}
                for eid, fmap in self.component_audience.items()
            },
            "relation_visibility": [deepcopy(dict(r)) for r in self.relation_visibility],
            "initial_memories": [deepcopy(dict(m)) for m in self.initial_memories],
            "text_rules": [deepcopy(dict(r)) for r in self.text_rules],
            "rule_disclosure": dict(self.rule_disclosure),
            "staged_entities": deepcopy(dict(self.staged_entities)),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "WorldDefinition":
        return cls(
            definition_version=int(raw.get("definition_version", 1)),
            effective_from_chapter=int(raw.get("effective_from_chapter", 0)),
            types=deepcopy(dict(raw.get("types", {}))),
            methods=tuple(deepcopy(dict(m)) for m in raw.get("methods", ())),
            uncompiled_methods=tuple(deepcopy(dict(m)) for m in raw.get("uncompiled_methods", ())),
            entities=deepcopy(dict(raw.get("entities", {}))),
            relations=tuple(deepcopy(dict(r)) for r in raw.get("relations", ())),
            needs=tuple(deepcopy(dict(n)) for n in raw.get("needs", ())),
            entity_visibility={
                str(k): tuple(v) for k, v in (raw.get("entity_visibility") or {}).items()
            },
            component_audience={
                str(eid): {str(fk): tuple(fv) for fk, fv in (fmap or {}).items()}
                for eid, fmap in (raw.get("component_audience") or {}).items()
            },
            relation_visibility=tuple(deepcopy(dict(r)) for r in raw.get("relation_visibility", ())),
            initial_memories=tuple(deepcopy(dict(m)) for m in raw.get("initial_memories", ())),
            text_rules=tuple(deepcopy(dict(r)) for r in raw.get("text_rules", ())),
            rule_disclosure={str(k): str(v) for k, v in (raw.get("rule_disclosure") or {}).items()},
            staged_entities=deepcopy(dict(raw.get("staged_entities", {}))),
        )


def normalize_relation_direction(
    rel: Mapping[str, Any],
    entities: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, str], bool]:
    """Enforce engine convention: ``持有`` / ``所有者`` points from item (事物) -> person (人物)."""
    subj = str(rel["subject"]).strip()
    pred = str(rel.get("predicate") or rel.get("key") or "").strip()
    obj = str(rel.get("object") or rel.get("target") or "").strip()
    flipped = False
    if pred in ("持有", "所有者"):
        s_kind = (entities.get(subj) or {}).get("kind")
        o_kind = (entities.get(obj) or {}).get("kind")
        if s_kind == "人物" and o_kind == "事物":
            subj, obj = obj, subj
            flipped = True
    return {"subject": subj, "predicate": pred, "object": obj}, flipped


def validate_and_partition_methods(
    book: str,
    types_spec: Mapping[str, Mapping[str, Any]],
    entities_spec: Mapping[str, Mapping[str, Any]],
    relations_spec: Sequence[Mapping[str, Any]],
    candidate_methods: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Test each candidate method individually against ``ObjectWorld`` registration rules.

    Methods that fail type, field, operation or effect checks are quarantined into
    ``uncompiled_methods`` rather than crashing the whole compilation or faking trial success.
    """
    compiled: list[dict[str, Any]] = []
    uncompiled: list[dict[str, Any]] = []

    base_setting = {
        "format": 2,
        "overview": "definition_validation",
        "rules": [],
        "types": deepcopy(dict(types_spec)),
        "entities": deepcopy(dict(entities_spec)),
        "relations": [
            {"subject": r["subject"], "predicate": r["predicate"], "object": r["object"]}
            for r in relations_spec
        ],
        "methods": [],
        "needs": [],
    }
    # Ensure the base object graph without methods is valid first.
    if entities_spec:
        ObjectWorld(book, base_setting)

    seen_keys: set[tuple[str, str]] = set()
    for raw_method in candidate_methods:
        m = {
            "owner": str(raw_method.get("owner", "")).strip(),
            "name": str(raw_method.get("name", "")).strip(),
            "target": str(raw_method.get("target", "")).strip(),
            "scope": str(raw_method.get("scope", "local")).strip(),
            "steps": [dict(s) for s in raw_method.get("steps", ())],
        }
        key = (m["owner"], m["name"])
        if key in seen_keys:
            uncompiled.append({**m, "compile_error": f"duplicate_or_empty_method:{m['name']}"})
            continue
        test_setting = deepcopy(base_setting)
        test_setting["methods"] = [*compiled, m]
        try:
            if not entities_spec:
                # Create a synthetic minimal check when no entities exist yet.
                raise ValueError("missing_instances")
            ObjectWorld(book, test_setting)
            compiled.append(m)
            seen_keys.add(key)
        except ValueError as exc:
            uncompiled.append({**m, "compile_error": str(exc)})
    return compiled, uncompiled


def project_to_v3_opening(defn: WorldDefinition) -> dict[str, Any]:
    """Project an approved ``WorldDefinition`` into V3's T0 ``opening_cards``, ``initial_relations`` and ``initial_memories``."""
    opening_cards: list[dict[str, Any]] = []
    for ident, ent in defn.entities.items():
        if ident in defn.staged_entities:
            # Far-away staged cards are not materialized into T0 KnowledgeBase opening.
            continue
        comps = {
            k: v for k, v in ent.get("components", {}).items()
            if v is not None and k != "设定"
        }
        card: dict[str, Any] = {
            "id": ident,
            "label": ent["label"],
            "kind": ent["kind"],
            "class_name": ent.get("class_name", ""),
            "components": comps,
        }
        if ident in defn.entity_visibility:
            card["audience"] = list(defn.entity_visibility[ident])
        else:
            card["audience"] = ["*"]
        comp_aud = defn.component_audience.get(ident)
        if comp_aud:
            card["component_audience"] = {k: list(v) for k, v in comp_aud.items() if k in comps}
        opening_cards.append(card)

    rel_vis_map: dict[tuple[str, str, str], list[str]] = {}
    for rv in defn.relation_visibility:
        edge = (str(rv["subject"]), str(rv["predicate"]), str(rv["object"]))
        rel_vis_map[edge] = list(rv["audience"])

    active_ids = {c["id"] for c in opening_cards}
    initial_relations: list[dict[str, Any]] = []
    for rel in defn.relations:
        s, p, o = rel["subject"], rel["predicate"], rel["object"]
        if s not in active_ids or o not in active_ids:
            continue
        aud = rel_vis_map.get((s, p, o), ["*"])
        initial_relations.append({
            "subject": s,
            "key": p,
            "target": o,
            "audience": aud,
        })

    initial_memories: list[dict[str, Any]] = []
    for mem in defn.initial_memories:
        obs = str(mem["observer"])
        subj = str(mem["subject"])
        if obs in active_ids and subj in active_ids:
            row = {
                "observer": obs,
                "mode": str(mem["mode"]),
                "subject": subj,
                "key": str(mem["key"]),
                "value": mem["value"],
            }
            if mem.get("speaker") and str(mem["speaker"]) in active_ids:
                row["speaker"] = str(mem["speaker"])
            initial_memories.append(row)

    return {
        "opening_cards": opening_cards,
        "initial_relations": initial_relations,
        "initial_memories": initial_memories,
    }


def _coerce_live_value(raw_val: Any, default_sample: Any) -> Any:
    """Align a KnowledgeBase live component value with the declared ObjectWorld scalar type."""
    if raw_val is None:
        return None
    if isinstance(default_sample, int) and not isinstance(default_sample, bool):
        if type(raw_val) is int:
            return raw_val
        if isinstance(raw_val, str):
            parsed = scalar(raw_val)
            if type(parsed) is int:
                return parsed
    if isinstance(default_sample, bool):
        if isinstance(raw_val, bool):
            return raw_val
        if isinstance(raw_val, str) and raw_val.lower() in ("true", "false"):
            return raw_val.lower() == "true"
    if isinstance(default_sample, str) and not isinstance(raw_val, str):
        return str(raw_val)
    if isinstance(raw_val, str):
        parsed = scalar(raw_val)
        if default_sample is None:
            return parsed
    return raw_val


def build_live_object_world(
    book: str,
    defn: WorldDefinition,
    kb: Any | None = None,
    *,
    chapter: int | None = None,
) -> tuple[dict[str, Any], ObjectWorld]:
    """Reconstruct a sandbox ``ObjectWorld`` by overlaying live ``KnowledgeBase`` state onto ``defn``.

    Never mutates ``KnowledgeBase`` and never exposes ``ObjectWorld.read()`` directly to actors.
    """
    types_map = deepcopy(dict(defn.types))
    entities_map = deepcopy(dict(defn.entities))
    # Include staged entities in privileged sandbox definition if present so class/method links resolve,
    # or materialize live KB entities that debuted in prose under the same stable ID.
    for sid, sent in defn.staged_entities.items():
        entities_map.setdefault(sid, deepcopy(dict(sent)))

    default_lookup: dict[str, dict[str, Any]] = {b: {} for b in BASE_CLASSES}
    pending = dict(types_map)
    while pending:
        progressed = False
        for tname, tspec in list(pending.items()):
            base = tspec["base"]
            if base in default_lookup:
                default_lookup[tname] = {**default_lookup[base], **tspec.get("defaults", {})}
                pending.pop(tname)
                progressed = True
        if not progressed:
            break

    relations_list = [
        {"subject": r["subject"], "predicate": r["predicate"], "object": r["object"]}
        for r in defn.relations
        if r["subject"] in entities_map and r["object"] in entities_map
    ]

    if kb is not None and (kb.has_opening() or kb.head() > 0):
        target_ch = kb.head() if chapter is None else min(int(chapter), kb.head())
        world_pkt = kb.view(chapter=target_ch, story=2**63 - 1, role="world").packet()
        default_cls_for_kind = {"人物": "person", "地点": "place", "事物": "thing"}

        for eid, live_ent in world_pkt.get("entities", {}).items():
            kind = live_ent["kind"]
            if eid not in entities_map:
                entities_map[eid] = {
                    "label": live_ent.get("label", eid),
                    "kind": kind,
                    "class_name": default_cls_for_kind[kind],
                    "components": {"设定": live_ent.get("label", eid)},
                }
            target_ent = entities_map[eid]
            cls_name = target_ent["class_name"]
            cls_defaults = default_lookup.get(cls_name, {})
            for cname, cwrap in live_ent.get("components", {}).items():
                val = cwrap["value"] if isinstance(cwrap, Mapping) and "value" in cwrap else cwrap
                sample = cls_defaults.get(cname, target_ent["components"].get(cname))
                coerced = _coerce_live_value(val, sample)
                target_ent["components"][cname] = coerced
                if cls_name in types_map and cname != "设定" and cname not in cls_defaults:
                    types_map[cls_name].setdefault("defaults", {})[cname] = None
                    cls_defaults[cname] = None

        # Replace spatial/unique relations and merge live active relations from KB.
        live_relations: list[dict[str, str]] = []
        for r in world_pkt.get("relations", ()):
            norm_r, _ = normalize_relation_direction(
                {"subject": r["subject"], "predicate": r["key"], "object": r["target"]},
                entities_map,
            )
            if norm_r["subject"] in entities_map and norm_r["object"] in entities_map:
                # Validate special relation endpoints before feeding world196 transaction.
                s_ent = entities_map[norm_r["subject"]]
                o_ent = entities_map[norm_r["object"]]
                pred = norm_r["predicate"]
                if pred == "位于" and o_ent["kind"] != "地点":
                    continue
                if pred in ("持有", "所有者") and (s_ent["kind"], o_ent["kind"]) != ("事物", "人物"):
                    continue
                if norm_r not in live_relations:
                    live_relations.append(norm_r)
        relations_list = live_relations

    valid_needs = [
        deepcopy(dict(n))
        for n in defn.needs
        if n.get("consumer") in entities_map
        and all(src in entities_map for src in n.get("sources", ()))
    ]

    setting = {
        "format": 2,
        "overview": "genesis_v4_live_sandbox",
        "rules": [r["content"] for r in defn.text_rules if r.get("content")],
        "types": types_map,
        "entities": entities_map,
        "relations": relations_list,
        "methods": [deepcopy(dict(m)) for m in defn.methods],
        "needs": valid_needs,
    }
    return setting, ObjectWorld(book, setting)


def run_sandbox_trial(
    book: str,
    defn: WorldDefinition,
    actions: Sequence[Mapping[str, str]],
    *,
    kb: Any | None = None,
    chapter: int | None = None,
) -> dict[str, Any]:
    """Execute disposable trial actions on the live-overlaid ``ObjectWorld``.

    Explicitly rejects uncompiled methods so an uncompiled method can never be
    reported as a successful trial.
    """
    uncompiled_by_name = {m["name"]: m for m in defn.uncompiled_methods}
    compiled_names = {m["name"] for m in defn.methods}
    for step in actions:
        mname = str(step.get("method", ""))
        if mname in uncompiled_by_name and mname not in compiled_names:
            err = uncompiled_by_name[mname].get("compile_error", "uncompiled")
            return {
                "status": "compile_failed",
                "succeeded": False,
                "reason": f"uncompiled_method:{mname}:{err}",
                "explanation": f"方法 {mname} 未通过编译校验 ({err})，不能作为可执行试演运行",
                "history": [],
            }

    setting, world = build_live_object_world(book, defn, kb, chapter=chapter)
    if not actions:
        return {
            "status": "untested",
            "succeeded": False,
            "reason": "no_actions_supplied",
            "explanation": "未提供试演动作序列",
            "history": [],
        }
    try:
        out = world.trial(actions)
        return {
            "status": "hypothesis",
            "succeeded": True,
            "reason": "",
            "explanation": "隔离分支试演通过（仅作假说参考，未写入正式事实账本）",
            "history": out["history"],
            "state": out["state"],
        }
    except ValueError as exc:
        reason = str(exc)
        return {
            "status": "blocked",
            "succeeded": False,
            "reason": reason,
            "explanation": explain_trial_error(reason),
            "history": [],
        }


def run_shortage_analysis(
    book: str,
    defn: WorldDefinition,
    unavailable: Sequence[str],
    *,
    horizon: int = 10,
    kb: Any | None = None,
    chapter: int | None = None,
) -> dict[str, Any]:
    """Run earliest-risk supply delay analysis without mutating canonical facts."""
    setting, _ = build_live_object_world(book, defn, kb, chapter=chapter)
    result = shortage(book, setting, list(unavailable), horizon=horizon)
    result["note"] = "仅表示供应中断后的最早风险到达日，不代表灾害或冲突已经发生"
    return result


__all__ = [
    "REASON_EXPLANATIONS",
    "explain_trial_error",
    "WorldDefinition",
    "normalize_relation_direction",
    "validate_and_partition_methods",
    "project_to_v3_opening",
    "build_live_object_world",
    "run_sandbox_trial",
    "run_shortage_analysis",
]
