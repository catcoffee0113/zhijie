"""Adapter for the trained LitMind evidence extractor.

LitMind produces local candidates only. It has no database handle and cannot
commit facts. A coordinator or Qwen ledger binder must turn candidates into
Evidence/Change/Memory objects before KnowledgeBase validation.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from dataclasses import dataclass

from .contracts import (
    CandidateEvidence, ChapterPlan, EvidenceSpan, GuardConflict, GuardReport,
    WriterContext,
)


_BREAK = re.compile(r"(?<=[。！？!?；;])")


@dataclass(frozen=True)
class WorldExtraction:
    """Transparent LitMind output for the canonical world interface.

    The current trained heads produce token-level event candidates. They are
    deliberately exposed as candidates here, instead of being mislabeled as
    a complete chapter-level causal graph. Binder/WorldEngine must still
    confirm any state update.
    """
    candidates: tuple[CandidateEvidence, ...]
    macro_events: tuple[Mapping[str, Any], ...]
    state_updates: tuple[Mapping[str, Any], ...] = ()
    rules: tuple[str, ...] = ()
    neural_status: str = "token_event_candidates"

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidates": [item.to_dict() for item in self.candidates],
            "macro_events": [dict(item) for item in self.macro_events],
            "state_updates": [dict(item) for item in self.state_updates],
            "rules": list(self.rules), "neural_status": self.neural_status,
        }


class LightLitMind:
    """Load only the MAC encoder and the two trained LitMind heads.

    ``models.Minds`` also loads historical Muse, planner, reader and author
    networks. The production extractor does not need those networks and must
    coexist with the Qwen server on an 8 GB GPU.
    """

    def __init__(self):
        from model89 import load, encode, torch, nn
        from full139 import Unified
        from refine136 import Extract

        self.torch = torch
        self.nn = nn
        self.encode = encode
        self.mac, self.vocab = load("mac")
        root = Path(__file__).resolve().parents[2]
        lit = torch.load(root / "storage/polish-139/litmind139.pt",
                         map_location="cuda", weights_only=True)
        ext = torch.load(root / "storage/polish-136/extract.pt",
                         map_location="cuda", weights_only=True)
        self.lit = Unified().cuda().eval().requires_grad_(False)
        self.lit.load_state_dict(lit["state"], strict=True)
        self.extract = Extract().cuda().eval().requires_grad_(False)
        self.extract.load_state_dict(ext["state"], strict=True)

    def inspect(self, texts):
        torch = self.torch
        nn = self.nn
        with torch.no_grad():
            hidden = [v[1:-1] for v in self.encode(
                self.mac, self.vocab, [dict(s=s) for s in texts])]
            lens = torch.tensor([len(s) for s in texts], device="cuda")
            x = nn.utils.rnn.pad_sequence(hidden, batch_first=True)
            mask = torch.arange(x.size(1), device="cuda")[None, :] < lens[:, None]
            action, card, time, event, _ = self.lit(
                x, lens, x.new_zeros(len(x), 4).float())
            action, card, time = [u.softmax(1) for u in (action, card, time)]
            conf = action.amax(1) * card.amax(1) * time.amax(1)
            peak, labels = self.extract(x, mask).softmax(-1).max(-1)
            labels = labels.masked_fill(peak < .85, 0).tolist()
            rows = []
            for text, y, a, c, t, score, ev, length in zip(
                    texts, labels, action, card, time, conf.tolist(),
                    event.sigmoid().tolist(), lens.tolist(), strict=True):
                mark = [int(v >= .5) for v in ev[:length]]
                spans = []
                begin = None
                for i, value in enumerate(mark + [0]):
                    if value and begin is None:
                        begin = i
                    if not value and begin is not None:
                        spans.append((begin, i))
                        begin = None
                rows.append(dict(
                    action=int(a.argmax().item()), kind=int(c.argmax().item()),
                    time_code=int(t.argmax().item()), score=float(score),
                    spans=spans, mentions=(),
                ))
            return None, rows

    def close(self):
        for name in ("extract", "lit", "mac"):
            if hasattr(self, name):
                setattr(self, name, None)
        import gc
        gc.collect()
        if self.torch.cuda.is_available():
            self.torch.cuda.empty_cache()


def _windows(text: str, limit: int = 510) -> Iterable[tuple[int, str]]:
    if not isinstance(text, str):
        raise TypeError("draft")
    if limit < 32:
        raise ValueError("window_limit")
    start = 0
    for raw in _BREAK.split(text):
        if not raw:
            continue
        cursor = 0
        while cursor < len(raw):
            part = raw[cursor:cursor + limit]
            yield start + cursor, part
            cursor += len(part)
        start += len(raw)


class LitMindService:
    """Three narrow services around the existing ``Minds.inspect`` model."""

    def __init__(self, model: Any | None = None, *, window: int = 510,
                 min_confidence: float = 0.5,
                 max_candidates: int = 32,
                 hard_checker: Callable[[ChapterPlan, WriterContext],
                                        Iterable[GuardConflict]] | None = None):
        self._model = model
        self.window = window
        self.min_confidence = float(min_confidence)
        self.max_candidates = int(max_candidates)
        self.hard_checker = hard_checker

    def _load(self):
        if self._model is None:
            self._model = LightLitMind()
        return self._model

    def close(self):
        """Release the optional CUDA-backed LitMind checkpoint."""
        model = self._model
        self._model = None
        if model is not None:
            try:
                import gc
                import torch
                del model
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except ImportError:
                pass

    def preflight(self, plan: ChapterPlan, context: WriterContext) -> GuardReport:
        if not isinstance(plan, ChapterPlan):
            raise TypeError("plan")
        if not isinstance(context, WriterContext):
            raise TypeError("context")
        conflicts = tuple(self.hard_checker(plan, context)) if self.hard_checker else ()
        warnings = []
        if len(plan.beats) > 6:
            warnings.append(GuardConflict(
                "many_beats", "章级目标较多，可能导致正文压缩", "warning"))
        return GuardReport(not conflicts, conflicts, tuple(warnings))

    def postflight(self, draft: str, context: WriterContext) -> tuple[CandidateEvidence, ...]:
        if not isinstance(context, WriterContext):
            raise TypeError("context")
        if not isinstance(draft, str) or not draft.strip():
            raise ValueError("draft")
        model = self._load()
        output: list[CandidateEvidence] = []
        for offset, segment in _windows(draft, self.window):
            _, rows = model.inspect([segment])
            if not rows:
                continue
            row = rows[0]
            score = float(row.get("score", 0.0))
            if score < self.min_confidence:
                continue
            spans = row.get("spans") or ()
            if not spans:
                continue
            for start, end in spans:
                if type(start) is not int or type(end) is not int:
                    continue
                start, end = max(0, start), min(len(segment), end)
                if end <= start:
                    continue
                quote = segment[start:end]
                try:
                    evidence = EvidenceSpan(offset + start, offset + end, quote)
                    output.append(CandidateEvidence(
                        evidence,
                        str(row.get("action", "unknown")),
                        str(row.get("kind", row.get("card_kind", "unknown"))),
                        str(row.get("time_code", "unknown")),
                        tuple(str(x) for x in row.get("mentions", ())),
                        score,
                    ))
                except (TypeError, ValueError):
                    continue
        # The neural event head may mark several adjacent spans for one event.
        # Keep the strongest bounded set for the semantic binder. The full
        # chapter remains available to EvidenceSpan verification.
        unique = {}
        for candidate in output:
            key = (candidate.span.start, candidate.span.end, candidate.span.quote)
            old = unique.get(key)
            if old is None or candidate.confidence > old.confidence:
                unique[key] = candidate
        ordered = sorted(unique.values(),
                         key=lambda item: (-item.confidence, item.span.start))
        return tuple(sorted(ordered[:self.max_candidates],
                            key=lambda item: item.span.start))

    def extract_world(self, draft: str, context: WriterContext) -> WorldExtraction:
        """Expose the neural event head through the world-engine boundary.

        This method does not invent causal facts. It groups evidence-backed
        candidates by sentence and marks the result as token-level until a
        dedicated macro-event head is trained and loaded.
        """
        candidates = self.postflight(draft, context)
        events = tuple({
            "quote": item.span.quote,
            "start": item.span.start,
            "end": item.span.end,
            "action": item.action,
            "card_kind": item.card_kind,
            "time_code": item.time_code,
            "confidence": item.confidence,
        } for item in candidates)
        return WorldExtraction(candidates, events)

    def compile_context(self, context: WriterContext) -> WriterContext:
        """Validate and return the immutable compiled context.

        State compilation itself lives in ``production.context``. Keeping this
        method here makes LitMind's production interface explicit without
        giving the neural model write access to the database.
        """
        if not isinstance(context, WriterContext):
            raise TypeError("context")
        return context

