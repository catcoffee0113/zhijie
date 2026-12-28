"""Sequential original-text initialization for the production architecture.

The reader packet is an unverified compression. BinderMind turns only
evidence-backed claims into entries, and UnifiedWorldInterface performs the
WorldEngine trial before KnowledgeBase is allowed to seal the chapter.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..knowledge197 import KnowledgeBase
from ..world196 import WorldEngine
from ..world_interface import UnifiedWorldInterface
from .context import compile_writer_context
from .contracts import LedgerProposal
from .qwen import QwenProductionClient
from .state import snapshot_from_kb


@dataclass(frozen=True)
class SourceInitializationResult:
    book: str
    branch: str
    chapters_read: int
    final_head: int
    packets: tuple[Mapping[str, Any], ...]
    role_trace: tuple[Mapping[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "book": self.book,
            "branch": self.branch,
            "chapters_read": self.chapters_read,
            "final_head": self.final_head,
            "packets": [dict(item) for item in self.packets],
            "role_trace": [dict(item) for item in self.role_trace],
        }


def _plain(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def initialize_source(*, kb: KnowledgeBase, branch: str,
                      chapters: Iterable[tuple[int, str]], roles,
                      output_path: str | Path | None = None,
                      prefix: str = "source-init") -> SourceInitializationResult:
    """Read and seal a chapter sequence in strict chronological order.

    ``chapters`` contains ``(chapter_number, complete_source_text)`` pairs.
    Existing sealed chapters are skipped, while the first new chapter must be
    exactly ``KnowledgeBase.head(branch) + 1``. Reader compression is stored
    as an audit packet and never becomes a fact without Binder evidence.
    """
    if not isinstance(kb, KnowledgeBase):
        raise TypeError("knowledge_base")
    if not isinstance(branch, str) or not branch.strip():
        raise ValueError("branch")
    client = QwenProductionClient(roles, prefix=prefix)
    world = UnifiedWorldInterface(
        kb, branch=branch, litmind=None, engine=WorldEngine(kb.book))
    packets: list[Mapping[str, Any]] = []
    prior_observation: Mapping[str, Any] = {}
    target = Path(output_path) if output_path is not None else kb.path.with_suffix(
        ".reader_packets.jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)

    with target.open("a", encoding="utf-8") as handle:
        for chapter, source_text in chapters:
            if type(chapter) is not int or chapter < 1:
                raise ValueError("chapter")
            if not isinstance(source_text, str) or not source_text.strip():
                raise ValueError("source_text")
            head = kb.head(branch)
            if chapter <= head:
                continue
            if chapter != head + 1:
                raise ValueError("chapter_gap")
            snapshot = snapshot_from_kb(
                kb, branch=branch, chapter=head, version=head)
            recent = str(prior_observation.get("summary", ""))
            context = compile_writer_context(
                snapshot, chapter=chapter,
                task="顺序阅读原文并初始化世界账本。只保留影响后文的宏观状态。",
                recent_text=recent,
                hard_rules=("ReaderMind输出是观察，只有Binder证据可以提交事实。",),
            )
            observation = client.read_source(
                source_text, prior=prior_observation,
                request_id=f"{prefix}.c{chapter}.reader")
            # BinderMind gets the complete current chapter and the canonical
            # state. It may introduce entities in this same atomic chapter.
            proposal = client.bind(source_text, context, ())
            if not isinstance(proposal, LedgerProposal):
                raise TypeError("source_binder_contract")
            if proposal.hard_conflicts:
                raise ValueError("source_binder_hard_conflict")
            story_base = kb.story_head(branch)
            submission = world.prepare(
                chapter=chapter, draft=source_text, claims=proposal.claims,
                snapshot=snapshot, story_base=story_base)
            version = world.commit(
                chapter=chapter, draft=source_text,
                submission=submission, expected=head)
            packet = {
                "chapter": chapter,
                "version": version,
                "source_chars": len(source_text),
                "reader_observation": observation,
                "binder": proposal.to_dict(),
                "world_validation": dict(submission.validation),
            }
            handle.write(json.dumps(_plain(packet), ensure_ascii=False) + "\n")
            handle.flush()
            packets.append(packet)
            prior_observation = observation
    return SourceInitializationResult(
        book=kb.book, branch=branch, chapters_read=len(packets),
        final_head=kb.head(branch), packets=tuple(packets),
        role_trace=tuple({"role": x["role"], "request_id": x["request_id"]}
                         for x in client.role_trace))


__all__ = ["SourceInitializationResult", "initialize_source"]
