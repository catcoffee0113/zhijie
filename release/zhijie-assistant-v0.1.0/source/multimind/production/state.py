"""Canonical KnowledgeBase state access for the production pipeline.

This module is intentionally small. It is the only place where production
code converts a KnowledgeBase view into a detached state snapshot. Legacy
state dictionaries are not accepted here because silent fallback caused event
cards and timelines to disappear from writer prompts.
"""
from __future__ import annotations

from typing import Any, Mapping

from ..knowledge197 import KnowledgeBase
from .contracts import CanonicalStateSnapshot


MAX_STORY = 2**63 - 1


def _empty(branch: str, head: int) -> CanonicalStateSnapshot:
    return CanonicalStateSnapshot(branch, head, {}, (), (), ())


def snapshot_from_kb(kb: KnowledgeBase, *, branch: str, chapter: int,
                    story: int = MAX_STORY, version: int | None = None
                    ) -> CanonicalStateSnapshot:
    """Return the single detached world projection used by production.

    ``chapter`` is the last sealed chapter visible to the caller. A zero head
    is a valid empty branch and returns an empty snapshot. The function never
    accepts an old hand-written state packet.
    """
    if not isinstance(kb, KnowledgeBase):
        raise TypeError("knowledge_base")
    if not isinstance(branch, str) or not branch.strip():
        raise ValueError("branch")
    if type(chapter) is not int or chapter < 0:
        raise ValueError("chapter")
    head = kb.head(branch)
    if version is None:
        version = head
    if type(version) is not int or version < 0 or version > head:
        raise ValueError("version")
    if version == 0 or chapter == 0:
        if kb.has_opening():
            packet = kb.view(chapter=0, story=story, role="world", branch=branch, version=version).packet()
            return CanonicalStateSnapshot.from_packet(packet, branch=branch, head=version)
        return _empty(branch, version)
    visible_chapter = min(chapter, version)
    packet = kb.view(chapter=visible_chapter, story=story, role="world",
                     branch=branch, version=version).packet()
    return CanonicalStateSnapshot.from_packet(packet, branch=branch, head=version)


def snapshot_from_view_packet(packet: Mapping[str, Any], *, branch: str,
                              head: int) -> CanonicalStateSnapshot:
    """Strict adapter for an already obtained ``View.packet()`` result."""
    return CanonicalStateSnapshot.from_packet(packet, branch=branch, head=head)


def fork_for_run(kb: KnowledgeBase, name: str, *, parent: str = KnowledgeBase.MAIN,
                 version: int | None = None) -> str:
    """Create a production branch and return its name."""
    kb.fork(name, parent=parent, version=version)
    return name
