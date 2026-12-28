"""Evidence-free abstract world input for the Qwen generation path.

This packet is deliberately different from the Binder/KnowledgeBase path.
Qwen receives compressed chronology and cards only.  No source text, quote,
offset or evidence switch is included in this mode.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


def _mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(name)
    return value


@dataclass(frozen=True)
class AbstractWorldInput:
    book: str
    chapter: int
    timeline: Mapping[str, Any]
    entity_cards: Mapping[str, Any]
    event_cards: Mapping[str, Any]
    state_cards: Mapping[str, Any]
    world_rules: tuple[Mapping[str, Any], ...]
    open_threads: tuple[Mapping[str, Any], ...]
    object_cards: Mapping[str, Any]
    place_cards: Mapping[str, Any]

    def __post_init__(self) -> None:
        if not isinstance(self.book, str) or not self.book.strip():
            raise ValueError("book")
        if type(self.chapter) is not int or self.chapter < 0:
            raise ValueError("chapter")
        for name in ("timeline", "entity_cards", "event_cards", "state_cards",
                     "object_cards", "place_cards"):
            _mapping(getattr(self, name), name)
        for name in ("world_rules", "open_threads"):
            value = getattr(self, name)
            if isinstance(value, (str, bytes)) or not isinstance(value, tuple):
                raise TypeError(name)
            if any(not isinstance(row, Mapping) for row in value):
                raise TypeError(name + "_item")

    @classmethod
    def from_engine_input(cls, packet: Mapping[str, Any]) -> "AbstractWorldInput":
        _mapping(packet, "engine_input")
        return cls(
            book=str(packet.get("book", "")),
            chapter=int(packet.get("chapter", 0)),
            timeline=_mapping(packet.get("timeline", {}), "timeline"),
            entity_cards=_mapping(packet.get("entity_cards", {}), "entity_cards"),
            event_cards=_mapping(packet.get("event_cards", {}), "event_cards"),
            state_cards=_mapping(packet.get("state_cards", {}), "state_cards"),
            world_rules=tuple(packet.get("world_rules", ())),
            open_threads=tuple(packet.get("open_threads", ())),
            object_cards=_mapping(packet.get("object_cards", {}), "object_cards"),
            place_cards=_mapping(packet.get("place_cards", {}), "place_cards"),
        )

    def to_qwen_context(self) -> dict[str, Any]:
        """Return the only payload exposed to Qwen in abstract mode."""
        return {
            "作品": self.book,
            "截止章节": self.chapter,
            "时间线": dict(self.timeline),
            "人物卡": dict(self.entity_cards),
            "事件卡": dict(self.event_cards),
            "状态卡": dict(self.state_cards),
            "世界规则": [dict(row) for row in self.world_rules],
            "未完主线": [dict(row) for row in self.open_threads],
            "物品卡": dict(self.object_cards),
            "地点卡": dict(self.place_cards),
            "模式": "abstract_world_context",
        }


__all__ = ["AbstractWorldInput"]
