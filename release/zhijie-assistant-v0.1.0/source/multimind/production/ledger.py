"""Turn evidence-bound ledger claims into validated timeline entries."""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from ..timeline197 import Change, Entry, Memory
from ..world196 import Evidence
from .contracts import LedgerClaim


def build_entries(*, book: str, chapter: int, draft: str,
                  claims: Iterable[LedgerClaim], story_base: int = 0,
                  origin: str = "production.review") -> tuple[Entry, ...]:
    """Build entries without touching a KnowledgeBase.

    Every claim must cite an exact span in ``draft``. The KnowledgeBase remains
    responsible for entity, audience, chronology and transition validation.
    """
    if not isinstance(draft, str) or not draft.strip():
        raise ValueError("draft")
    if type(chapter) is not int or chapter < 1:
        raise ValueError("chapter")
    if type(story_base) is not int or story_base < 0:
        raise ValueError("story_base")
    grouped: dict[tuple[int, int, str], list[LedgerClaim]] = defaultdict(list)
    for claim in claims:
        if not isinstance(claim, LedgerClaim):
            raise TypeError("claim")
        claim.evidence.verify(draft)
        # Creative proposals and unresolved hypotheses are intentionally
        # quarantined. They can remain in the model's proposal/audit output,
        # but only evidence-backed facts may mutate the world ledger.
        if claim.epistemic != "fact" or claim.materiality == "ordinary":
            continue
        grouped[(claim.evidence.start, claim.evidence.end, claim.evidence.quote)].append(claim)
    entries: list[Entry] = []
    for (start, _, quote), group in sorted(grouped.items()):
        evidence = Evidence.from_text(book, chapter, start, quote, draft)
        changes = []
        memories = []
        for claim in group:
            # A witnessed belief is evidence of cognition, not of its content.
            if not claim.memory_only and (not claim.memory_observer or claim.memory_mode == "亲历"):
                changes.append(Change(
                    claim.subject, claim.key, claim.value, claim.kind,
                    claim.audience, claim.reader, False, claim.until, claim.acquired,
                ))
            if claim.memory_observer is not None:
                memories.append(Memory(
                    claim.memory_observer, claim.memory_mode or "亲历",
                    claim.subject, claim.key, claim.value,
                    claim.memory_learned if claim.memory_learned is not None
                    else story_base + claim.evidence.end, speaker=claim.memory_speaker,
                ))
        story = next((c.story for c in group if c.story is not None),
                     story_base + max(c.evidence.end for c in group))
        entries.append(Entry(evidence, story, tuple(changes), tuple(memories), origin))
    return tuple(entries)
