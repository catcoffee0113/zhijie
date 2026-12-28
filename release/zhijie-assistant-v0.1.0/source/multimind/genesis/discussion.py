"""M1: Incremental, issue-driven multi-round genesis discussion engine.

Executes bounded ``Muse -> Actor -> Audience(Reader) -> Author`` rounds without
forwarding full chat transcripts, enforces Reader/Actor isolation within each
round, supports dependency-tracked blocking sub-issues within ``extra_budget``,
persists step-level checkpoints for exact resume, and deterministically
assembles a V3-compatible foundation packet without a final monolithic rewrite.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
from typing import Any, Callable, Mapping, Sequence

from .bridge import normalize
from .schemas import (
    AUTHOR_DECISION_SCHEMA,
    ISSUE_ACTOR_SCHEMA,
    ISSUE_MUSE_SCHEMA,
    ISSUE_READER_SCHEMA,
)
from .studio import _encode


BACKBONE_PHASES: tuple[tuple[str, str, tuple[str, ...], str, str], ...] = (
    (
        "world.01",
        "world_operation",
        (),
        "确定世界的整体地理尺度、核心运行现象、触发条件、失效边界、代价、异常及历史成因，说明无主角介入时的自然流转。",
        "世界底层运行规律与机制边界",
    ),
    (
        "society.02",
        "society_operation",
        ("world.01",),
        "基于已采纳的世界运行规律，确定资源流向、普通人生计、维持秩序的组织制度、既有结构性冲突以及制度失灵时的民间应对。",
        "社会资源流转与开篇冲突背景",
    ),
    (
        "characters.03",
        "characters_direction",
        ("world.01", "society.02"),
        "结合作品标签与主角起点，确定每位主角参与世界的理由、各自掌握的独特条件与分歧、可修订的全书终局方向、主线争议、成长弧线、长期伏笔及分卷规划。",
        "主角行动支点与全书方向",
    ),
    (
        "opening.04",
        "opening_region",
        ("world.01", "society.02", "characters.03"),
        "确定开场地区的连通地点与路程成本、日常烟火细节、关键配角及其知情边界、第一卷必须面对的选择、逐层揭示顺序以及远方按需扩展触发项。",
        "第一卷开场舞台与建卡清单",
    ),
)

PHASE_ALLOWED_SCOPES: dict[str, frozenset[str]] = {
    "world_operation": frozenset({
        "world_overview", "world_rules", "world_foundation",
        "world_axes", "core_mechanisms", "local_constraint",
    }),
    "society_operation": frozenset({
        "resource_system", "institutions", "world_foundation",
        "world_conflicts", "world_rules", "local_constraint",
    }),
    "characters_direction": frozenset({
        "protagonist_links", "character_growth", "final_goal",
        "main_conflict", "foreshadowing", "tag_directions",
        "initial_volumes", "world_rules",
    }),
    "opening_region": frozenset({
        "opening_region", "starting_humanities", "initial_cast",
        "reveal_plan", "local_constraint", "world_rules",
    }),
    "sub_issue": frozenset({
        "world_rules", "core_mechanisms", "resource_system",
        "institutions", "world_conflicts", "protagonist_links",
        "opening_region", "starting_humanities", "initial_cast",
        "reveal_plan", "local_constraint",
    }),
}

URGENCY_PRIORITY = {
    "foundation_blocker": 40,
    "opening_blocker": 30,
    "scene_detail": 15,
    "distant_future": 5,
}


@dataclass(frozen=True)
class Issue:
    id: str
    parent_id: str
    phase: str
    question: str
    depends_on: tuple[str, ...]
    needed_for: str
    scope: tuple[str, ...]
    status: str = "pending"
    depth: int = 0
    dedup_key: str = ""
    dispute_context: Mapping[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["depends_on"] = list(self.depends_on)
        data["scope"] = list(self.scope)
        data["dispute_context"] = dict(self.dispute_context) if self.dispute_context else {}
        return data

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Issue":
        return cls(
            id=str(raw["id"]),
            parent_id=str(raw.get("parent_id", "")),
            phase=str(raw["phase"]),
            question=str(raw["question"]),
            depends_on=tuple(raw.get("depends_on", ())),
            needed_for=str(raw.get("needed_for", "")),
            scope=tuple(raw.get("scope", ())),
            status=str(raw.get("status", "pending")),
            depth=int(raw.get("depth", 0)),
            dedup_key=str(raw.get("dedup_key", "")),
            dispute_context=dict(raw.get("dispute_context") or {}),
        )


@dataclass(frozen=True)
class AuthorDecision:
    decision_id: str
    issue_id: str
    phase: str
    accepted_refs: tuple[str, ...]
    rejected_notes: tuple[Mapping[str, str], ...]
    response_to: tuple[str, ...]
    rationale: str
    changes: tuple[Mapping[str, Any], ...]
    consequences: tuple[str, ...]
    blocking_questions: tuple[Mapping[str, Any], ...]
    deferred: tuple[Mapping[str, Any], ...]
    resolved_ids: tuple[str, ...]
    upstream_decision_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "issue_id": self.issue_id,
            "phase": self.phase,
            "accepted_refs": list(self.accepted_refs),
            "rejected_notes": [dict(x) for x in self.rejected_notes],
            "response_to": list(self.response_to),
            "rationale": self.rationale,
            "changes": [dict(x) for x in self.changes],
            "consequences": list(self.consequences),
            "blocking_questions": [dict(x) for x in self.blocking_questions],
            "deferred": [dict(x) for x in self.deferred],
            "resolved_ids": list(self.resolved_ids),
            "upstream_decision_ids": list(self.upstream_decision_ids),
        }


def _norm_token(text: str) -> str:
    return re.sub(r"[\s，。！？、：；,.!?;:（）()\"'“”‘’\-_/]+", "", str(text or "")).lower()


def compute_dedup_key(target_object: str, conflict_condition: str, decision_needed: str) -> str:
    payload = [
        _norm_token(target_object),
        _norm_token(conflict_condition),
        _norm_token(decision_needed),
    ]
    return sha256(_encode(payload).encode("utf-8")).hexdigest()[:24]


def build_initial_issues() -> list[Issue]:
    issues: list[Issue] = []
    for ident, phase, deps, question, needed_for in BACKBONE_PHASES:
        scopes = tuple(sorted(PHASE_ALLOWED_SCOPES[phase]))
        issues.append(
            Issue(
                id=ident,
                parent_id="",
                phase=phase,
                question=question,
                depends_on=deps,
                needed_for=needed_for,
                scope=scopes,
                status="pending",
                depth=0,
                dedup_key=compute_dedup_key(ident, phase, question),
            )
        )
    return issues


def rank_blocking_questions(
    questions: Sequence[Mapping[str, Any]],
    decisions_so_far: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Order candidate sub-issues without requiring a materialized V2 object graph."""
    known_terms: list[str] = []
    for dec in decisions_so_far:
        for ch in dec.get("changes", ()):
            key = str(ch.get("target_key", "")).strip()
            if key:
                known_terms.append(key)
    ranked: list[tuple[int, int, dict[str, Any]]] = []
    for idx, q in enumerate(questions):
        urgency = str(q.get("urgency", "scene_detail"))
        base = URGENCY_PRIORITY.get(urgency, 10)
        target = str(q.get("target_object", ""))
        q_text = str(q.get("question", "")) + " " + target
        dep_hits = sum(1 for term in known_terms if term and term in q_text)
        score = base + min(dep_hits * 2, 10)
        ranked.append((score, -idx, dict(q, priority_score=score)))
    ranked.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return [row for _, _, row in ranked]


def _details_dict(change: Mapping[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for pair in change.get("details", ()):
        if isinstance(pair, Mapping):
            k = str(pair.get("k", "")).strip()
            v = str(pair.get("v", "")).strip()
            if k and v:
                out[k] = v
    return out


def select_upstream_context(
    issue: Issue,
    all_issues: Mapping[str, Issue],
    decisions: Mapping[str, Mapping[str, Any]],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Collect only accepted conclusions that ``issue`` depends on (including resolved sub-issues)."""
    relevant_issue_ids: list[str] = []
    queue = list(issue.depends_on)
    if issue.parent_id and issue.parent_id not in queue:
        queue.append(issue.parent_id)
    seen: set[str] = set()
    while queue:
        curr = queue.pop(0)
        if curr in seen:
            continue
        seen.add(curr)
        relevant_issue_ids.append(curr)
        # Include any completed sub-issues attached to this dependency.
        for cand_id, cand in all_issues.items():
            if cand.parent_id == curr and cand_id in decisions and cand_id not in seen:
                queue.append(cand_id)

    decision_ids: list[str] = []
    compact_decisions: list[dict[str, Any]] = []
    for iid in relevant_issue_ids:
        dec = decisions.get(iid)
        if not dec:
            continue
        did = str(dec["decision_id"])
        decision_ids.append(did)
        compact_decisions.append({
            "decision_id": did,
            "issue_id": iid,
            "phase": dec["phase"],
            "changes": [
                {
                    "change_id": c["change_id"],
                    "scope": c["scope"],
                    "target_key": c["target_key"],
                    "summary": c["summary"],
                    "details": c.get("details", []),
                }
                for c in dec.get("changes", ())
            ],
            "consequences": list(dec.get("consequences", ())),
        })
    return decision_ids, compact_decisions


def ask_audience_compat(
    ask_fn: Callable[..., tuple[str, Any]],
    roles: Any,
    instruction: str,
    packet: Mapping[str, Any],
    schema: Mapping[str, Any],
    limit: int,
    variant: str,
) -> tuple[str, Any]:
    """Route ReaderMind through ``audience`` (V1/V2 convention), falling back to ``reader`` only on role name mismatch."""
    try:
        return ask_fn(roles, "audience", instruction, packet, schema, limit, variant)
    except (AssertionError, KeyError) as exc:
        msg = str(exc).strip().strip("'\"").lower()
        if msg in {"audience", "unexpected role audience", "unknown role audience"}:
            return ask_fn(roles, "reader", instruction, packet, schema, limit, variant)
        raise


def assemble_foundation_from_decisions(
    brief_dict: Mapping[str, Any],
    protagonist_seeds: Mapping[str, Mapping[str, Any]],
    decisions_ordered: Sequence[Mapping[str, Any]],
    deferred_triggers: Sequence[Mapping[str, Any]],
    unresolved_gaps: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Deterministically merge per-issue AuthorDecision changes by field ownership.

    User-locked fields in ``brief_dict['locked_fields']`` are strictly protected.
    Never calls a model to regenerate the full foundation.
    """
    locked = set(brief_dict.get("locked_fields", ()))
    locked_protagonists = tuple(brief_dict.get("protagonists", ()))
    quarantined_locks: list[dict[str, Any]] = []

    world_overview_parts: list[str] = []
    world_rules: list[str] = []
    world_foundation: dict[str, str] = {
        "ontology": "",
        "geography": "",
        "history": "",
        "ecology": "",
        "society": "",
        "culture": "",
        "power_structure": "",
    }
    starting_humanities: dict[str, str] = {
        "customs": "",
        "economy": "",
        "daily_life": "",
        "beliefs": "",
        "taboos": "",
        "local_conflict": "",
        "protagonist_entry": "",
    }
    world_axes: dict[str, dict[str, str]] = {}
    core_mechanisms: dict[str, dict[str, str]] = {}
    resource_parts: list[str] = []
    institutions: dict[str, dict[str, str]] = {}
    world_conflicts: dict[str, dict[str, str]] = {}
    protagonist_links: dict[str, dict[str, str]] = {}
    character_growth: dict[str, dict[str, str]] = {}
    final_goal = ""
    main_conflict = ""
    foreshadowing: list[dict[str, Any]] = []
    tag_directions: dict[str, str] = {}
    initial_volumes: dict[str, dict[str, Any]] = {}
    opening_region: dict[str, Any] = {
        "name": "",
        "normal_life": "",
        "conflict": "",
        "routes": [],
        "boundaries": [],
    }
    initial_cast: dict[str, dict[str, str]] = {}
    reveal_plan: dict[str, dict[str, str]] = {}
    local_constraints: list[dict[str, Any]] = []
    decision_lineage: list[dict[str, Any]] = []

    for dec in decisions_ordered:
        phase = str(dec.get("phase", "sub_issue"))
        allowed = PHASE_ALLOWED_SCOPES.get(phase, PHASE_ALLOWED_SCOPES["sub_issue"])
        did = str(dec.get("decision_id", ""))
        decision_lineage.append({
            "decision_id": did,
            "issue_id": dec.get("issue_id"),
            "phase": phase,
            "accepted_refs": list(dec.get("accepted_refs", ())),
            "response_to": list(dec.get("response_to", ())),
            "upstream_decision_ids": list(dec.get("upstream_decision_ids", ())),
        })

        for ch in dec.get("changes", ()):
            scope = str(ch.get("scope", "")).strip()
            key = str(ch.get("target_key", "")).strip()
            summary = str(ch.get("summary", "")).strip()
            info = _details_dict(ch)

            # Enforce phase field ownership (sub_issue may patch cross-cutting rules/local items).
            if scope not in allowed and phase != "sub_issue":
                quarantined_locks.append({
                    "decision_id": did,
                    "change_id": ch.get("change_id"),
                    "reason": f"scope_outside_phase_ownership:{phase}:{scope}",
                })
                continue

            # Protect user-locked brief fields (allowing initial final_goal fill once when ending_tendency is locked).
            if (scope in locked and not (scope == "final_goal" and not final_goal)) or key in locked:
                quarantined_locks.append({
                    "decision_id": did,
                    "change_id": ch.get("change_id"),
                    "reason": f"locked_field_protected:{scope}:{key}",
                })
                continue

            if scope == "world_overview":
                if summary and summary not in world_overview_parts:
                    world_overview_parts.append(summary)
            elif scope == "world_rules":
                rule_text = info.get("rule", summary)
                if rule_text and rule_text not in world_rules:
                    world_rules.append(rule_text)
            elif scope == "world_foundation":
                if key in world_foundation:
                    world_foundation[key] = summary
                for fk in tuple(world_foundation):
                    if fk in info:
                        world_foundation[fk] = info[fk]
            elif scope == "world_axes":
                axis_name = info.get("axis", key or f"axis_{len(world_axes) + 1}")
                world_axes[axis_name] = {
                    "axis": axis_name,
                    "rule": info.get("rule", summary),
                    "consequence": info.get("consequence", summary),
                }
            elif scope == "core_mechanisms":
                mid = info.get("mechanism_id", key or f"mech_{len(core_mechanisms) + 1}")
                prev = core_mechanisms.get(mid, {})
                core_mechanisms[mid] = {
                    "mechanism_id": mid,
                    "definition": info.get("definition", prev.get("definition") or summary),
                    "operation": info.get("operation", prev.get("operation") or summary),
                    "limits": info.get("limits", prev.get("limits") or "受时间与地理条件限制"),
                    "cost": info.get("cost", prev.get("cost") or "消耗局部储备或承担失衡代价"),
                    "conflict": info.get("conflict", prev.get("conflict") or summary),
                }
            elif scope == "resource_system":
                if summary and summary not in resource_parts:
                    resource_parts.append(summary)
            elif scope == "institutions":
                inst_name = info.get("name", key or f"机构_{len(institutions) + 1}")
                prev = institutions.get(inst_name, {})
                institutions[inst_name] = {
                    "name": inst_name,
                    "role": info.get("role", prev.get("role") or summary),
                    "authority": info.get("authority", prev.get("authority") or summary),
                    "impact": info.get("impact", prev.get("impact") or summary),
                }
            elif scope == "world_conflicts":
                cid = info.get("conflict_id", key or f"conflict_{len(world_conflicts) + 1}")
                prev = world_conflicts.get(cid, {})
                world_conflicts[cid] = {
                    "conflict_id": cid,
                    "sides": info.get("sides", prev.get("sides") or key or "利益相关各方"),
                    "root": info.get("root", prev.get("root") or summary),
                    "stakes": info.get("stakes", prev.get("stakes") or summary),
                    "visible_form": info.get("visible_form", prev.get("visible_form") or summary),
                    "long_term": info.get("long_term", prev.get("long_term") or summary),
                }
            elif scope == "protagonist_links":
                char_name = info.get("character", key)
                if "protagonists" in locked and char_name not in locked_protagonists:
                    quarantined_locks.append({
                        "decision_id": did,
                        "change_id": ch.get("change_id"),
                        "reason": f"locked_protagonists_mismatch:{char_name}",
                    })
                    continue
                if char_name:
                    seed_row = protagonist_seeds.get(char_name, {})
                    prev = protagonist_links.get(char_name, {})
                    protagonist_links[char_name] = {
                        "character": char_name,
                        "position": info.get("position", prev.get("position") or seed_row.get("skill") or summary),
                        "resources": info.get("resources", prev.get("resources") or seed_row.get("skill") or summary),
                        "lacks": info.get("lacks", prev.get("lacks") or seed_row.get("want") or "信息与资源受限"),
                        "obligation": info.get("obligation", prev.get("obligation") or seed_row.get("keep") or summary),
                    }
            elif scope == "character_growth":
                char_name = info.get("character", key)
                if char_name:
                    character_growth[char_name] = {
                        "character": char_name,
                        "direction": info.get("direction", summary),
                        "pressure": info.get("pressure", summary),
                    }
            elif scope == "final_goal":
                if ("ending_tendency" in locked or "final_goal" in locked) and final_goal:
                    quarantined_locks.append({
                        "decision_id": did,
                        "change_id": ch.get("change_id"),
                        "reason": f"locked_field_protected:{scope}:{key}",
                    })
                    continue
                final_goal = summary
            elif scope == "main_conflict":
                main_conflict = summary
            elif scope == "foreshadowing":
                foreshadowing.append({
                    "id": key or f"fs_{len(foreshadowing) + 1}",
                    "content": summary,
                    "setup": info.get("setup", summary),
                    "expected_payoff": info.get("expected_payoff", summary),
                })
            elif scope == "tag_directions":
                if "tags" in locked and key not in {t["id"] for t in brief_dict.get("tags", ())}:
                    quarantined_locks.append({
                        "decision_id": did,
                        "change_id": ch.get("change_id"),
                        "reason": f"locked_tags_unknown_id:{key}",
                    })
                    continue
                if key:
                    tag_directions[key] = summary
            elif scope == "initial_volumes":
                vid = info.get("volume_id", key or "v1")
                start_ch = int(info["start_chapter"]) if info.get("start_chapter", "").isdigit() else 1
                end_ch = int(info["end_chapter"]) if info.get("end_chapter", "").isdigit() else max(start_ch + 7, 6)
                initial_volumes[vid] = {
                    "volume_id": vid,
                    "title": info.get("title", key or "第一卷"),
                    "purpose": info.get("purpose", summary),
                    "start_chapter": start_ch,
                    "end_chapter": max(start_ch, end_ch),
                    "conflict": info.get("conflict", summary),
                }
            elif scope == "opening_region":
                if info.get("name") or (key and key != "opening_region" and not opening_region["name"]):
                    opening_region["name"] = info.get("name", key)
                if info.get("normal_life"):
                    opening_region["normal_life"] = info["normal_life"]
                elif not opening_region["normal_life"]:
                    opening_region["normal_life"] = summary
                if info.get("conflict"):
                    opening_region["conflict"] = info["conflict"]
                elif summary:
                    opening_region["conflict"] = summary
                if info.get("routes"):
                    routes = [x.strip() for x in re.split(r"[；;、|]", info["routes"]) if x.strip()]
                    for r in routes:
                        if r not in opening_region["routes"]:
                            opening_region["routes"].append(r)
                if info.get("boundaries"):
                    bounds = [x.strip() for x in re.split(r"[；;、|]", info["boundaries"]) if x.strip()]
                    for b in bounds:
                        if b not in opening_region["boundaries"]:
                            opening_region["boundaries"].append(b)
            elif scope == "starting_humanities":
                if key in starting_humanities:
                    starting_humanities[key] = summary
                for hk in tuple(starting_humanities):
                    if hk in info:
                        starting_humanities[hk] = info[hk]
            elif scope == "initial_cast":
                cname = info.get("character", key)
                if cname:
                    prev = initial_cast.get(cname, {})
                    initial_cast[cname] = {
                        "character": cname,
                        "role": info.get("role", prev.get("role") or summary),
                        "relation_to_protagonists": info.get(
                            "relation_to_protagonists",
                            prev.get("relation_to_protagonists") or "在开场区域产生交集",
                        ),
                        "desire": info.get("desire", prev.get("desire") or summary),
                        "knowledge_boundary": info.get(
                            "knowledge_boundary",
                            prev.get("knowledge_boundary") or "仅掌握自身处境与局部见闻",
                        ),
                    }
            elif scope == "reveal_plan":
                stage_name = info.get("stage", key or f"阶段{len(reveal_plan) + 1}")
                reveal_plan[stage_name] = {
                    "stage": stage_name,
                    "reveal": info.get("reveal", summary),
                    "setup": info.get("setup", summary),
                    "conceal": info.get("conceal", "远方深层成因暂不揭露"),
                    "consequence": info.get("consequence", summary),
                }
            elif scope == "local_constraint":
                local_constraints.append({
                    "id": ch.get("change_id", key),
                    "target_key": key,
                    "summary": summary,
                    "details": info,
                    "decision_id": did,
                })
                if summary and summary not in world_rules:
                    world_rules.append(summary)

    # Ensure protagonist seeds are reflected if any locked protagonist was only partially filled.
    for pname in locked_protagonists:
        seed_row = protagonist_seeds.get(pname, {})
        if pname not in protagonist_links and seed_row:
            protagonist_links[pname] = {
                "character": pname,
                "position": str(seed_row.get("skill") or "待定起点"),
                "resources": str(seed_row.get("skill") or "随身本领"),
                "lacks": str(seed_row.get("want") or "待解需求"),
                "obligation": str(seed_row.get("keep") or "不愿失去之物"),
            }
        if pname not in initial_cast and pname in protagonist_links:
            link_row = protagonist_links[pname]
            initial_cast[pname] = {
                "character": pname,
                "role": link_row["position"],
                "relation_to_protagonists": "主角本人",
                "desire": str(seed_row.get("want") or link_row["lacks"]),
                "knowledge_boundary": str(seed_row.get("belief") or "仅知自身经历与眼前公开处境"),
            }

    known_unknowns: list[str] = []
    expansion_triggers: list[str] = []
    structured_triggers: list[dict[str, Any]] = []
    for item in deferred_triggers:
        topic = str(item.get("question") or item.get("topic") or "").strip()
        cond = str(item.get("trigger_condition") or item.get("needed_for") or "").strip()
        tid = str(item.get("trigger_id") or item.get("question_id") or item.get("topic_id") or "").strip()
        if topic and topic not in known_unknowns:
            known_unknowns.append(topic)
        trigger_line = f"[{tid}] {cond} -> {topic}" if tid and cond else (cond or topic)
        if trigger_line and trigger_line not in expansion_triggers:
            expansion_triggers.append(trigger_line)
        structured_triggers.append({
            "trigger_id": tid or f"trig_{len(structured_triggers) + 1}",
            "question": topic,
            "trigger_condition": cond,
            "needed_for": str(item.get("needed_for", "")),
            "source_issue": str(item.get("source_issue", "")),
            "status": "open",
        })

    for gap in unresolved_gaps:
        q = str(gap.get("question", "")).strip()
        if q and q not in known_unknowns:
            known_unknowns.append(q)

    tags_out = []
    for raw_tag in brief_dict.get("tags", ()):
        t = dict(raw_tag)
        if t["id"] in tag_directions:
            t["direction"] = tag_directions[t["id"]]
        tags_out.append(t)

    overview_text = " ".join(world_overview_parts).strip()
    if not overview_text and world_foundation["ontology"]:
        overview_text = world_foundation["ontology"]

    resource_text = " ".join(resource_parts).strip()
    volumes_sorted = sorted(initial_volumes.values(), key=lambda v: int(v["start_chapter"]))

    assembled = {
        "schema_version": 4,
        "title": brief_dict["title"],
        "world_overview": overview_text,
        "world_rules": world_rules,
        "ending": final_goal,
        "final_goal": final_goal,
        "main_conflict": main_conflict,
        "world_foundation": world_foundation,
        "starting_humanities": starting_humanities,
        "world_conflicts": list(world_conflicts.values()),
        "initial_cast": list(initial_cast.values()),
        "reveal_plan": list(reveal_plan.values()),
        "world_axes": list(world_axes.values()),
        "core_mechanisms": list(core_mechanisms.values()),
        "resource_system": resource_text,
        "institutions": list(institutions.values()),
        "opening_region": opening_region,
        "protagonist_links": list(protagonist_links.values()),
        "known_unknowns": known_unknowns,
        "expansion_triggers": expansion_triggers,
        "structured_triggers": structured_triggers,
        "local_constraints": local_constraints,
        "unresolved_gaps": [dict(g) for g in unresolved_gaps],
        "decision_lineage": decision_lineage,
        "character_growth": list(character_growth.values()),
        "foreshadowing": foreshadowing,
        "themes": [t["category"] for t in tags_out],
        "tags": tags_out,
        "selected_route": {"route_id": "v4_incremental", "premise": overview_text[:240]} if overview_text else None,
        "proposed_assets": [],
        "author_rationale": "；".join(str(d.get("rationale", "")) for d in decisions_ordered if d.get("rationale"))[:500],
        "proposed_rules": [],
        "initial_volumes": volumes_sorted,
    }
    return normalize(deepcopy(assembled)), quarantined_locks


def assess_stage1_readiness(
    brief_dict: Mapping[str, Any] | None,
    foundation: Mapping[str, Any] | None,
    unresolved_gaps: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Stage-1 readiness check BEFORE chapter outlines exist.

    Checks structural presence of:
    1. Explainable normal daily life & anomaly (without relying on protagonists).
    2. Core mechanism boundaries (operation, limits, cost).
    3. Protagonist actionable starting conditions & distinct perspectives/resources.
    4. Routes from starting area to local conflict points.
    5. First-volume choice/purpose aligned with whole-book direction.
    Advisory diagnostics are returned as ``advisories`` and never act as literary score gates.
    """
    if not brief_dict:
        return {"ready": False, "stage": "pre_outline", "missing": ["brief"], "advisories": [], "checks": {}}
    if not foundation:
        return {"ready": False, "stage": "pre_outline", "missing": ["foundation"], "advisories": [], "checks": {}}

    missing: list[str] = []
    advisories: list[str] = []
    checks: dict[str, bool] = {}

    humanities = foundation.get("starting_humanities", {})
    opening = foundation.get("opening_region", {})
    wf = foundation.get("world_foundation", {})
    daily_ok = bool(
        str(humanities.get("daily_life", "")).strip()
        and str(humanities.get("economy", "")).strip()
        and str(opening.get("normal_life", "")).strip()
        and str(wf.get("ecology", "")).strip()
    )
    anomaly_ok = bool(
        str(humanities.get("local_conflict", "")).strip()
        and foundation.get("world_conflicts")
        and foundation.get("institutions")
    )
    checks["daily_and_anomaly"] = daily_ok and anomaly_ok
    if not checks["daily_and_anomaly"]:
        missing.append("daily_and_anomaly")

    mechs = foundation.get("core_mechanisms", ())
    mech_ok = bool(mechs) and all(
        all(str(m.get(k, "")).strip() for k in ("definition", "operation", "limits", "cost", "conflict"))
        for m in mechs if isinstance(m, Mapping)
    )
    checks["mechanism_boundaries"] = mech_ok and bool(foundation.get("world_rules"))
    if not checks["mechanism_boundaries"]:
        missing.append("mechanism_boundaries")

    protagonists = tuple(brief_dict.get("protagonists", ()))
    links = {
        str(row.get("character", "")): row
        for row in foundation.get("protagonist_links", ())
        if isinstance(row, Mapping)
    }
    cast_map = {
        str(row.get("character", "")): row
        for row in foundation.get("initial_cast", ())
        if isinstance(row, Mapping)
    }
    actors_covered = bool(protagonists) and all(
        p in links and str(links[p].get("resources", "")).strip() and str(links[p].get("position", "")).strip()
        for p in protagonists
    )
    distinct_conditions = True
    if len(protagonists) >= 2 and actors_covered:
        signatures = {
            (
                str(links[p].get("resources", "")).strip(),
                str(cast_map.get(p, {}).get("knowledge_boundary", "")).strip(),
            )
            for p in protagonists
        }
        distinct_conditions = len(signatures) >= 2
        if not distinct_conditions:
            advisories.append("双主角的资源或知情边界当前完全相同，建议补充各自不可替代的条件")
    checks["protagonist_conditions"] = actors_covered
    checks["protagonist_differentiation"] = distinct_conditions
    if not actors_covered:
        missing.append("protagonist_conditions")

    routes_ok = bool(
        str(opening.get("name", "")).strip()
        and opening.get("routes")
        and opening.get("boundaries")
        and str(opening.get("conflict", "")).strip()
    )
    checks["path_to_conflict"] = routes_ok
    if not routes_ok:
        missing.append("path_to_conflict")

    vols = foundation.get("initial_volumes", ())
    direction_ok = bool(
        vols
        and str(foundation.get("final_goal", "")).strip()
        and str(foundation.get("main_conflict", "")).strip()
        and foundation.get("reveal_plan")
    )
    checks["volume_and_book_direction"] = direction_ok
    if not direction_ok:
        missing.append("volume_and_book_direction")

    if unresolved_gaps:
        advisories.append(f"尚有 {len(unresolved_gaps)} 项预算外未决问题，已保留为可逆方案与待核缺口")

    return {
        "ready": not missing,
        "stage": "pre_outline",
        "missing": missing,
        "advisories": advisories,
        "checks": checks,
        "unresolved_gaps": list(unresolved_gaps),
    }


__all__ = [
    "BACKBONE_PHASES",
    "PHASE_ALLOWED_SCOPES",
    "Issue",
    "AuthorDecision",
    "compute_dedup_key",
    "build_initial_issues",
    "rank_blocking_questions",
    "select_upstream_context",
    "ask_audience_compat",
    "assemble_foundation_from_decisions",
    "assess_stage1_readiness",
]
