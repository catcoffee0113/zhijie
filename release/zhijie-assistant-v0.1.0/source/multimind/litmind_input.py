"""Explicit Reader-to-LitMind input contract.

LitMind is a world-state reasoner, not the model that reads prose.  This
module keeps the complete source chapter for evidence offsets, stores the
Reader's unverified observations separately, and requires a frozen text
encoder to produce the tensors consumed by ``ReasoningLitMind``.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import Any, Callable, Mapping


OBSERVATION_FIELDS = (
    "characters", "events", "state_changes", "causal_links", "rules", "open_threads"
)


def source_hash(text: str) -> str:
    if not isinstance(text, str) or not text:
        raise ValueError("source_text")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ReaderObservation:
    """Unverified Reader output. It has no KnowledgeBase write authority."""

    fields: Mapping[str, tuple[str, ...]]

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ReaderObservation":
        if not isinstance(value, Mapping):
            raise TypeError("reader_observation")
        result: dict[str, tuple[str, ...]] = {}
        for key in OBSERVATION_FIELDS:
            raw = value.get(key, ())
            if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
                raise TypeError(f"reader_{key}")
            if any(not isinstance(item, str) or not item.strip() for item in raw):
                raise TypeError(f"reader_{key}_item")
            result[key] = tuple(raw)
        return cls(result)

    def to_dict(self) -> dict[str, list[str]]:
        return {key: list(self.fields.get(key, ())) for key in OBSERVATION_FIELDS}

    def __getitem__(self, key: str) -> tuple[str, ...]:
        return self.fields[key]


@dataclass(frozen=True)
class LitMindChapterInput:
    """Complete immutable input packet for one LitMind chapter decision."""

    book_id: str
    chapter: int
    source_text: str
    source_sha256: str
    recent_text: str
    world_snapshot: Mapping[str, Any]
    class_registry: tuple[Mapping[str, Any], ...]
    reader_observation: ReaderObservation
    chapter_embeddings: Any = None
    attention_mask: Any = None
    world_embeddings: Any = None

    def __post_init__(self):
        if not isinstance(self.book_id, str) or not self.book_id.strip():
            raise ValueError("book_id")
        if type(self.chapter) is not int or self.chapter < 1:
            raise ValueError("chapter")
        if source_hash(self.source_text) != self.source_sha256:
            raise ValueError("source_hash")
        if not isinstance(self.recent_text, str):
            raise TypeError("recent_text")
        if not isinstance(self.reader_observation, ReaderObservation):
            raise TypeError("reader_observation")
        if not isinstance(self.class_registry, tuple):
            raise TypeError("class_registry")

    @property
    def world_pack_metadata(self) -> dict[str, Any]:
        """Structured context for logging and teacher-label generation."""
        return {
            "book_id": self.book_id,
            "chapter": self.chapter,
            "source_sha256": self.source_sha256,
            "recent_text": self.recent_text,
            "world_snapshot": self.world_snapshot,
            "class_registry": [dict(row) for row in self.class_registry],
            "reader_observation": self.reader_observation.to_dict(),
        }

    def model_inputs(self):
        """Return tensors expected by ``ReasoningLitMind.forward``.

        A missing encoder is an explicit error. Passing raw strings to the
        neural model would create an accidental second, untracked reader.
        """
        if self.chapter_embeddings is None:
            raise ValueError("chapter_encoder_output_missing")
        world_pack: dict[str, Any] = {}
        if self.world_embeddings is not None:
            world_pack["entities"] = self.world_embeddings
        return self.chapter_embeddings, world_pack, self.attention_mask


def build_litmind_input(
    *,
    book_id: str,
    chapter: int,
    source_text: str,
    reader_observation: Mapping[str, Any],
    world_snapshot: Mapping[str, Any],
    class_registry: tuple[Mapping[str, Any], ...] = (),
    recent_text: str = "",
    chapter_encoder: Callable[[str], Any] | None = None,
    world_encoder: Callable[[Mapping[str, Any], tuple[Mapping[str, Any], ...]], Any] | None = None,
) -> LitMindChapterInput:
    """Build the only supported Reader→LitMind handoff.

    ``chapter_encoder`` is normally a frozen Chinese encoder producing
    ``[T,768]`` vectors and optionally an attention mask. ``world_encoder``
    converts the canonical snapshot into entity vectors. Both are injected so
    the same contract works with local BERT/MacBERT or a remote embedding
    service, while raw text and exact offsets remain available for evidence.
    """
    embeddings = mask = None
    if chapter_encoder is not None:
        encoded = chapter_encoder(source_text)
        if isinstance(encoded, tuple) and len(encoded) == 2:
            embeddings, mask = encoded
        else:
            embeddings = encoded
    world_embeddings = world_encoder(world_snapshot, class_registry) if world_encoder else None
    return LitMindChapterInput(
        book_id=book_id, chapter=chapter, source_text=source_text,
        source_sha256=source_hash(source_text), recent_text=recent_text,
        world_snapshot=world_snapshot, class_registry=class_registry,
        reader_observation=ReaderObservation.from_mapping(reader_observation),
        chapter_embeddings=embeddings, attention_mask=mask,
        world_embeddings=world_embeddings,
    )


__all__ = ["ReaderObservation", "LitMindChapterInput", "build_litmind_input", "source_hash"]
