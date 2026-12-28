"""Offline approximation of Zhijie's style-control protocol.

This module deliberately models the public protocol rather than pretending to
be the private llama.cpp runtime. It keeps the state transitions deterministic
so readers can inspect budgets, motif cooling, gate decisions and DPO-record
eligibility without a model, GPU, network or private text.
"""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import asdict, dataclass, field
import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping


CATALOG: dict[str, dict[str, float]] = {
    "仿佛": {"budget": 2, "eta": 0.18, "init": 0.0, "floor": 0.0},
    "似乎": {"budget": 2, "eta": 0.14, "init": 0.0, "floor": 0.0},
    "不是而是": {"budget": 1, "eta": 0.20, "init": 0.0, "floor": 0.0},
    "顿了顿": {"budget": 1, "eta": 0.16, "init": 0.0, "floor": 0.0},
    "破折号": {"budget": 3, "eta": 0.08, "init": 0.0, "floor": 0.0},
    "喉结": {"budget": 1, "eta": 0.12, "init": 0.0, "floor": 0.0},
}

TERM_PATTERNS = {
    "仿佛": r"仿佛",
    "似乎": r"似乎",
    "不是而是": r"不是[^。！？\n]{0,36}而是",
    "顿了顿": r"顿了顿",
    "破折号": r"——",
    "喉结": r"喉结",
}


def _count(text: str, pattern: str) -> int:
    return len(re.findall(pattern, text))


def _words(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", text))


def _dialogue_ratio(text: str) -> float:
    quoted = sum(len(x) for x in re.findall(r"[“「『\"].{0,500}?[”」』\"]", text))
    return round(quoted / max(1, _words(text)), 4)


def extract_motifs(text: str, *, limit: int = 8) -> list[str]:
    tokens = re.findall(r"[\u4e00-\u9fff]{2,6}", text)
    stop = {"然后", "因为", "他们", "我们", "自己", "只是", "已经", "这个", "那个", "什么", "一种"}
    counts = Counter(token for token in tokens if token not in stop)
    return [token for token, _ in counts.most_common(limit)]


def score_chapter(text: str) -> dict[str, Any]:
    counts = {name: _count(text, pattern) for name, pattern in TERM_PATTERNS.items()}
    simile = counts["仿佛"] + counts["似乎"] + _count(text, r"像是|宛如|如同|似的")
    not_but = counts["不是而是"]
    paragraphs = [p for p in re.split(r"\n\s*\n+", text) if p.strip()]
    repeated_paragraphs = sum(v - 1 for v in Counter(p.strip() for p in paragraphs).values() if v > 1)
    length = _words(text)
    # This is an internal, bounded diagnostic score. It is not an AI detector.
    penalty = 0.35 * simile + 0.65 * not_but + 0.25 * counts["顿了顿"] + 0.12 * counts["破折号"]
    human_score = round(max(0.0, min(12.0, 11.6 - penalty - 0.45 * repeated_paragraphs)), 3)
    return {
        "word_count": length,
        "dialogue_ratio": _dialogue_ratio(text),
        "counts": counts,
        "simile_count": simile,
        "not_but_count": not_but,
        "repeated_paragraphs": repeated_paragraphs,
        "motifs": extract_motifs(text),
        "human_score": human_score,
    }


@dataclass
class StyleState:
    chapter: int = 0
    # Weights use the production convention. Zero is neutral and values become
    # more negative as a phrase exceeds its budget.
    weights: dict[str, float] = field(default_factory=lambda: {k: float(v["init"]) for k, v in CATALOG.items()})
    motif_window: list[list[str]] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    dynamic_phrases: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "StyleState":
        state = cls()
        state.chapter = int(data.get("chapter", 0))
        state.weights.update({str(k): float(v) for k, v in dict(data.get("weights", {})).items()})
        state.motif_window = [list(map(str, row)) for row in data.get("motif_window", [])][-12:]
        state.history = list(data.get("history", []))[-60:]
        state.dynamic_phrases = {str(k): float(v) for k, v in dict(data.get("dynamic_phrases", {})).items()}
        return state


def update_state(state: StyleState, text: str, *, chapter: int | None = None) -> dict[str, Any]:
    metrics = score_chapter(text)
    next_chapter = int(chapter if chapter is not None else state.chapter + 1)
    counts = metrics["counts"]
    deltas: dict[str, float] = {}
    for term, spec in CATALOG.items():
        over = max(0, int(counts.get(term, 0)) - int(spec["budget"]))
        old = float(state.weights.get(term, spec["init"]))
        if over:
            new = max(-4.5, old - float(spec["eta"]) * over)
        else:
            new = min(float(spec["floor"]), old * 0.92)
        state.weights[term] = round(new, 6)
        deltas[term] = round(new - old, 6)
    for phrase, weight in list(state.dynamic_phrases.items()):
        state.dynamic_phrases[phrase] = round(weight * 0.8, 6)
        if state.dynamic_phrases[phrase] < 0.01:
            del state.dynamic_phrases[phrase]
    # The production code decays pre-existing dynamic phrases. It does not
    # silently discover and add arbitrary phrases to that map.
    state.chapter = next_chapter
    state.motif_window = (state.motif_window + [metrics["motifs"]])[-12:]
    record = {
        "chapter": next_chapter,
        "metrics": metrics,
        "weight_deltas": deltas,
        "motif_window_size": len(state.motif_window),
        "dpo_eligible": bool(metrics["word_count"] >= 2000 and metrics["human_score"] >= 10.5),
    }
    state.history = (state.history + [record])[-60:]
    return record


def overused_motifs(state: StyleState, *, protected: Iterable[str] = (), min_chapters: int = 4) -> dict[str, float]:
    """Return deterministic cross-chapter motif cooling from a recent window."""
    rows = state.motif_window[-8:]
    if len(rows) < min_chapters:
        return {}
    protected_set = {str(x) for x in protected}
    frequency = Counter(motif for row in rows for motif in row)
    result: dict[str, float] = {}
    for motif, count in frequency.items():
        if motif in protected_set:
            continue
        if count >= 6:
            result[motif] = -2.2
        elif count == 5:
            result[motif] = -1.7
        elif count == 4:
            result[motif] = -1.2
    return result


def make_bias_map(state: StyleState, *, token_map: Mapping[str, int], protected: Iterable[str] = (), motifs: Iterable[str] = (), retired: Iterable[str] = ()):
    protected_set = {str(x) for x in protected}
    motif_set = {str(x) for x in motifs}
    retired_set = {str(x) for x in retired}
    values: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}
    for term, token_id in token_map.items():
        if term in protected_set:
            values[str(token_id)] = 0.0
            reasons[term] = ["protected"]
            continue
        amount = float(state.weights.get(term, 0.0))
        why: list[str] = []
        if term in motif_set:
            amount -= 0.25
            why.append("motif_cooldown")
        if term in retired_set:
            amount -= 0.5
            why.append("retired_term")
        if amount:
            values[str(token_id)] = round(max(-10.0, amount), 6)
            reasons[term] = why or ["online_penalty"]
    return {"token_bias": values, "reasons": reasons, "protected": sorted(protected_set)}


def gate_check(original: str, candidate: str, *, protected_literals: Iterable[str] = (), names: Iterable[str] = ()) -> dict[str, Any]:
    violations: list[str] = []
    original_literals = list(map(str, protected_literals)) + list(map(str, names))
    for literal in original_literals:
        if literal and literal in original and literal not in candidate:
            violations.append(f"missing_literal:{literal}")
    old_numbers = re.findall(r"\d+(?:\.\d+)?", original)
    new_numbers = re.findall(r"\d+(?:\.\d+)?", candidate)
    if Counter(old_numbers) != Counter(new_numbers):
        violations.append("number_changed")
    old_quotes = re.findall(r"[“「『\"].{0,500}?[”」』\"]", original)
    new_quotes = re.findall(r"[“「『\"].{0,500}?[”」』\"]", candidate)
    if len(old_quotes) != len(new_quotes):
        violations.append("dialogue_count_changed")
    if len(candidate) < max(1, int(len(original) * 0.65)) or len(candidate) > max(1, int(len(original) * 1.45)):
        violations.append("length_ratio_out_of_range")
    if candidate.count("——") > original.count("——") + 1:
        violations.append("new_em_dash_over_budget")
    if candidate.count(";") > original.count(";") + 1:
        violations.append("new_semicolon_over_budget")
    if re.search(r"```|^\s*#+\s|作为模型|以下是改写", candidate, re.M):
        violations.append("meta_or_markdown_leak")
    if re.search(r"cyberpunk|cyborg|markdown|API key", candidate, re.I):
        violations.append("modern_or_cross_world_leak")
    return {
        "ok": not violations,
        "violations": violations,
        "length_ratio": round(len(candidate) / max(1, len(original)), 4),
        "dialogue_count_original": len(old_quotes),
        "dialogue_count_candidate": len(new_quotes),
        "protected_literals_checked": original_literals,
    }


def record_dpo(path: str | Path, *, chapter: int, chosen: str, rejected: str, reason: str = "gate_accepted_high_score") -> dict[str, Any]:
    chosen_metrics = score_chapter(chosen)
    payload = {
        "chapter": int(chapter),
        "kind": "style_preference",
        "reason": reason,
        "metrics": {"chosen": chosen_metrics, "rejected": score_chapter(rejected)},
        "chosen": chosen,
        "rejected": rejected,
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    return payload


def load_text(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")


def save_json(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
