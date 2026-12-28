"""Qwen-backed LitMind semantic front end.

This adapter keeps the production ``LitMindService`` contract while replacing
the local neural candidate model with a structured Qwen call. Qwen proposes
observations and conflicts. It never receives a KnowledgeBase handle, and its
output remains subject to evidence binding, Sandbox simulation and
WorldEngine validation.
"""
from __future__ import annotations

import json
from typing import Any, Mapping

from .contracts import (
    CandidateEvidence, ChapterPlan, EvidenceSpan, GuardConflict, GuardReport,
    WriterContext,
)
from .litmind import LitMindService, WorldExtraction
from .context import execution_plan_view, prompt_context
from .reading_support import closing_observation, locate


_PREFLIGHT_SCHEMA = {
    "type": "object",
    "properties": {
        "hard_conflicts": {"type": "array", "items": {"type": "string"}},
        "warnings": {"type": "array", "items": {"type": "string"}},
        "repairs": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["hard_conflicts", "warnings", "repairs"],
    "additionalProperties": False,
}

_POSTFLIGHT_SCHEMA = {
    "type": "object",
    "properties": {
        "events": {"type": "array", "maxItems": 5, "items": {
            "type": "object",
            "properties": {
                "quote": {"type": "string", "maxLength": 70},
                "action": {"type": "string", "maxLength": 90},
                "card_kind": {"type": "string"},
                "time_code": {"type": "string"},
                "mentions": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["quote", "action", "card_kind",
                         "time_code", "confidence"],
            "additionalProperties": False,
        }},
    },
    "required": ["events"],
    "additionalProperties": False,
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class QwenWorldReasoner(LitMindService):
    """Use a Qwen role as LitMind's semantic front end.

    The class is a ``LitMindService`` subclass so it can be injected into the
    existing Coordinator without changing its write boundary. It deliberately
    uses the ``verifier`` role, keeping AuthorMind and WorldReasoner as
    separate calls even when they share Qwen weights.
    """

    def __init__(self, roles, *, prefix: str = "litmind-qwen",
                 min_confidence: float = 0.5, max_candidates: int = 32,
                 output_limit: int = 3200):
        if not hasattr(roles, "ask") and not hasattr(roles, "_ask"):
            raise TypeError("roles")
        # A non-null sentinel prevents the inherited service from loading a
        # local CUDA model if a caller accidentally invokes an unoverridden
        # method.
        super().__init__(model=object(), min_confidence=min_confidence,
                         max_candidates=max_candidates)
        self.roles = roles
        self.prefix = str(prefix)
        self.output_limit = int(output_limit)
        self._counter = 0

    def _id(self, suffix: str) -> str:
        self._counter += 1
        return f"{self.prefix}.{self._counter}.{suffix}"

    def _ask(self, request_id: str, prompt: str, schema: Mapping[str, Any]):
        ask = getattr(self.roles, "ask", None) or getattr(self.roles, "_ask")
        try:
            raw = ask("verifier", request_id, prompt, schema, self.output_limit)
        except ValueError as exc:
            first_error = str(exc)
            if first_error not in {"incomplete_response", "overflow_or_incomplete"}:
                raise
            try:
                raw = ask("verifier", request_id + ".retry",
                          prompt + "\nReturn complete valid JSON now. Do not explain.",
                          schema, self.output_limit)
            except ValueError as retry_exc:
                # Postflight is an observational aid. If a long chapter makes
                # the verifier hit its JSON budget twice, preserve the prose
                # and let the deterministic Binder commit zero evidence-backed
                # claims. Preflight remains strict because it guards the plan.
                if (request_id.endswith(".postflight") and
                    str(retry_exc) in {"incomplete_response", "overflow_or_incomplete"}):
                    return {"events": []}
                raise
        if not isinstance(raw, Mapping):
            raise TypeError("qwen_world_reasoner_response")
        return raw

    @staticmethod
    def _conflicts(values, code: str, severity: str):
        if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple)):
            raise TypeError("qwen_conflicts")
        result = []
        for i, value in enumerate(values):
            if isinstance(value, Mapping):
                message = value.get("message", value.get("description", value.get("text", "")))
                kind = value.get("type", value.get("code", ""))
                if kind:
                    message = f"[{kind}] {message}"
                level = str(value.get("severity", severity)).lower()
            else:
                message, level = str(value), severity
            if not str(message).strip() or level in {"none", "info", "ignore"}:
                continue
            if level in {"critical", "high", "hard", "error"}:
                level = "hard"
            elif level in {"low", "medium", "warning", "warn"}:
                level = "warning"
            else:
                level = severity
            result.append(GuardConflict(f"{code}_{i}", str(message), level))
        return tuple(result)

    def preflight(self, plan: ChapterPlan, context: WriterContext) -> GuardReport:
        if not isinstance(plan, ChapterPlan):
            raise TypeError("plan")
        if not isinstance(context, WriterContext):
            raise TypeError("context")
        prompt = (
            "你是LitMind世界状态核验器，不是作者。只检查章纲是否违反已确认的"
            "人物、物品、地点、关系、时间轴和世界规则。不要提出新剧情，不要改写章纲。"
            "只输出JSON。hard_conflicts只填写硬冲突，普通文笔和创意偏好放warnings。\n"
            "章纲：" + _json(execution_plan_view(plan)) + "\n当前世界：" + _json(
                prompt_context(context, role="litmind"))
        )
        raw = self._ask(self._id("preflight"), prompt, _PREFLIGHT_SCHEMA)
        classified = self._conflicts(raw.get("hard_conflicts", ()), "qwen_world_hard", "hard")
        # A long-form chapter may introduce a new named person, item or
        # place. Compatible Qwen endpoints often call that an "identity
        # conflict" because it is absent from the current snapshot. It is a
        # warning until the chapter binder supplies direct evidence and the
        # deterministic ledger decides whether the new card or alias is valid.
        def declarable_identity(item: GuardConflict) -> bool:
            text = item.message
            markers = ("\u672a\u6ce8\u518c\u5b9e\u4f53", "\u65b0\u5f15\u5165\u4eba\u7269",
                       "\u540d\u79f0\u4e0d\u4e00\u81f4", "\u522b\u540d", "\u672a\u5217\u51fa",
                       "\u6ca1\u6709\u8be5", "\u8eab\u4efd\u51b2\u7a81\u98ce\u9669", "\u9700\u8865\u5145",
                       "character_identity_mismatch", "character_identity_contradiction",
                       "missing_entity_definition", "missing_entity_reference",
                       "unknown_entity", "new_entity", "timeline_continuity_break",
                       "location_contradiction", "entity_identity_confusion",
                       "character_knowledge_violation", "character_identity_conflict",
                       "timeline_logic_error",
                       # ActorMind is a proposal layer. A provider can describe
                       # the same person under a formal name and a nickname, or
                       # accidentally invert the listener/speaker perspective.
                       # Those packets are repaired before writing and must not
                       # veto an entire chapter before any正文 exists.
                       "视角混乱", "自指", "actor_advice", "ActorMind")
            return any(marker in text for marker in markers)
        objective_markers = ("身份", "时间线", "时间倒退", "物品归属", "世界规则",
                             "规则破坏", "知情越权", "越权", "已死亡", "年龄不符",
                             "地点矛盾", "归属矛盾", "不存在", "timeline", "ownership",
                             "identity contradiction", "knowledge violation")
        # A Qwen verifier can call emotional or relationship choices a hard
        # conflict. Those are literary developments. Only objective continuity
        # violations remain hard here. The final WorldEngine still validates
        # evidence-bound claims after the chapter exists.
        hard = tuple(item for item in classified
                     if item.severity == "hard" and not declarable_identity(item)
                     and any(marker in item.message for marker in objective_markers))
        downgraded = tuple(
            item if item.severity == "warning" else GuardConflict(
                item.code, item.message, "warning", item.evidence)
            for item in classified if item.severity == "warning"
            or declarable_identity(item)
            or (item.severity == "hard" and not any(marker in item.message for marker in objective_markers)))
        warnings = downgraded + self._conflicts(
            raw.get("warnings", ()), "qwen_world_warning", "warning")
        repairs = raw.get("repairs", ())
        if isinstance(repairs, (str, bytes)) or not isinstance(repairs, (list, tuple)):
            raise TypeError("qwen_repairs")
        return GuardReport(not hard, hard, warnings, tuple(str(x) for x in repairs))

    def postflight(self, draft: str, context: WriterContext) -> tuple[CandidateEvidence, ...]:
        if not isinstance(draft, str) or not draft.strip():
            raise ValueError("draft")
        if not isinstance(context, WriterContext):
            raise TypeError("context")
        prompt = (
            "你是LitMind世界账本观察器，不是作者。阅读完整正文，只标记确实发生且"
            "可能影响人物、关系、重要物品、地点、时间轴或世界规则的事件。普通动作和"
            "修辞不要标记。从结局往前找最多四个实际后果，优先决定、重要线索、处境改变。"
            "quote逐字摘取正文内唯一的连续短句（含主语，10至40字），程序会定位。"
            "action写清谁做了什么和直接后果，confidence从0至1。不根据计划补全。不要写"
            "未来剧情，不要输出正文。先提取以下章末处境的关键变化，随后检查全文开头和中段。"
            "\n末段定位（与正文末段相同）：" + closing_observation(draft, 420) +
            "\n已知实体（仅作姓名对照）：" + _json([
                [x.get("id"), x.get("label")] for x in context.known_entities
                if x.get("label") and x["label"] in draft][:24]) +
            "\n完整正文：" + draft
        )
        raw = self._ask(self._id("postflight"), prompt, _POSTFLIGHT_SCHEMA)
        rows = raw.get("events", ())
        if isinstance(rows, (str, bytes)) or not isinstance(rows, (list, tuple)):
            raise TypeError("qwen_events")
        candidates = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            try:
                evidence = locate(draft, row)
                if evidence is None:
                    continue
                score = float(row.get("confidence", 0.0))
                if score < self.min_confidence:
                    continue
                candidates.append(CandidateEvidence(
                    evidence, str(row["action"]), str(row["card_kind"]),
                    str(row["time_code"]), tuple(str(x) for x in row.get("mentions", ())),
                    score))
            except (KeyError, TypeError, ValueError):
                continue
        candidates.sort(key=lambda item: (-item.confidence, item.span.start))
        unique = {(x.span.start, x.span.end, x.span.quote): x for x in candidates}
        return tuple(sorted(tuple(unique.values())[:self.max_candidates],
                            key=lambda item: item.span.start))

    def extract_world(self, draft: str, context: WriterContext) -> WorldExtraction:
        candidates = self.postflight(draft, context)
        return WorldExtraction(
            candidates,
            tuple({"quote": item.span.quote, "start": item.span.start,
                   "end": item.span.end, "action": item.action,
                   "card_kind": item.card_kind, "time_code": item.time_code,
                   "confidence": item.confidence} for item in candidates),
            neural_status="qwen_world_reasoner")


__all__ = ["QwenWorldReasoner"]
