"""Hierarchical authorial route plans for book-level generation.

Plans are constraints and pending intentions. They become world facts only
after a chapter is written and its evidence is committed by the normal ledger.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any, Mapping


def _strings(value):
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    return tuple(str(x) for x in value if str(x).strip())


@dataclass(frozen=True)
class PlannedChapter:
    number: int
    objective: str
    required_events: tuple[str, ...] = ()
    route_constraints: tuple[str, ...] = ()
    ending_question: str = ""
    cast: tuple[Mapping[str, Any], ...] = ()
    pov_character: str = ""
    character_goals: tuple[Mapping[str, Any], ...] = ()
    relationship_changes: tuple[str, ...] = ()
    scene_anchor: str = ""
    requires_fact: str = ""
    fallback_objective: str = ""
    outline_id: str = ""

    def __post_init__(self):
        if type(self.number) is not int or self.number < 1:
            raise ValueError("planned_chapter_number")
        if not str(self.objective).strip():
            raise ValueError("planned_chapter_objective")
        object.__setattr__(self, "required_events", _strings(self.required_events))
        object.__setattr__(self, "route_constraints", _strings(self.route_constraints))
        object.__setattr__(self, "cast", tuple(dict(x) for x in self.cast if isinstance(x, Mapping)))
        object.__setattr__(self, "character_goals", tuple(dict(x) for x in self.character_goals
                           if isinstance(x, Mapping)))
        object.__setattr__(self, "relationship_changes", _strings(self.relationship_changes))
        object.__setattr__(self, "scene_anchor", str(self.scene_anchor or "").strip())
        object.__setattr__(self, "outline_id", str(self.outline_id or "").strip())

    def to_dict(self):
        row = asdict(self)
        if not self.requires_fact:
            row.pop("requires_fact")
            row.pop("fallback_objective")
        if not self.outline_id:
            row.pop("outline_id")
        return row


@dataclass(frozen=True)
class VolumePlan:
    volume_id: str
    title: str
    purpose: str
    start_chapter: int
    end_chapter: int
    central_conflict: str
    turning_points: tuple[str, ...] = ()
    character_arcs: tuple[Mapping[str, Any], ...] = ()
    chapters: tuple[PlannedChapter, ...] = ()

    def __post_init__(self):
        if not self.volume_id.strip():
            raise ValueError("volume_id")
        if self.start_chapter < 1 or self.end_chapter < self.start_chapter:
            raise ValueError("volume_range")
        object.__setattr__(self, "turning_points", _strings(self.turning_points))
        object.__setattr__(self, "character_arcs",
                           tuple(dict(x) for x in self.character_arcs))
        object.__setattr__(self, "chapters", tuple(self.chapters))
        numbers = [x.number for x in self.chapters]
        if len(numbers) != len(set(numbers)):
            raise ValueError("duplicate_planned_chapter")
        if any(x < self.start_chapter or x > self.end_chapter for x in numbers):
            raise ValueError("planned_chapter_outside_volume")

    def slice_for(self, chapter: int) -> dict[str, Any]:
        planned = next((x for x in self.chapters if x.number == chapter), None)
        return {
            "volume_id": self.volume_id, "title": self.title,
            "purpose": self.purpose, "central_conflict": self.central_conflict,
            "turning_points": list(self.turning_points),
            "character_arcs": [dict(x) for x in self.character_arcs],
            "chapter": planned.to_dict() if planned else {
                "number": chapter, "objective": "沿分卷主线推进当前事件",
                "required_events": [], "route_constraints": [],
                "ending_question": "",
            },
        }

    def to_dict(self):
        data = asdict(self)
        data["chapters"] = [x.to_dict() for x in self.chapters]
        return data


@dataclass(frozen=True)
class BookPlan:
    title: str
    world_rules: tuple[str, ...]
    ending: str
    volumes: tuple[VolumePlan, ...]

    def __post_init__(self):
        object.__setattr__(self, "world_rules", _strings(self.world_rules))
        object.__setattr__(self, "volumes", tuple(self.volumes))
        ids = [x.volume_id for x in self.volumes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_volume_id")

    def slice_for_chapter(self, chapter: int) -> dict[str, Any]:
        for volume in self.volumes:
            if volume.start_chapter <= chapter <= volume.end_chapter:
                packet = volume.slice_for(chapter)
                packet["book_title"] = self.title
                packet["book_ending"] = self.ending
                packet["world_rules"] = list(self.world_rules)
                return packet
        return {"book_title": self.title, "book_ending": self.ending,
                "world_rules": list(self.world_rules), "chapter": chapter}

    def volume_only(self) -> "BookPlan":
        """Return the durable route without precomputed chapter directives."""
        return BookPlan(
            self.title, self.world_rules, self.ending,
            tuple(VolumePlan(
                volume_id=volume.volume_id,
                title=volume.title,
                purpose=volume.purpose,
                start_chapter=volume.start_chapter,
                end_chapter=volume.end_chapter,
                central_conflict=volume.central_conflict,
                turning_points=volume.turning_points,
                character_arcs=volume.character_arcs,
                chapters=(),
            ) for volume in self.volumes),
        )

    def to_dict(self):
        return {"title": self.title, "world_rules": list(self.world_rules),
                "ending": self.ending, "volumes": [x.to_dict() for x in self.volumes]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "BookPlan":
        volumes = []
        for raw in data.get("volumes", ()):
            chapters = tuple(PlannedChapter(**x) for x in raw.get("chapters", ()))
            volumes.append(VolumePlan(
                volume_id=str(raw["volume_id"]), title=str(raw.get("title", "")),
                purpose=str(raw.get("purpose", "")),
                start_chapter=int(raw["start_chapter"]), end_chapter=int(raw["end_chapter"]),
                central_conflict=str(raw.get("central_conflict", "")),
                turning_points=raw.get("turning_points", ()),
                character_arcs=tuple(raw.get("character_arcs", ())), chapters=chapters))
        return cls(str(data.get("title", "")), tuple(data.get("world_rules", ())),
                   str(data.get("ending", "")), tuple(volumes))


@dataclass(frozen=True)
class BookFoundation:
    """The whole-book creative base produced before rolling volume plans.

    This packet is an authorial target, not a record of already happened
    events.  It is intentionally separate from :class:`BookPlan` so a sequel
    can rebuild its foundation from the completed source volume, then create
    volume and chapter plans one stage at a time.
    """
    title: str
    world_overview: str
    world_rules: tuple[str, ...]
    ending: str
    main_conflict: str
    character_growth: tuple[Mapping[str, Any], ...] = ()
    foreshadowing: tuple[Mapping[str, Any], ...] = ()
    key_entities: tuple[Mapping[str, Any], ...] = ()
    themes: tuple[str, ...] = ()
    selected_route_id: str = ""
    muse_options: tuple[Mapping[str, Any], ...] = ()
    author_rationale: str = ""
    # Rules proposed during planning but not yet accepted as part of the
    # canonical world. Keeping this separate prevents a Muse/Author idea from
    # silently becoming a hard constraint for WorldEngine.
    proposed_rules: tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("title", "world_overview", "ending", "main_conflict"):
            if not str(getattr(self, name)).strip():
                raise ValueError("foundation_" + name)
        object.__setattr__(self, "world_rules", _strings(self.world_rules))
        object.__setattr__(self, "proposed_rules", _strings(self.proposed_rules))
        object.__setattr__(self, "themes", _strings(self.themes))
        for name in ("character_growth", "foreshadowing", "key_entities", "muse_options"):
            value = getattr(self, name)
            if isinstance(value, (str, bytes)):
                raise TypeError("foundation_" + name)
            object.__setattr__(self, name, tuple(dict(x) for x in value
                                                if isinstance(x, Mapping)))

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "BookFoundation":
        return cls(
            title=str(data.get("title", "未命名作品")),
            world_overview=str(data.get("world_overview", data.get("world", ""))),
            world_rules=tuple(data.get("world_rules", ())),
            proposed_rules=tuple(data.get("proposed_rules", data.get("rule_proposals", ()))),
            ending=str(data.get("ending", data.get("final_goal", ""))),
            main_conflict=str(data.get("main_conflict", data.get("conflict", ""))),
            character_growth=tuple(data.get("character_growth", data.get("character_arcs", ()))),
            foreshadowing=tuple(data.get("foreshadowing", data.get("foreshadow_registry", ()))),
            key_entities=tuple(data.get("key_entities", data.get("entities", ()))),
            themes=tuple(data.get("themes", ())),
            selected_route_id=str(data.get("selected_route_id", "")),
            muse_options=tuple(data.get("muse_options", ())),
            author_rationale=str(data.get("author_rationale", "")),
        )


class NarrativePlanStore:
    """Atomic JSON persistence for the authorial plan and route progress."""
    def __init__(self, path: str | Path, plan: BookPlan):
        self.path = Path(path)
        self.plan = plan

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    @classmethod
    def load(cls, path: str | Path) -> "NarrativePlanStore":
        path = Path(path)
        return cls(path, BookPlan.from_dict(json.loads(path.read_text(encoding="utf-8"))))


def outline_step(decision, cursor, end):
    """Bind a model choice to a contiguous range. Never trust model-supplied indices."""
    choice = decision if isinstance(decision, Mapping) else {}
    action = choice.get("action", "follow")
    if action not in ("follow", "adapt", "insert", "merge", "skip"):
        action = "follow"
    if cursor == end and action in ("merge", "skip"):
        action = "adapt"
    advance = {"follow":1, "adapt":1, "insert":0, "merge":2, "skip":2}[action]
    step = dict(action=action, reason=str(choice.get("reason") or "")[:300],
                cursor=cursor, advance=advance, next_cursor=cursor + advance)
    for field,limit in (("last_action_quote",60), ("opening_action",140),
                        ("knowledge_gap",150), ("missed_actions",160), ("new_development",160),
                        ("revision",180), ("carry_forward",220)):
        if field in choice:
            step[field] = str(choice.get(field) or "").strip()[:limit]
    return step


@dataclass
class RollingNarrativeState:
    """Persisted state for rolling chapter planning.

    The book foundation and current volume target are intentional plans. A
    chapter packet is created only when its predecessor has been committed.
    Completed chapters contain compact audit metadata, never a replacement
    for the canonical KnowledgeBase.
    """
    book_foundation: Mapping[str, Any]
    volume_target: Mapping[str, Any]
    next_chapter: int = 1
    completed_chapters: list[Mapping[str, Any]] = field(default_factory=list)
    open_threads: list[str] = field(default_factory=list)
    audience_profile: Mapping[str, Any] = field(default_factory=dict)
    # ReaderMind compression packets are the durable rolling memory. They are
    # separate from the canonical KnowledgeBase and are never treated as
    # evidence on their own.
    compressed_history: list[Mapping[str, Any]] = field(default_factory=list)
    # The terminal state of the source volume is a separate handoff boundary.
    # It is not a generated chapter commit, but it must be visible to the
    # first continuation chapter so AuthorMind cannot replay the source
    # volume's climax as if it were new.
    source_boundary: Mapping[str, Any] = field(default_factory=dict)
    status: str = "active"

    @property
    def outline_cursor(self):
        """Old runs track chapter numbers. New runs derive progress from the commit journal."""
        start = self.volume_target.get("start_chapter")
        last = self.completed_chapters[-1] if self.completed_chapters else {}
        step = last.get("outline_decision") or {}
        if step and step.get("volume_start") == start:
            return step["next_cursor"]
        if step and step.get("volume_start") != start and self.volume_target.get("chapters"):
            return start
        return self.next_chapter

    def outline_exhausted(self):
        return self.outline_cursor > self.volume_target["end_chapter"]

    def volume_packet_for_chapter(self, chapter: int | None = None) -> dict[str, Any]:
        """Build the production handoff for volume-level rolling.

        Keep the immutable volume rows separate from the chapter being written.
        """
        number = self.next_chapter if chapter is None else int(chapter)
        if number != self.next_chapter:
            raise ValueError("rolling_chapter_gap")
        history = [dict(x) for x in self.compressed_history[-8:]
                   if isinstance(x, Mapping)]
        observed = {x.get("chapter"): x for x in self.compressed_history if isinstance(x, Mapping)}
        completed = []
        for entry in self.completed_chapters:
            item = dict(entry)
            item.pop("commit_hash", None)
            item.pop("proposed_actions", None)
            item.pop("outline_decision", None)
            actual = observed.get(item.get("chapter"))
            # Legacy snapshots sometimes store a summary only. Preserve their registered
            # history if no observations exist, but honor an explicitly empty observation list.
            if actual is not None:
                if "events" in actual:
                    item["used_events"] = list(actual["events"])
                if "state_changes" in actual:
                    item["new_state_changes"] = list(actual["state_changes"])
            completed.append(item)
        raw_last = (dict(self.completed_chapters[-1])
                    if self.completed_chapters and
                    isinstance(self.completed_chapters[-1], Mapping) else {})
        # Editorial progress in older snapshots describes the intended plot.
        # Never present it as an observed outcome to the next chapter.
        actual_last = observed.get(raw_last.get("chapter"), {})
        last_commit = {"chapter":raw_last["chapter"]} if raw_last else {}
        last_commit.update({k:actual_last[k] for k in ("macro_summary","ending_state")
                            if actual_last.get(k)})
        volume_target = dict(self.volume_target)
        # The active volume outline is a production contract. The current row
        # is selected below while the full outline remains available to the
        # planner for continuity and duplicate prevention.
        outline = volume_target.pop("chapters", ())
        cursor = self.outline_cursor
        window = [dict(x) for x in outline if isinstance(x, Mapping)
                  and cursor <= int(x.get("number", -1)) < cursor + 4]
        if any(row.get("requires_fact") for row in window):
            # Conditions are exact registered observations, never plans or open questions.
            facts = {str(value) for r in self.compressed_history
                     for k in ("events","state_changes","fact_ids") for value in r.get(k, ())}
            for i, row in enumerate(window):
                if row.get("requires_fact") and row["requires_fact"] not in facts:
                    fallback_row = dict(number=row["number"], objective=row.get("fallback_objective")
                                        or "依据已发生事实推进本卷目标", required_events=[], route_constraints=[])
                    if row.get("outline_id"):
                        fallback_row["outline_id"] = row["outline_id"]
                    window[i] = fallback_row
        planned = window[0] if window and window[0]["number"] == cursor else None
        if planned:
            volume_target["end_chapter"] = number + int(self.volume_target["end_chapter"]) - cursor
        packet: dict[str, Any] = {
            "mode": "volume_rolling",
            "book_foundation": dict(self.book_foundation),
            "volume_target": volume_target,
            "chapter": number,
            "volume_chapter_index": max(
                1, number - int(self.volume_target.get("start_chapter", number)) + 1),
            "is_volume_start": number == int(
                self.volume_target.get("start_chapter", number)),
            "open_threads": list(self.open_threads),
            "audience_profile": dict(self.audience_profile),
            "compressed_history": history,
            "last_commit": last_commit,
            "chapter_target": dict(planned) if isinstance(planned, Mapping) else {},
            # Give the chapter planner an explicit compact ledger. Without
            # this, a stalled volume route can look new after a few chapters.
            "completed_chapters": [
                dict(x) for x in completed[-12:]
                if isinstance(x, Mapping)
            ],
            "repetition_registry": {
                "used_events": [
                    str(event) for x in completed
                    for event in (x.get("used_events", ())
                                  if isinstance(x, Mapping) else ())
                    if str(event).strip()
                ][-80:],
                "used_state_changes": [
                    str(event) for x in completed
                    for event in (x.get("new_state_changes", ())
                                  if isinstance(x, Mapping) else ())
                    if str(event).strip()
                ][-80:],
            },
            "volume_progress": {
                "completed_count": len(self.completed_chapters),
                "recent_outcome": str(last_commit.get("macro_summary", "")),
            },
        }
        if planned:
            packet["outline_cursor"] = cursor
            packet["outline_preview"] = [
                {k:x[k] for k in ("number","outline_id","objective","required_events","scene_anchor","pov_character") if k in x}
                for x in window[1:]]
            packet["last_outline_decision"] = dict(raw_last.get("outline_decision") or {})
            if raw_last:
                packet["previous_intent"] = {
                    "chapter":raw_last["chapter"], "objective":raw_last.get("objective",""),
                    "proposed_actions":list(raw_last.get("proposed_actions", ())),
                    "carry_forward":packet["last_outline_decision"].get("carry_forward",""),
                }
        # The source boundary is needed only at the first continuation point.
        # Carrying it through every later chapter creates a stale second route.
        if self.source_boundary and number == int(self.source_boundary.get("chapter", number - 1)) + 1:
            packet["source_boundary"] = dict(self.source_boundary)
        return packet

    def packet_for_chapter(self, chapter: int | None = None,
                           chapter_target: Mapping[str, Any] | None = None) -> dict[str, Any]:
        number = self.next_chapter if chapter is None else int(chapter)
        if number != self.next_chapter:
            raise ValueError("rolling_chapter_gap")
        return {
            "mode": "rolling",
            "book_foundation": dict(self.book_foundation),
            "volume_target": dict(self.volume_target),
            "chapter": number,
            # Legacy chapter-plan packet. Production paths use
            # ``volume_packet_for_chapter`` so a full chapter route and the
            # completed-event registry never become writer input.
            "chapter_target": dict(chapter_target or {}),
            "is_volume_start": number == int(self.volume_target.get("start_chapter", number)),
            "volume_transition": (
                "本卷开篇必须把本卷目标解释为全书终局的一步，并明确本卷结束时要改变的状态。"
                if number == int(self.volume_target.get("start_chapter", number)) else ""
            ),
            "open_threads": list(self.open_threads),
            "audience_profile": dict(self.audience_profile),
            "source_boundary": dict(self.source_boundary),
            "completed_chapters": [dict(x) for x in self.completed_chapters[-12:]],
            "compressed_history": [dict(x) for x in self.compressed_history[-8:]],
            "book_progress": {
                "ending": self.book_foundation.get("ending", ""),
                "main_conflict": self.book_foundation.get("main_conflict", ""),
                "completed_objectives": [
                    str(x.get("book_progress", "")) for x in self.completed_chapters[-12:]
                    if isinstance(x, Mapping) and str(x.get("book_progress", "")).strip()
                ],
            },
            "volume_progress": {
                "target": dict(self.volume_target),
                "completed_objectives": [
                    str(x.get("volume_progress", "")) for x in self.completed_chapters[-12:]
                    if isinstance(x, Mapping) and str(x.get("volume_progress", "")).strip()
                ],
            },
            "repetition_registry": {
                "used_events": ([
                    str(event) for event in self.source_boundary.get("events", ())
                    if str(event).strip()
                ] + [
                    str(event) for x in self.completed_chapters
                    for event in (x.get("used_events", ()) if isinstance(x, Mapping) else ())
                    if str(event).strip()
                ])[-80:],
                "used_state_changes": ([
                    str(event) for event in self.source_boundary.get("state_changes", ())
                    if str(event).strip()
                ] + [
                    str(event) for x in self.compressed_history
                    for event in (x.get("state_changes", ()) if isinstance(x, Mapping) else ())
                    if str(event).strip()
                ])[-80:],
            },
        }

    def record_commit(self, *, chapter: int, objective: str = "",
                      ending_question: str = "", reader_profile: Mapping[str, Any] | None = None,
                      open_threads: list[str] | tuple[str, ...] = (),
                      plan_metadata: Mapping[str, Any] | None = None,
                      compression: Mapping[str, Any] | None = None) -> None:
        if chapter != self.next_chapter:
            raise ValueError("rolling_chapter_gap")
        metadata = dict(plan_metadata or {})
        row = {
            "chapter": chapter, "objective": str(objective),
            "ending_question": str(ending_question),
            "volume_progress": str(metadata.get("volume_progress", "")),
            "book_progress": str(metadata.get("book_progress", "")),
            "resolved_threads": list(metadata.get("resolved_threads", ())),
            "advanced_threads": list(metadata.get("advanced_threads", ())),
            "new_state_changes": list(metadata.get("new_state_changes", ())),
            "used_events": list(metadata.get("used_events", ())),
            "repetition_risk": str(metadata.get("repetition_risk", "")),
        }
        if isinstance(compression, Mapping):
            # Persist the actual prose observations, leaving author intent in the execution plan.
            for key, source in (("used_events","events"), ("new_state_changes","state_changes")):
                if source in compression:
                    row[key] = list(compression[source])
        if self.volume_target.get("chapters"):
            row["proposed_actions"] = [str(b["action"])[:180] for b in (metadata.get("beats") or ())
                                       if isinstance(b, Mapping) and b.get("action")][:8]
            step = outline_step(metadata.get("outline_decision"), self.outline_cursor,
                                self.volume_target["end_chapter"])
            step["volume_start"] = self.volume_target["start_chapter"]
            row["outline_decision"] = step
        self.completed_chapters.append(row)
        if compression is not None:
            packet = dict(compression)
            packet.setdefault("chapter", chapter)
            self.compressed_history.append(packet)
        self.next_chapter += 1
        if reader_profile is not None:
            self.audience_profile = dict(reader_profile)
        self.open_threads = [str(x) for x in open_threads if str(x).strip()]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RollingNarrativeStore:
    """Atomic persistence for a foundation plus one active rolling volume."""
    def __init__(self, path: str | Path, state: RollingNarrativeState):
        self.path = Path(path)
        self.state = state

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state.to_dict(), ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)

    @classmethod
    def load(cls, path: str | Path) -> "RollingNarrativeStore":
        path = Path(path)
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(path, RollingNarrativeState(
            book_foundation=dict(raw.get("book_foundation", {})),
            volume_target=dict(raw.get("volume_target", {})),
            next_chapter=int(raw.get("next_chapter", 1)),
            completed_chapters=list(raw.get("completed_chapters", ())),
            open_threads=list(raw.get("open_threads", ())),
            audience_profile=dict(raw.get("audience_profile", {})),
            compressed_history=list(raw.get("compressed_history", ())),
            source_boundary=dict(raw.get("source_boundary", {})),
            status=str(raw.get("status", "active")),
        ))


__all__ = ["PlannedChapter", "VolumePlan", "BookPlan", "BookFoundation",
           "NarrativePlanStore", "RollingNarrativeState", "RollingNarrativeStore"]
