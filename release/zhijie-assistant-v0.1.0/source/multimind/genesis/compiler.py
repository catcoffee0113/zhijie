"""M2: Pre-adoption 3-packet Binder compiler from approved discussion decisions.

Translates only already-approved AuthorDecision records into a versioned
``WorldDefinition`` (types, declarative methods, instances, relations, supply
needs, audience masks and initial character memories) without touching or
sealing ``KnowledgeBase`` prior to explicit ``adopt_opening``.
"""
from __future__ import annotations

from hashlib import sha256
from typing import Any, Callable, Mapping, Sequence

from ..world196 import BASE_CLASSES
from .bridge import person_id
from .definitions import (
    WorldDefinition,
    build_live_object_world,
    normalize_relation_direction,
    project_to_v3_opening,
    validate_and_partition_methods,
)
from .objects import describe, resolve_types, scalar
from .schemas import (
    COMPILER_EPISTEMIC_SCHEMA,
    COMPILER_INSTANCES_RELATIONS_SCHEMA,
    COMPILER_TYPES_METHODS_SCHEMA,
)
from .studio import _encode


def _ask_binder_compat(
    ask_fn: Callable[..., tuple[str, Any]],
    roles: Any,
    instruction: str,
    packet: Mapping[str, Any],
    schema: Mapping[str, Any],
    limit: int,
    variant: str,
) -> tuple[str, Any]:
    """Call 4B ``binder`` role, falling back to ``interpreter``/``verifier`` only for legacy test routers."""
    for candidate_role in ("binder", "interpreter", "verifier"):
        try:
            return ask_fn(roles, candidate_role, instruction, packet, schema, limit, variant)
        except (AssertionError, KeyError) as exc:
            msg = str(exc).strip().strip("'\"").lower()
            if candidate_role != "verifier" and msg in {
                candidate_role,
                f"unexpected role {candidate_role}",
                f"unknown role {candidate_role}",
            }:
                continue
            raise
    raise RuntimeError("binder_role_unavailable")


def collect_approved_refs(
    foundation: Mapping[str, Any],
    decisions: Sequence[Mapping[str, Any]],
) -> set[str]:
    refs: set[str] = {"brief", "foundation"}
    for dec in decisions:
        did = str(dec.get("decision_id", "")).strip()
        iid = str(dec.get("issue_id", "")).strip()
        if did:
            refs.add(did)
        if iid:
            refs.add(iid)
        for ch in dec.get("changes", ()):
            cid = str(ch.get("change_id", "")).strip()
            if cid:
                refs.add(cid)
    for row in foundation.get("decision_lineage", ()):
        if row.get("decision_id"):
            refs.add(str(row["decision_id"]))
        if row.get("issue_id"):
            refs.add(str(row["issue_id"]))
    return refs


def build_deterministic_seed_entities(foundation: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Extract canonical IDs for protagonists, initial cast and opening place directly by code."""
    seeds: dict[str, dict[str, Any]] = {}
    opening = foundation.get("opening_region", {})
    place_name = str(opening.get("name", "")).strip()
    if place_name:
        pid = place_name if place_name.isidentifier() else (
            "place_" + sha256(f"place:{place_name}:0".encode("utf-8")).hexdigest()[:12]
        )
        seeds[pid] = {
            "id": pid,
            "label": place_name,
            "kind": "地点",
            "class_name": "place",
            "description": str(opening.get("normal_life") or place_name)[:180],
            "attributes": [],
        }

    for row in foundation.get("protagonist_links", ()):
        name = str(row.get("character", "")).strip()
        if not name:
            continue
        ident = person_id(name)
        seeds[ident] = {
            "id": ident,
            "label": name,
            "kind": "人物",
            "class_name": "person",
            "description": str(row.get("position") or name)[:180],
            "attributes": [
                {"name": k, "value": str(row[k])[:120]}
                for k in ("position", "resources", "lacks", "obligation")
                if str(row.get(k, "")).strip()
            ],
        }

    for row in foundation.get("initial_cast", ()):
        name = str(row.get("character", "")).strip()
        if not name:
            continue
        ident = person_id(name)
        entry = seeds.setdefault(
            ident,
            {
                "id": ident,
                "label": name,
                "kind": "人物",
                "class_name": "person",
                "description": str(row.get("role") or name)[:180],
                "attributes": [],
            },
        )
        existing_attr_names = {a["name"] for a in entry["attributes"]}
        for k in ("role", "desire"):
            val = str(row.get(k, "")).strip()
            if val and k not in existing_attr_names:
                entry["attributes"].append({"name": k, "value": val[:120]})
                existing_attr_names.add(k)
    return seeds


def compile_opening_world(
    *,
    book: str,
    run_id: str,
    foundation: Mapping[str, Any],
    decisions: Sequence[Mapping[str, Any]],
    roles: Any,
    ask_fn: Callable[..., tuple[str, Any]],
    variant: str = "v4-compile",
    notify: Callable[..., None] = lambda **kw: None,
) -> dict[str, Any]:
    """Compile approved decisions into a ``WorldDefinition`` via 3 bounded Binder packets."""
    approved_refs = collect_approved_refs(foundation, decisions)
    seed_entities = build_deterministic_seed_entities(foundation)
    quarantined: list[dict[str, Any]] = []
    trace: dict[str, str] = {}

    approved_summary = {
        "approved_refs": sorted(approved_refs),
        "world_rules": list(foundation.get("world_rules", ())),
        "core_mechanisms": list(foundation.get("core_mechanisms", ())),
        "resource_system": foundation.get("resource_system", ""),
        "institutions": list(foundation.get("institutions", ())),
        "opening_region": dict(foundation.get("opening_region", {})),
        "starting_humanities": dict(foundation.get("starting_humanities", {})),
        "protagonist_links": list(foundation.get("protagonist_links", ())),
        "initial_cast": list(foundation.get("initial_cast", ())),
        "local_constraints": list(foundation.get("local_constraints", ())),
        "preset_entities": list(seed_entities.values()),
    }

    # --- Packet 1: Types, declarative methods & non-executable text rules ---
    notify(
        run_id=run_id,
        issue_id="compile.types_methods",
        phase="compile_opening",
        role="binder",
        status="request_started",
        input_refs=sorted(approved_refs),
        artifact_id="",
    )
    k1, pkt_types = _ask_binder_compat(
        ask_fn,
        roles,
        "你是4B建卡编译器（第1包：类型与方法）。仅翻译已批准的设定，严禁发明新规则。"
        "从 person、place、thing 派生确实需要状态跟踪或执行动作的类型；"
        "方法只能使用允许的受限操作表，无法精确计算的内容放入 text_rules；"
        "每项 source_ref 必须指向 approved_refs 中的上游依据。",
        approved_summary,
        COMPILER_TYPES_METHODS_SCHEMA,
        2600,
        variant + ".p1",
    )
    trace["types_methods"] = k1
    notify(
        run_id=run_id,
        issue_id="compile.types_methods",
        phase="compile_opening",
        role="binder",
        status="reply_saved",
        input_refs=sorted(approved_refs),
        artifact_id=k1,
    )

    valid_raw_classes: list[dict[str, Any]] = []
    for cls_row in pkt_types.get("types", ()):
        if cls_row["source_ref"] not in approved_refs:
            quarantined.append({"kind": "type", "item": cls_row, "reason": "unapproved_source_ref"})
            continue
        if cls_row["name"] in BASE_CLASSES:
            continue
        valid_raw_classes.append({
            "name": cls_row["name"],
            "base": cls_row["base"],
            "attributes": [dict(a) for a in cls_row.get("attributes", ()) if a["name"] != "设定"],
        })

    valid_text_rules: list[dict[str, Any]] = []
    for tr in pkt_types.get("text_rules", ()):
        if tr["source_ref"] not in approved_refs:
            quarantined.append({"kind": "text_rule", "item": tr, "reason": "unapproved_binder_rule"})
            continue
        valid_text_rules.append(dict(tr, executable=False))

    raw_methods: list[dict[str, Any]] = []
    for m_row in pkt_types.get("methods", ()):
        if m_row["source_ref"] not in approved_refs:
            quarantined.append({"kind": "method", "item": m_row, "reason": "unapproved_binder_method"})
            continue
        raw_methods.append(dict(m_row))

    # --- Packet 2: Concrete opening instances, spatial/holding relations & supply needs ---
    pkt2_input = {
        **approved_summary,
        "declared_types": valid_raw_classes,
    }
    notify(
        run_id=run_id,
        issue_id="compile.instances_relations",
        phase="compile_opening",
        role="binder",
        status="request_started",
        input_refs=[k1],
        artifact_id="",
    )
    k2, pkt_inst = _ask_binder_compat(
        ask_fn,
        roles,
        "你是4B建卡编译器（第2包：实例与关系）。仅翻译首卷开场需要的实体、空间/持有关系及供应延迟依赖。"
        "优先沿用 preset_entities 的稳定 id；持有关系方向为 物品 -> 人物，位置关系谓词为 位于；"
        "每项 source_ref 必须来自 approved_refs。",
        pkt2_input,
        COMPILER_INSTANCES_RELATIONS_SCHEMA,
        2800,
        variant + ".p2",
    )
    trace["instances_relations"] = k2
    notify(
        run_id=run_id,
        issue_id="compile.instances_relations",
        phase="compile_opening",
        role="binder",
        status="reply_saved",
        input_refs=[k1],
        artifact_id=k2,
    )

    # Merge deterministic seed entities with Binder's translated cards (aliasing labels to canonical IDs).
    label_to_id: dict[str, str] = {row["label"]: eid for eid, row in seed_entities.items()}
    merged_cards: dict[str, dict[str, Any]] = {eid: dict(row) for eid, row in seed_entities.items()}

    for c_row in pkt_inst.get("entities", ()):
        if c_row["source_ref"] not in approved_refs:
            quarantined.append({"kind": "entity", "item": c_row, "reason": "unapproved_source_ref"})
            continue
        raw_id = str(c_row["id"]).strip()
        label = str(c_row["label"]).strip()
        if any(ch.isspace() for ch in raw_id) or raw_id == "*" or ":event:" in raw_id:
            raw_id = person_id(label) if c_row["kind"] == "人物" else (
                "obj_" + sha256(label.encode("utf-8")).hexdigest()[:10]
            )
        # Keep protagonist/cast IDs unified with V3 bridge.person_id when labels match,
        # while honoring Binder's explicit stable IDs for places and objects.
        if c_row["kind"] != "人物" and label in label_to_id:
            old_seed_id = label_to_id[label]
            if old_seed_id != raw_id and old_seed_id in seed_entities and raw_id not in merged_cards:
                seed_row = merged_cards.pop(old_seed_id)
                seed_row["id"] = raw_id
                merged_cards[raw_id] = seed_row
                label_to_id[label] = raw_id
                label_to_id[old_seed_id] = raw_id
        canonical_id = label_to_id.get(label, raw_id)
        label_to_id[label] = canonical_id
        label_to_id[raw_id] = canonical_id

        clean_attrs = [dict(a) for a in c_row.get("attributes", ()) if a["name"] != "设定"]
        if canonical_id in merged_cards:
            existing = merged_cards[canonical_id]
            if c_row["class_name"] not in BASE_CLASSES or existing["class_name"] in BASE_CLASSES:
                existing["class_name"] = c_row["class_name"]
            seen_names = {a["name"] for a in existing["attributes"]}
            for a in clean_attrs:
                if a["name"] not in seen_names:
                    existing["attributes"].append(a)
                    seen_names.add(a["name"])
        else:
            merged_cards[canonical_id] = {
                "id": canonical_id,
                "label": label,
                "kind": c_row["kind"],
                "class_name": c_row["class_name"],
                "description": c_row["description"],
                "attributes": clean_attrs,
            }

    empty_prev = {"overview": "", "rules": [], "types": {}, "entities": {}, "relations": [], "needs": [], "methods": []}
    author_struct = {
        "overview": str(foundation.get("world_overview") or book)[:800] or book,
        "rules": [str(r) for r in foundation.get("world_rules", ())],
        "classes": valid_raw_classes,
        "cards": list(merged_cards.values()),
    }
    resolved_struct, type_resolutions = resolve_types(empty_prev, author_struct)
    # Guard against undeclared custom class names emitted by small models: fallback to base class for kind.
    declared_type_names = {row["name"] for row in resolved_struct["classes"]} | set(BASE_CLASSES)
    fallback_cls = {"人物": "person", "地点": "place", "事物": "thing"}
    for card_row in resolved_struct["cards"]:
        if card_row["class_name"] not in declared_type_names:
            old_cls = card_row["class_name"]
            card_row["class_name"] = fallback_cls[card_row["kind"]]
            type_resolutions.append({
                "name": card_row["id"],
                "field": "class_name",
                "old": old_cls,
                "new": card_row["class_name"],
            })

    described_world = describe(empty_prev, resolved_struct)
    entities_spec = described_world["entities"]
    types_spec = described_world["types"]

    # Materialize non-None inherited class defaults onto instances so T0 KB cards
    # and Packet-3 component_audience checks see inherited state slots (e.g. warmth=0).
    resolved_defaults: dict[str, dict[str, Any]] = {b: {} for b in BASE_CLASSES}
    pending_types = dict(types_spec)
    while pending_types:
        progressed = False
        for tname, tspec in list(pending_types.items()):
            base = tspec["base"]
            if base in resolved_defaults:
                resolved_defaults[tname] = {
                    **resolved_defaults[base],
                    **{k: v for k, v in tspec.get("defaults", {}).items() if v is not None},
                }
                pending_types.pop(tname)
                progressed = True
        if not progressed:
            break
    for ent in entities_spec.values():
        inh = resolved_defaults.get(ent["class_name"], {})
        if inh:
            ent["components"] = {**inh, **ent["components"]}

    def resolve_ref_id(token: str) -> str:
        token = str(token or "").strip()
        if token in entities_spec:
            return token
        return label_to_id.get(token, token)

    normalized_relations: list[dict[str, str]] = []
    occupied_spatial: set[str] = set()
    occupied_holders: set[str] = set()
    for r_row in pkt_inst.get("relations", ()):
        if r_row["source_ref"] not in approved_refs:
            quarantined.append({"kind": "relation", "item": r_row, "reason": "unapproved_source_ref"})
            continue
        candidate = {
            "subject": resolve_ref_id(r_row["subject"]),
            "predicate": str(r_row["predicate"]).strip(),
            "object": resolve_ref_id(r_row["object"]),
        }
        if candidate["subject"] not in entities_spec or candidate["object"] not in entities_spec:
            quarantined.append({"kind": "relation", "item": r_row, "reason": "unknown_endpoint"})
            continue
        norm_rel, _ = normalize_relation_direction(candidate, entities_spec)
        s_id, pred, o_id = norm_rel["subject"], norm_rel["predicate"], norm_rel["object"]
        if s_id == o_id:
            continue
        s_kind = entities_spec[s_id]["kind"]
        o_kind = entities_spec[o_id]["kind"]
        if pred == "位于":
            if o_kind != "地点" or s_id in occupied_spatial:
                continue
            occupied_spatial.add(s_id)
        elif pred in ("持有", "所有者"):
            if (s_kind, o_kind) != ("事物", "人物") or s_id in occupied_holders:
                continue
            occupied_holders.add(s_id)
        if norm_rel not in normalized_relations:
            normalized_relations.append(norm_rel)

    # Ensure every protagonist has an explicit initial location at T0 if an opening place exists.
    default_place_id = next((eid for eid, e in entities_spec.items() if e["kind"] == "地点"), "")
    if default_place_id:
        for row in foundation.get("protagonist_links", ()):
            pid = person_id(str(row.get("character", "")).strip())
            if pid in entities_spec and pid not in occupied_spatial:
                normalized_relations.append({
                    "subject": pid,
                    "predicate": "位于",
                    "object": default_place_id,
                })
                occupied_spatial.add(pid)

    valid_needs: list[dict[str, Any]] = []
    for n_row in pkt_inst.get("needs", ()):
        if n_row["source_ref"] not in approved_refs:
            quarantined.append({"kind": "need", "item": n_row, "reason": "unapproved_source_ref"})
            continue
        consumer = resolve_ref_id(n_row["consumer"])
        sources = list(dict.fromkeys(resolve_ref_id(s) for s in n_row["sources"]))
        if (
            consumer in entities_spec
            and sources
            and consumer not in sources
            and all(s in entities_spec for s in sources)
        ):
            entry_need = {
                "consumer": consumer,
                "sources": sources,
                "delay_days": int(n_row["delay_days"]),
            }
            if entry_need not in valid_needs:
                valid_needs.append(entry_need)
        else:
            quarantined.append({"kind": "need", "item": n_row, "reason": "invalid_dependency_endpoints"})

    # Partition methods into compiled vs uncompiled (downgrading uncompiled to non-executable text rules).
    compiled_methods, uncompiled_methods = validate_and_partition_methods(
        book,
        types_spec,
        entities_spec,
        normalized_relations,
        raw_methods,
    )
    for bad_m in uncompiled_methods:
        valid_text_rules.append({
            "rule_id": f"uncompiled_{bad_m['owner']}_{bad_m['name']}",
            "content": f"{bad_m['owner']}.{bad_m['name']} -> {bad_m['target']} (未编译为可执行方法: {bad_m['compile_error']})",
            "reason": bad_m["compile_error"],
            "source_ref": "compiler_fallback",
            "executable": False,
        })

    # --- Packet 3: Epistemic visibility & initial character memories ---
    people_ids = sorted(eid for eid, e in entities_spec.items() if e["kind"] == "人物")
    pkt3_input = {
        "approved_refs": sorted(approved_refs),
        "entities": {
            eid: {
                "label": e["label"],
                "kind": e["kind"],
                "class_name": e["class_name"],
                "fields": sorted(k for k in e["components"] if k != "设定"),
            }
            for eid, e in entities_spec.items()
        },
        "relations": normalized_relations,
        "people_ids": people_ids,
        "initial_cast": list(foundation.get("initial_cast", ())),
        "protagonist_links": list(foundation.get("protagonist_links", ())),
    }
    notify(
        run_id=run_id,
        issue_id="compile.epistemic",
        phase="compile_opening",
        role="binder",
        status="request_started",
        input_refs=[k1, k2],
        artifact_id="",
    )
    k3, pkt_epi = _ask_binder_compat(
        ask_fn,
        roles,
        "你是4B建卡编译器（第3包：认知与观察权限）。将已批准人物的知情边界翻译为组件 audience 与初始 Memory。"
        "公开实体或公开关系可用 * 或全部在场人物 id；私有属性只列知情人物 id；"
        "人物的主观信念、旧图印象或推断必须放入 initial_memories（mode 用 相信/推测/听闻 等中性词，禁止写误信标记）。",
        pkt3_input,
        COMPILER_EPISTEMIC_SCHEMA,
        2400,
        variant + ".p3",
    )
    trace["epistemic"] = k3
    notify(
        run_id=run_id,
        issue_id="compile.epistemic",
        phase="compile_opening",
        role="binder",
        status="reply_saved",
        input_refs=[k1, k2],
        artifact_id=k3,
    )

    def clean_audience(members: Sequence[str]) -> tuple[str, ...]:
        if "*" in members:
            return ("*",)
        resolved = sorted({resolve_ref_id(m) for m in members if resolve_ref_id(m) in people_ids})
        return tuple(resolved)

    entity_vis: dict[str, tuple[str, ...]] = {}
    for ev in pkt_epi.get("entity_visibility", ()):
        eid = resolve_ref_id(ev["entity_id"])
        aud = clean_audience(ev["audience"])
        if eid in entities_spec and aud:
            entity_vis[eid] = aud

    comp_aud: dict[str, dict[str, tuple[str, ...]]] = {}
    # Default: personal desire/lacks/obligation on person cards stay private to that person unless specified.
    for pid in people_ids:
        priv_fields = {
            k: (pid,)
            for k in entities_spec[pid]["components"]
            if k in ("position", "resources", "lacks", "obligation", "role", "desire")
        }
        if priv_fields:
            comp_aud[pid] = priv_fields

    for ca in pkt_epi.get("component_audience", ()):
        eid = resolve_ref_id(ca["entity_id"])
        fld = str(ca["field"]).strip()
        aud = clean_audience(ca["audience"])
        if eid in entities_spec and fld in entities_spec[eid]["components"] and aud:
            comp_aud.setdefault(eid, {})[fld] = aud

    rel_vis: list[dict[str, Any]] = []
    for rv in pkt_epi.get("relation_visibility", ()):
        cand, _ = normalize_relation_direction(
            {
                "subject": resolve_ref_id(rv["subject"]),
                "predicate": str(rv["predicate"]).strip(),
                "object": resolve_ref_id(rv["object"]),
            },
            entities_spec,
        )
        aud = clean_audience(rv["audience"])
        if cand in normalized_relations and aud:
            rel_vis.append({**cand, "audience": list(aud)})

    init_memories: list[dict[str, Any]] = []
    for mem in pkt_epi.get("initial_memories", ()):
        if mem["source_ref"] not in approved_refs:
            quarantined.append({"kind": "memory", "item": mem, "reason": "unapproved_source_ref"})
            continue
        obs = resolve_ref_id(mem["observer"])
        subj = resolve_ref_id(mem["subject"])
        if obs not in people_ids or subj not in entities_spec:
            quarantined.append({"kind": "memory", "item": mem, "reason": "unknown_observer_or_subject"})
            continue
        # Ensure observer is allowed to know the subject entity exists at T0!
        subj_aud = entity_vis.get(subj, ("*",))
        if "*" not in subj_aud and obs not in subj_aud:
            entity_vis[subj] = tuple(sorted(set(subj_aud) | {obs}))
        parsed_val = scalar(mem["value"]) if isinstance(mem["value"], str) else mem["value"]
        # Preserve original string for descriptive measurements like "十二丈".
        if parsed_val is None:
            parsed_val = mem["value"]
        init_memories.append({
            "observer": obs,
            "mode": str(mem["mode"]),
            "subject": subj,
            "key": str(mem["key"]).strip(),
            "value": parsed_val,
        })

    defn = WorldDefinition(
        definition_version=1,
        effective_from_chapter=0,
        types=types_spec,
        methods=tuple(compiled_methods),
        uncompiled_methods=tuple(uncompiled_methods),
        entities=entities_spec,
        relations=tuple(normalized_relations),
        needs=tuple(valid_needs),
        entity_visibility=entity_vis,
        component_audience=comp_aud,
        relation_visibility=tuple(rel_vis),
        initial_memories=tuple(init_memories),
        text_rules=tuple(valid_text_rules),
        rule_disclosure={str(r): "public" for r in foundation.get("world_rules", ())},
        staged_entities={},
    )

    # Verify sandbox projection materializes cleanly without touching KnowledgeBase.
    _, sandbox_world = build_live_object_world(book, defn, kb=None)
    opening_projection = project_to_v3_opening(defn)

    return {
        "definition": defn.to_dict(),
        "opening_projection": opening_projection,
        "type_resolutions": type_resolutions,
        "quarantined": quarantined,
        "sandbox_digest": sandbox_world.engine.state.digest(),
        "trace": trace,
    }


__all__ = [
    "collect_approved_refs",
    "build_deterministic_seed_entities",
    "compile_opening_world",
]
