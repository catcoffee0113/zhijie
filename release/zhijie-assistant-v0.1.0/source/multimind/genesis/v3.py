"""Genesis V3, the tag-led original-fiction planning branch.

V3 deliberately keeps editorial intention separate from world facts.  A work
starts with a project brief and a small set of narrative tags.  AuthorMind and
MuseMind may refine that brief, but only an explicit adoption creates the
foundation used by the rolling production pipeline.  New people, places,
creatures, objects and rules are requested when a planned chapter needs them.
They are never recursively generated just because a world exists.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .studio import Genesis, _array, _encode, _check, obj, short, choices
from ..production.narrative import BookFoundation, VolumePlan, PlannedChapter, RollingNarrativeState, RollingNarrativeStore
from ..world196 import WorldEngine, _plain
from ..knowledge197 import KnowledgeBase
from .bridge import normalize, deepen, person_id, seed_records, project_current


def _text(value: Any, limit: int = 400) -> str:
    value = str(value or "").strip()
    if not value:
        raise ValueError("empty_text")
    return value[:limit]


def _list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (str, bytes)):
        raise TypeError("expected_list")
    return tuple(str(x).strip() for x in value if str(x).strip())


@dataclass(frozen=True)
class NarrativeTag:
    """A reader-facing promise or a world classification.

    ``scope`` distinguishes goals that can be fulfilled from attributes that
    simply describe the world.  This prevents a setting tag such as
    ``玄幻`` from becoming an artificial progress bar.
    """

    id: str
    category: str
    promise: str
    scope: str = "goal"
    direction: str = ""
    status: str = "open"
    evidence: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "id", _text(self.id, 64))
        object.__setattr__(self, "category", _text(self.category, 80))
        object.__setattr__(self, "promise", _text(self.promise, 320))
        if self.scope not in {"core", "goal", "setting", "tone"}:
            raise ValueError("tag_scope")
        if self.status not in {"open", "advancing", "met", "deferred"}:
            raise ValueError("tag_status")
        object.__setattr__(self, "direction", str(self.direction or "").strip()[:320])
        object.__setattr__(self, "evidence", _list(self.evidence))

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]):
        return cls(id=str(raw.get("id", "tag")), category=str(raw.get("category", "自定义")),
                   promise=str(raw.get("promise", "")), scope=str(raw.get("scope", "goal")),
                   direction=str(raw.get("direction", "")), status=str(raw.get("status", "open")),
                   evidence=tuple(raw.get("evidence", ())))


@dataclass(frozen=True)
class CreationBrief:
    """The small, explicit contract produced before world construction."""

    title: str
    tags: tuple[NarrativeTag, ...]
    narrative_focus: str
    protagonists: tuple[str, ...]
    secondary_structure: str
    target_reader: str
    emotional_tone: str
    ending_tendency: str
    length_policy: str
    core_question: str
    locked_fields: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "title", _text(self.title, 160))
        object.__setattr__(self, "tags", tuple(self.tags))
        if not self.tags:
            raise ValueError("missing_tags")
        object.__setattr__(self, "protagonists", _list(self.protagonists))
        if not self.protagonists:
            raise ValueError("missing_protagonists")
        for name in ("narrative_focus", "secondary_structure", "target_reader", "emotional_tone",
                     "ending_tendency", "length_policy", "core_question"):
            object.__setattr__(self, name, _text(getattr(self, name), 500))
        object.__setattr__(self, "locked_fields", _list(self.locked_fields))

    def to_dict(self):
        data = asdict(self)
        data["tags"] = [tag.to_dict() for tag in self.tags]
        return data

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]):
        return cls(title=str(raw.get("title", "未命名作品")),
                   tags=tuple(NarrativeTag.from_dict(x) for x in raw.get("tags", ())),
                   narrative_focus=str(raw.get("narrative_focus", "")),
                   protagonists=tuple(raw.get("protagonists", ())),
                   secondary_structure=str(raw.get("secondary_structure", "")),
                   target_reader=str(raw.get("target_reader", "")),
                   emotional_tone=str(raw.get("emotional_tone", "")),
                   ending_tendency=str(raw.get("ending_tendency", "")),
                   length_policy=str(raw.get("length_policy", "")),
                   core_question=str(raw.get("core_question", "")),
                   locked_fields=tuple(raw.get("locked_fields", ())))


@dataclass(frozen=True)
class WorldDeepeningRequest:
    """A concrete request from writing to the world-design meeting."""

    request_id: str
    chapter: int
    requester: str
    topic: str
    reason: str
    required_for: str
    status: str = "open"

    def __post_init__(self):
        if type(self.chapter) is not int or self.chapter < 1:
            raise ValueError("deepening_chapter")
        object.__setattr__(self, "request_id", _text(self.request_id, 80))
        object.__setattr__(self, "requester", _text(self.requester, 80))
        for name in ("topic", "reason", "required_for"):
            object.__setattr__(self, name, _text(getattr(self, name), 500))
        if self.status not in {"open", "in_meeting", "resolved", "deferred"}:
            raise ValueError("deepening_status")

    def to_dict(self):
        return asdict(self)


MUSE_ROUTES = obj(routes=_array(obj(route_id=short(48), premise=short(320),
    benefit=short(220), cost=short(220), setup=short(240),
    supported_tags=_array(short(64), 1, 8)), 2, 5),
    assets=_array(obj(kind=choices("人物", "地点", "生物", "道具", "规则", "生态", "文化"),
                      label=short(80), description=short(300), dependency=short(180)), 0, 10))

CORE_MUSE_ROUTES = obj(routes=_array(obj(route_id=short(48), premise=short(260),
    conditions=short(220), limits=short(220), cost=short(220), daily_effect=short(260),
    conflict=short(260), supported_tags=_array(short(64), 1, 8)), 2, 4))

AUTHOR_FOUNDATION = obj(
    selected_route=short(48), rationale=short(500), overview=short(1000),
    final_goal=short(700), main_conflict=short(700), rules=_array(short(220), 1, 12),
    world_foundation=obj(ontology=short(360), geography=short(420), history=short(420),
                         ecology=short(420), society=short(420), culture=short(420),
                         power_structure=short(420)),
    starting_humanities=obj(customs=short(360), economy=short(360), daily_life=short(420),
                           beliefs=short(320), taboos=short(320), local_conflict=short(420),
                           protagonist_entry=short(420)),
    world_conflicts=_array(obj(conflict_id=short(64), sides=short(260), root=short(320),
                               stakes=short(300), visible_form=short(320), long_term=short(320)), 1, 8),
    initial_cast=_array(obj(character=short(80), role=short(180), relation_to_protagonists=short(260),
                           desire=short(260), knowledge_boundary=short(300)), 2, 10),
    reveal_plan=_array(obj(stage=short(80), reveal=short(320), setup=short(320),
                          conceal=short(260), consequence=short(320)), 1, 12),
    world_axes=_array(obj(axis=short(80), rule=short(260), consequence=short(300)), 2, 8),
    core_mechanisms=_array(obj(mechanism_id=short(64), definition=short(260), operation=short(320),
                               limits=short(260), cost=short(260), conflict=short(300)), 1, 8),
    resource_system=short(600),
    institutions=_array(obj(name=short(100), role=short(220), authority=short(220), impact=short(260)), 1, 8),
    opening_region=obj(name=short(100), normal_life=short(320), conflict=short(320),
                       routes=_array(short(160), 1, 8), boundaries=_array(short(180), 1, 8)),
    protagonist_links=_array(obj(character=short(80), position=short(220), resources=short(220),
                                lacks=short(220), obligation=short(260)), 1, 10),
    known_unknowns=_array(short(240), 1, 12),
    expansion_triggers=_array(short(240), 1, 12),
    growth=_array(obj(character=short(80), direction=short(320), pressure=short(240)), 1, 10),
    foreshadowing=_array(short(240), 0, 12),
    tag_directions=_array(obj(tag_id=short(64), direction=short(320)), 1, 16),
    initial_volumes=_array(obj(volume_id=short(48), title=short(100), purpose=short(320),
                              start_chapter=dict(type="integer", minimum=1, maximum=100000),
                              end_chapter=dict(type="integer", minimum=1, maximum=100000),
                              conflict=short(320)), 1, 12))


class GenesisV3(Genesis):
    """Tag-led original planning with explicit, resumable handoffs.

    The class owns only an original project.  It shares the production data
    contracts with the continuation pipeline but gets its own ``genesis_v3``
    directory, cache and state files.
    """

    folder = "genesis_v3"
    extra_roles = ()

    def __init__(self, project):
        super().__init__(project)
        self.plan_path = self.root / "creation_brief.json"
        self.foundation_path = self.root / "foundation.json"
        self.volumes_path = self.root / "volume_targets.json"
        self.rolling_path = self.root / "rolling_state.json"
        self.audit_path = self.root / "audit.jsonl"
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS v3_drafts(
                id TEXT PRIMARY KEY, parent INTEGER NOT NULL, kind TEXT NOT NULL, packet TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS v3_editions(
                version INTEGER PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, packet TEXT NOT NULL);
            """)

    @staticmethod
    def _read(path: Path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default

    @staticmethod
    def _write(path: Path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _audit(self, kind: str, **data):
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"kind": kind, **data}, ensure_ascii=False) + "\n")

    def brief(self) -> CreationBrief | None:
        raw = self._read(self.plan_path, None)
        return CreationBrief.from_dict(raw) if raw else None

    def foundation(self) -> dict[str, Any] | None:
        return self._read(self.foundation_path, None)

    @staticmethod
    def _engine_id(prefix: str, value: str, index: int = 0) -> str:
        digest = sha256(f"{prefix}:{value}:{index}".encode("utf-8")).hexdigest()[:12]
        return f"{prefix}_{digest}"

    def world_engine_packet(self, foundation: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Project the adopted foundation into the abstract WorldEngine input.

        This is a summary/card baseline.  It contains no raw prose or evidence
        and therefore cannot pretend that a planned rule has already happened.
        """
        foundation = dict(foundation or self.foundation() or {})
        if not foundation:
            raise ValueError("foundation_required")
        entities: dict[str, Any] = {}
        for index, row in enumerate(foundation.get("protagonist_links", ())):
            if not isinstance(row, Mapping):
                continue
            name = str(row.get("character", "")).strip()
            if not name:
                continue
            ident = person_id(name)
            entities[ident] = {"id": ident, "label": name, "kind": "人物",
                               "components": {"position": row.get("position", ""),
                                              "resources": row.get("resources", ""),
                                              "lacks": row.get("lacks", ""),
                                              "obligation": row.get("obligation", "")}}
        for index, row in enumerate(foundation.get("institutions", ())):
            if not isinstance(row, Mapping):
                continue
            label = str(row.get("name", "")).strip()
            if not label:
                continue
            ident = self._engine_id("institution", label, index)
            entities[ident] = {"id": ident, "label": label, "kind": "事物",
                               "components": {"role": row.get("role", ""),
                                              "authority": row.get("authority", ""),
                                              "impact": row.get("impact", "")}}
        opening = foundation.get("opening_region", {})
        if isinstance(opening, Mapping) and str(opening.get("name", "")).strip():
            label = str(opening["name"]).strip()
            ident = self._engine_id("place", label)
            entities[ident] = {"id": ident, "label": label, "kind": "地点",
                               "components": {"normal_life": opening.get("normal_life", ""),
                                              "conflict": opening.get("conflict", ""),
                                              "boundaries": list(opening.get("boundaries", ()))}}
        for index, row in enumerate(foundation.get("core_mechanisms", ())):
            if not isinstance(row, Mapping):
                continue
            label = str(row.get("mechanism_id", "")).strip()
            if not label:
                continue
            ident = self._engine_id("mechanism", label, index)
            entities[ident] = {"id": ident, "label": label, "kind": "事物",
                               "components": {"definition": row.get("definition", ""),
                                              "operation": row.get("operation", ""),
                                              "limits": row.get("limits", ""),
                                              "cost": row.get("cost", ""),
                                              "conflict": row.get("conflict", "")}}
        for row in foundation.get("initial_cast", []):
            name = row["character"]
            ident = person_id(name)
            card = entities.setdefault(ident, dict(id=ident, label=name, kind="人物", components={}))
            for k in ("role","desire","relation_to_protagonists"):
                if row.get(k):
                    card["components"][k] = row[k]
        for ident, card in entities.items():
            if card["kind"] == "人物":
                card["component_audience"] = {k:[ident] for k in card["components"]}
        relations = []
        if opening.get("name"):
            place = self._engine_id("place", opening["name"])
            for link in foundation.get("protagonist_links", []):
                who = person_id(link["character"])
                relations.append(dict(subject=who,key="位于",target=place,audience=[who]))
        for card in foundation.get("opening_cards", []):
            entities[card["id"]] = dict(card)
        return {"book": self.book, "chapter": 0, "entity_cards": entities,
                "initial_relations": foundation.get("initial_relations", relations),
                "initial_memories": foundation.get("initial_memories", []),
                "world_overview": foundation.get("world_overview", ""),
                "world_foundation": dict(foundation.get("world_foundation", {})),
                "starting_humanities": dict(foundation.get("starting_humanities", {})),
                "world_conflicts": list(foundation.get("world_conflicts", ())),
                "initial_cast": list(foundation.get("initial_cast", ())),
                "reveal_plan": list(foundation.get("reveal_plan", ())),
                "world_rules": [dict(r) if isinstance(r, Mapping) else {"content":r}
                                for r in foundation.get("world_rules", ())],
                "world_axes": list(foundation.get("world_axes", ())),
                "resource_system": foundation.get("resource_system", ""),
                "main_conflict": foundation.get("main_conflict", ""),
                "final_goal": foundation.get("final_goal", foundation.get("ending", "")),
                "known_unknowns": list(foundation.get("known_unknowns", ())),
                "expansion_triggers": list(foundation.get("expansion_triggers", ())),
                "timeline": {"mode": "planned_foundation", "chapter": 0}}

    def knowledge_base(self):
        kb = KnowledgeBase(self.root / "knowledge", self.book)
        if not kb.has_opening():
            packet = self.world_engine_packet()
            kb.seed_opening(*seed_records(packet))
        return kb

    def world_engine(self) -> WorldEngine:
        if not self.foundation():
            raise ValueError("world_engine_not_initialized")
        packet = self.world_engine_packet()
        state = self.rolling()
        if state:
            kb = self.knowledge_base()
            head = kb.head()
            if head:
                project_current(kb, packet, head)
            packet["chapter"] = state.next_chapter - 1
            packet["timeline"] = dict(mode="observed", chapter=packet["chapter"],
                                      knowledge_head=head, history=state.compressed_history)
            packet["open_threads"] = [{"content":x} for x in state.open_threads]
            for key, source in (("event_cards","events"),("state_cards","state_changes")):
                packet[key] = {f"{r['chapter']}_{i}":{"chapter":r["chapter"],"content":x}
                               for r in state.compressed_history
                               for i,x in enumerate(r.get(source,()))}
        return WorldEngine.from_abstract_context(packet)

    def _sync_active(self):
        state = self.rolling()
        if state:
            RollingNarrativeStore(self.rolling_path, state).save()

    def assess_readiness(self, volume_id: str | None = None) -> dict[str, Any]:
        """Check whether the project has enough foundation to open the book.

        The check is a qualitative contract.  It requires a stable core world,
        a playable opening region and a first-volume outline that can sustain
        at least six consecutive chapters.  ``known_unknowns`` and
        ``expansion_triggers`` explicitly preserve room for discovery.
        """
        foundation = self.foundation()
        if not foundation:
            return {"ready": False, "missing": ["foundation"], "warnings": [], "checks": {}}
        missing: list[str] = []
        warnings: list[str] = []
        checks: dict[str, bool] = {}
        required = ("world_foundation", "starting_humanities", "world_conflicts", "initial_cast",
                    "reveal_plan", "world_axes", "core_mechanisms", "resource_system",
                    "institutions", "opening_region", "protagonist_links", "known_unknowns",
                    "expansion_triggers", "final_goal", "main_conflict")
        for field_name in required:
            value = foundation.get(field_name)
            present = bool(value) if not isinstance(value, str) else bool(value.strip())
            checks[field_name] = present
            if not present:
                missing.append(field_name)
        mechanisms = foundation.get("core_mechanisms", ())
        for index, item in enumerate(mechanisms if isinstance(mechanisms, list) else ()):
            for field_name in ("definition", "operation", "limits", "cost", "conflict"):
                if not str(item.get(field_name, "")).strip():
                    missing.append(f"core_mechanisms[{index}].{field_name}")
        world_foundation = foundation.get("world_foundation", {})
        for field_name in ("ontology", "geography", "history", "ecology", "society", "culture", "power_structure"):
            if not isinstance(world_foundation, Mapping) or not str(world_foundation.get(field_name, "")).strip():
                missing.append("world_foundation." + field_name)
        humanities = foundation.get("starting_humanities", {})
        for field_name in ("customs", "economy", "daily_life", "beliefs", "taboos", "local_conflict", "protagonist_entry"):
            if not isinstance(humanities, Mapping) or not str(humanities.get(field_name, "")).strip():
                missing.append("starting_humanities." + field_name)
        for index, item in enumerate(foundation.get("world_conflicts", ()) if isinstance(foundation.get("world_conflicts", ()), list) else ()):
            for field_name in ("sides", "root", "stakes", "visible_form", "long_term"):
                if not str(item.get(field_name, "")).strip():
                    missing.append(f"world_conflicts[{index}].{field_name}")
        for index, item in enumerate(foundation.get("initial_cast", ()) if isinstance(foundation.get("initial_cast", ()), list) else ()):
            for field_name in ("role", "relation_to_protagonists", "desire", "knowledge_boundary"):
                if not str(item.get(field_name, "")).strip():
                    missing.append(f"initial_cast[{index}].{field_name}")
        for index, item in enumerate(foundation.get("reveal_plan", ()) if isinstance(foundation.get("reveal_plan", ()), list) else ()):
            for field_name in ("stage", "reveal", "setup", "conceal", "consequence"):
                if not str(item.get(field_name, "")).strip():
                    missing.append(f"reveal_plan[{index}].{field_name}")
        brief = self.brief()
        linked = {str(x.get("character", "")) for x in foundation.get("protagonist_links", ())
                  if isinstance(x, Mapping)}
        if brief:
            absent = [name for name in brief.protagonists if name not in linked]
            if absent:
                missing.append("protagonist_links:" + ",".join(absent))
        rows = self._read(self.volumes_path, [])
        volume = next((x for x in rows if x.get("volume_id") == volume_id), None) if volume_id else (rows[0] if rows else None)
        checks["opening_volume"] = bool(volume)
        if volume is None:
            missing.append("opening_volume")
        else:
            chapters = [x for x in volume.get("chapters", ()) if isinstance(x, Mapping)]
            numbers = sorted(int(x.get("number")) for x in chapters if str(x.get("number", "")).isdigit())
            start, end = int(volume["start_chapter"]), int(volume["end_chapter"])
            continuous = numbers == list(range(start, end + 1))
            checks["volume_outline_contiguous"] = continuous
            if not continuous:
                missing.append("volume_outline_contiguous")
            if len(numbers) < 6:
                missing.append("volume_outline_six_chapters")
            if len(numbers) > 12:
                warnings.append("首卷试规划超过12章，建议先核对前12章的可写性")
        if len(foundation.get("reveal_plan", ())) < 2:
            warnings.append("第一卷世界揭示顺序过短，建议至少安排开篇和卷中两层揭示")
        if not foundation.get("known_unknowns"):
            warnings.append("没有登记有意保留的未知领域")
        if not foundation.get("expansion_triggers"):
            warnings.append("没有登记按剧情触发的扩展条件")
        checks["tag_contract"] = bool(brief and brief.tags and brief.protagonists)
        if not checks["tag_contract"]:
            missing.append("tag_contract")
        return {"ready": not missing, "missing": list(dict.fromkeys(missing)),
                "warnings": list(dict.fromkeys(warnings)), "checks": checks,
                "rule": "核心机制、首卷舞台和连续六章计划齐全后才允许开书"}

    # Keep the familiar Genesis API while routing it to the V3 tables.  This
    # prevents a caller from accidentally falling back to the V1 proposal
    # protocol just because it uses ``propose`` or ``adopt``.
    def current(self):
        with self._db() as db:
            row = db.execute("SELECT version,packet FROM v3_editions ORDER BY version DESC LIMIT 1").fetchone()
        return (int(row[0]), normalize(self.foundation() or json.loads(row[1]))) if row else (0, {})

    def draft(self, ident: str):
        with self._db() as db:
            row = db.execute("SELECT packet FROM v3_drafts WHERE id=?", (ident,)).fetchone()
        if row is None:
            raise KeyError(ident)
        return {"id": ident, **json.loads(row[0])}

    def propose(self, topic, roles, *, variant="v3", revisit=None, **_ignored):
        if revisit is not None:
            raise ValueError("v3_revisit_requires_new_topic")
        return self.convene(topic, roles, variant=variant)

    def adopt(self, ident: str):
        return self.adopt_foundation(ident)

    def history(self):
        with self._db() as db:
            rows = db.execute("""SELECT d.id,d.parent,d.packet,e.version
                                 FROM v3_drafts d LEFT JOIN v3_editions e ON e.source=d.id
                                 ORDER BY d.rowid""").fetchall()
        return [{"id": ident, "parent": parent,
                 "topic": json.loads(packet).get("topic", ""), "adopted": version}
                for ident, parent, packet, version in rows]

    def create_brief(self, *, title: str, tags: Sequence[Mapping[str, Any] | NarrativeTag],
                     narrative_focus: str, protagonists: Sequence[str],
                     secondary_structure: str, target_reader: str, emotional_tone: str,
                     ending_tendency: str, length_policy: str, core_question: str,
                     locked_fields: Sequence[str] = ()) -> CreationBrief:
        """Persist the user-facing work contract before model worldbuilding."""
        parsed = tuple(x if isinstance(x, NarrativeTag) else NarrativeTag.from_dict(x) for x in tags)
        brief = CreationBrief(title, parsed, narrative_focus, tuple(protagonists), secondary_structure,
                              target_reader, emotional_tone, ending_tendency, length_policy,
                              core_question, tuple(locked_fields))
        self._write(self.plan_path, brief.to_dict())
        project_meta_path = self.project / "project.json"
        project_meta = self._read(project_meta_path, {})
        project_meta["active_pipeline"] = "genesis_v3"
        project_meta["creation_mode"] = "original"
        self._write(project_meta_path, project_meta)
        self._audit("brief_created", title=brief.title, tags=[x.id for x in brief.tags])
        return brief

    def _edition_version(self) -> int:
        with self._db() as db:
            latest = db.execute("SELECT version FROM v3_editions ORDER BY version DESC LIMIT 1").fetchone()
        return int(latest[0]) if latest else 0

    def _save_v3_draft(self, packet: Mapping[str, Any], *, parent: int, kind: str):
        ident = sha256(_encode(packet).encode()).hexdigest()
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO v3_drafts VALUES(?,?,?,?)",
                       (ident, parent, kind, _encode(packet)))
        return {"id": ident, **dict(packet)}

    def propose_core(self, topic: str, roles, *, variant: str = "v3-core",
                     request_id: str | None = None) -> dict[str, Any]:
        """Ask MuseMind one bounded world question and save only candidates."""
        brief = self.brief()
        if brief is None:
            raise ValueError("brief_required")
        version = self._edition_version()
        context = {"phase": "core_world_question", "topic": _text(topic, 500),
                   "brief": brief.to_dict(), "foundation": self.foundation(), "edition": version}
        key, muse = self._ask(roles, "muse", "只回答本次一个世界观问题。提出两至四条机制不同的候选。"
                              "每条必须写清运行条件、限制、代价、普通人日常影响和会形成的冲突。"
                              "只讨论当前问题，不扩写完整生态，不生成角色卡，不把候选写成事实。",
                              context, CORE_MUSE_ROUTES, 2400, variant)
        packet = {"parent": version, "kind": "core", "topic": topic,
                  "request_id": request_id, "brief": brief.to_dict(), "muse": muse,
                  "trace": {"muse": key}}
        ident = self._save_v3_draft(packet, parent=version, kind="core")["id"]
        self._audit("core_question_proposed", draft=ident, topic=topic, request_id=request_id)
        return {"id": ident, **packet}

    def integrate_foundation(self, core_id: str, roles, *, variant: str = "v3-foundation") -> dict[str, Any]:
        """Let AuthorMind integrate one accepted discussion into a foundation draft."""
        core = self.draft(core_id)
        if core.get("kind") != "core":
            raise ValueError("core_draft_required")
        version = self._edition_version()
        if int(core.get("parent", -1)) != version:
            raise ValueError("stale_proposal")
        brief = self.brief()
        context = {"phase": "foundation_integration", "topic": core["topic"],
                   "brief": brief.to_dict(), "current_foundation": self.foundation(),
                   "core_candidates": core["muse"], "edition": version}
        key, foundation = self._ask(roles, "author", "只整合已经给出的核心讨论，不再另起世界路线。"
                                     "以用户标签和主角结构为上位约束，建立足以支撑第一卷的基础世界。"
                                     "世界基础、全书终局、主线冲突、人物成长方向、长期伏笔和不可违反规则。"
                                     "world_foundation必须覆盖世界本体、地理、历史、生态、社会、文化和权力结构。"
                                     "starting_humanities必须具体说明主角初始地点的人文、经济、日常、信仰、禁忌和本地冲突。"
                                     "world_conflicts必须列出整体冲突的各方、根源、赌注、表面表现和长期影响。"
                                     "initial_cast必须覆盖开篇会影响主角选择的关键人物及其知情边界。"
                                     "reveal_plan必须安排第一卷如何逐层向读者展开世界，不提前泄露全部真相。"
                                     "world_axes说明世界的主要运行轴，core_mechanisms逐项写定义、运行方式、限制、代价和冲突作用。"
                                     "resource_system说明资源如何产生和分配，institutions说明至少一个能维持日常的权力或组织。"
                                     "opening_region必须足以承载第一卷开头，protagonist_links必须覆盖每位主角。"
                                     "known_unknowns和expansion_triggers要留下可在写作中展开的空间。"
                                     "只写本次核心问题所需的基础，不递归生成无关对象。", context,
                                     AUTHOR_FOUNDATION, 4200, variant)
        packet = {"parent": version, "kind": "foundation", "topic": core["topic"],
                  "request_id": core.get("request_id"), "brief": brief.to_dict(),
                  "muse": {"routes": core["muse"]["routes"], "assets": []},
                  "foundation": foundation, "trace": {"muse": core["trace"]["muse"], "author": key},
                  "core_draft": core_id}
        ident = self._save_v3_draft(packet, parent=version, kind="foundation")["id"]
        self._audit("foundation_proposed", draft=ident, parent=version)
        return {"id": ident, **packet}

    def convene(self, topic: str, roles, *, variant: str = "v3",
                request_id: str | None = None) -> dict[str, Any]:
        """Run the explicit MuseMind → AuthorMind sequence."""
        core = self.propose_core(topic, roles, variant=variant + ".core", request_id=request_id)
        return self.integrate_foundation(core["id"], roles, variant=variant + ".author")

    def adopt_foundation(self, ident: str, *, opening_cards=(), initial_memories=(),
                         initial_relations=None) -> int:
        with self._db() as db:
            row = db.execute("SELECT parent,kind,packet FROM v3_drafts WHERE id=?", (ident,)).fetchone()
            if row is None:
                raise KeyError(ident)
            current = db.execute("SELECT version FROM v3_editions ORDER BY version DESC LIMIT 1").fetchone()
            version = current[0] if current else 0
            already = db.execute("SELECT version FROM v3_editions WHERE source=?", (ident,)).fetchone()
            if already:
                return int(already[0])
            if int(row[0]) != version:
                raise ValueError("stale_proposal")
            packet = json.loads(row[2])
            foundation = packet["foundation"]
            brief = self.brief()
            if brief is None:
                raise ValueError("brief_required")
            rules = list(dict.fromkeys(foundation.get("rules", ())))
            muse_routes = list(packet["muse"].get("routes", ()))
            selected = str(foundation.get("selected_route", ""))
            selected_route = next((route for route in muse_routes
                                   if str(route.get("route_id", "")) == selected), None)
            if selected_route is None and selected.isdigit():
                index = int(selected) - 1
                if 0 <= index < len(muse_routes):
                    selected_route = muse_routes[index]
            stored = {"title": brief.title, "world_overview": foundation["overview"],
                      "world_rules": rules, "ending": foundation["final_goal"],
                      "final_goal": foundation["final_goal"],
                      "main_conflict": foundation["main_conflict"],
                      "world_foundation": foundation.get("world_foundation", {}),
                      "starting_humanities": foundation.get("starting_humanities", {}),
                      "world_conflicts": foundation.get("world_conflicts", ()),
                      "initial_cast": foundation.get("initial_cast", ()),
                      "reveal_plan": foundation.get("reveal_plan", ()),
                      "world_axes": foundation.get("world_axes", ()),
                      "core_mechanisms": foundation.get("core_mechanisms", ()),
                      "resource_system": foundation.get("resource_system", ""),
                      "institutions": foundation.get("institutions", ()),
                      "opening_region": foundation.get("opening_region", {}),
                      "protagonist_links": foundation.get("protagonist_links", ()),
                      "known_unknowns": foundation.get("known_unknowns", ()),
                      "expansion_triggers": foundation.get("expansion_triggers", ()),
                      "character_growth": foundation.get("growth", ()),
                      "foreshadowing": foundation.get("foreshadowing", ()),
                      "themes": [tag.category for tag in brief.tags],
                      "tags": [tag.to_dict() for tag in brief.tags],
                      "selected_route": selected_route,
                      "proposed_assets": packet["muse"].get("assets", ()),
                      "author_rationale": foundation.get("rationale", ""),
                      "proposed_rules": [], "version": version + 1,
                      "initial_volumes": foundation.get("initial_volumes", ())}
            stored = normalize(stored)
            previous = self.foundation()
            if previous and (self.rolling_path.exists() or packet.get("request_id") or
                             any(v.get("chapters") for v in self._read(self.volumes_path, []))):
                stored = deepen(previous, stored)
            else:
                stored.update(opening_cards=list(opening_cards),initial_memories=list(initial_memories))
                if initial_relations is not None:
                    stored["initial_relations"] = list(initial_relations)
            WorldEngine.from_abstract_context(self.world_engine_packet(stored))
            db.execute("INSERT INTO v3_editions VALUES(?,?,?,?)",
                       (version + 1, ident, "foundation", _encode(stored)))
        self._write(self.foundation_path, stored)
        engine_packet = self.world_engine_packet(stored)
        # Validate the exact packet before exposing it to the production side.
        engine = WorldEngine.from_abstract_context(engine_packet)
        self._write(self.root / "world_engine_packet.json", engine_packet)
        self._write(self.root / "world_engine_snapshot.json", {
            "book": engine.state.book, "chapter": 0,
            "entities": {key: {"label": value.label, "kind": value.kind,
                                "components": {item.name: item.value for item in value.components}}
                         for key, value in engine.state.entities.items()},
            "rules": engine_packet["world_rules"], "digest": engine.state.digest(),
            "status": "abstract_foundation_baseline"})
        # The author may provide an initial volume route in the same meeting.
        # Save it as future intent so rolling can begin without inventing a
        # second, conflicting plan.  Chapter rows are still produced later.
        initial_rows = []
        for raw in stored.get("initial_volumes", ()):
            try:
                volume = VolumePlan(volume_id=_text(raw["volume_id"], 48),
                                    title=_text(raw.get("title", raw["volume_id"]), 100),
                                    purpose=_text(raw.get("purpose", ""), 400),
                                    start_chapter=int(raw["start_chapter"]),
                                    end_chapter=int(raw["end_chapter"]),
                                    central_conflict=_text(raw.get("conflict", "未定"), 400))
            except (KeyError, TypeError, ValueError):
                continue
            initial_rows.append(volume.to_dict())
        if initial_rows and not self._read(self.volumes_path, []):
            initial_rows.sort(key=lambda x: int(x["start_chapter"]))
            self._write(self.volumes_path, initial_rows)
        self._write(self.root / "world.json", {"mode": "original", "status": "foundation_adopted",
                                                "overview": stored["world_overview"],
                                                "rules": stored["world_rules"],
                                                "world_foundation": stored["world_foundation"],
                                                "starting_humanities": stored["starting_humanities"],
                                                "world_conflicts": stored["world_conflicts"],
                                                "initial_cast": stored["initial_cast"],
                                                "reveal_plan": stored["reveal_plan"],
                                                "core_mechanisms": stored["core_mechanisms"],
                                                "institutions": stored["institutions"],
                                                "opening_region": stored["opening_region"],
                                                "entities": {},
                                                "relations": [], "needs": [], "facts": []})
        self._sync_active()
        self._audit("foundation_adopted", draft=ident, version=version + 1)
        return version + 1

    def _edition(self):
        version, foundation = self.current()
        if not version:
            raise ValueError("foundation_required")
        return version, foundation

    def set_volume_target(self, *, volume_id: str, title: str, purpose: str,
                          start_chapter: int, end_chapter: int, conflict: str,
                          turning_points: Sequence[str] = (),
                          character_arcs: Sequence[Mapping[str, Any]] = ()) -> VolumePlan:
        """Create or replace a future volume target, without creating facts."""
        self._edition()
        volume = VolumePlan(volume_id=_text(volume_id, 48), title=_text(title, 100),
                            purpose=_text(purpose, 400), start_chapter=int(start_chapter),
                            end_chapter=int(end_chapter), central_conflict=_text(conflict, 400),
                            turning_points=tuple(turning_points), character_arcs=tuple(character_arcs))
        rows = self._read(self.volumes_path, [])
        existing = next((x for x in rows if x["volume_id"] == volume_id), None)
        if existing and existing.get("chapters"):
            if (start_chapter, end_chapter) != (existing["start_chapter"],existing["end_chapter"]):
                raise ValueError("replan_requires_explicit_outline")
            from dataclasses import replace
            volume = replace(volume, chapters=tuple(PlannedChapter(**c) for c in existing["chapters"]))
        rows = [x for x in rows if x.get("volume_id") != volume.volume_id]
        rows.append(volume.to_dict())
        rows.sort(key=lambda x: int(x["start_chapter"]))
        for prior, current in zip(rows, rows[1:]):
            if int(current["start_chapter"]) <= int(prior["end_chapter"]):
                raise ValueError("volume_overlap")
        self._write(self.volumes_path, rows)
        self._sync_active()
        self._audit("volume_target_saved", volume_id=volume.volume_id,
                    start=volume.start_chapter, end=volume.end_chapter)
        return volume

    def save_volume_outline(self, volume_id: str, chapters: Sequence[Mapping[str, Any]]) -> VolumePlan:
        rows = self._read(self.volumes_path, [])
        raw = next((x for x in rows if x.get("volume_id") == volume_id), None)
        if raw is None:
            raise KeyError(volume_id)
        state = self.rolling()
        by_number = {int(c["number"]):c for c in raw.get("chapters", [])}
        protected = state.outline_cursor if state and state.volume_target["volume_id"] == volume_id else 0
        if state and raw["start_chapter"] < state.volume_target["start_chapter"]:
            raise ValueError("completed_volume")
        incoming = set()
        for row in chapters:
            n = int(row["number"])
            if n in incoming:
                raise ValueError("duplicate_outline_chapter")
            incoming.add(n)
            if n >= protected:
                by_number[n] = row
        chapters = [by_number[n] for n in sorted(by_number)]
        planned = tuple(PlannedChapter(
            number=int(x["number"]), objective=_text(x.get("objective", "推进本卷目标"), 300),
            required_events=tuple(x.get("required_events", ())),
            route_constraints=tuple(x.get("route_constraints", ())),
            ending_question=str(x.get("ending_question", "")), cast=tuple(x.get("cast", ())),
            pov_character=str(x.get("pov_character", "")),
            character_goals=tuple(x.get("character_goals", ())),
            relationship_changes=tuple(x.get("relationship_changes", ())),
            scene_anchor=str(x.get("scene_anchor", "")),
            requires_fact=str(x.get("requires_fact", "")),
            fallback_objective=str(x.get("fallback_objective", ""))) for x in chapters)
        volume = VolumePlan(
            volume_id=raw["volume_id"], title=raw["title"], purpose=raw["purpose"],
            start_chapter=int(raw["start_chapter"]), end_chapter=int(raw["end_chapter"]),
            central_conflict=raw["central_conflict"], turning_points=raw.get("turning_points", ()),
            character_arcs=raw.get("character_arcs", ()), chapters=planned)
        if sorted(x.number for x in planned) != list(range(volume.start_chapter, volume.end_chapter + 1)):
            raise ValueError("outline_not_contiguous")
        for index, item in enumerate(rows):
            if item["volume_id"] == volume_id:
                rows[index] = volume.to_dict()
        self._write(self.volumes_path, rows)
        self._sync_active()
        self._audit("volume_outline_saved", volume_id=volume_id, count=len(planned))
        return volume

    def generate_volume_outline(self, volume_id, roles, *, notify=lambda **kw: None):
        """Run the existing segmented planner with an isolated original-book profile."""
        from ..production import BookPlan, QwenProductionClient
        from ..production.volume_outline import generate_volume_outline
        from ..production.state import snapshot_from_kb
        f = normalize(self.foundation())
        targets = self._read(self.volumes_path, [])
        target = next(v for v in targets if v["volume_id"] == volume_id)
        plan = BookPlan.from_dict(dict(f, volumes=[target]))
        state = self.rolling()
        kb = self.knowledge_base()
        head = kb.head()
        snapshot = snapshot_from_kb(kb,branch=kb.MAIN,chapter=head)
        _, views = kb.world_and_actors(chapter=head)
        world = dict(original_actor_views=views,
                     timeline=state.compressed_history if state else [],
                     open_threads=state.open_threads if state else [],
                     audience_profile=state.audience_profile if state else {},
                     boundary={k:f.get(k) for k in ("world_overview","opening_region","world_conflicts",
                                                   "starting_humanities","reveal_plan","foreshadowing")},
                     later_volumes=[v["purpose"] for v in targets if v["start_chapter"]>target["end_chapter"]])
        client = QwenProductionClient(roles,prefix="genesis-outline",advisory_only=True)
        client.single_pass = True
        client.original_book = True
        output = self.root / "outlines" / self._engine_id("volume", volume_id)
        volume,_ = generate_volume_outline(client=client,plan=plan,foundation=f,snapshot=snapshot,
            world_payload=world,muse_rows=[f["selected_route"]] if f.get("selected_route") else [],
            output_dir=output,notify=notify)
        return self.save_volume_outline(volume_id,[x.to_dict() for x in volume.chapters])

    def begin_volume(self, volume_id: str) -> RollingNarrativeState:
        _, foundation = self._edition()
        rows = self._read(self.volumes_path, [])
        raw = next((x for x in rows if x.get("volume_id") == volume_id), None)
        if raw is None:
            raise KeyError(volume_id)
        readiness = self.assess_readiness(volume_id)
        if not readiness["ready"]:
            raise ValueError("foundation_not_ready:" + ",".join(readiness["missing"]))
        state = self.rolling()
        if state and state.volume_target["volume_id"] == volume_id:
            return state
        if state:
            if not state.outline_exhausted() or raw["start_chapter"] <= state.volume_target["start_chapter"]:
                raise ValueError("volume_not_finished")
            state.volume_target = raw
            state.status = "active"
        else:
            state = RollingNarrativeState(book_foundation=foundation, volume_target=raw,
                                          next_chapter=int(raw["start_chapter"]), status="active")
        self.knowledge_base()
        RollingNarrativeStore(self.rolling_path, state).save()
        self._audit("volume_started", volume_id=volume_id, next_chapter=state.next_chapter)
        return state

    def rolling(self) -> RollingNarrativeState | None:
        if not self.rolling_path.exists():
            return None
        state = RollingNarrativeStore.load(self.rolling_path).state
        state.book_foundation = normalize(self.foundation() or state.book_foundation)
        for volume in self._read(self.volumes_path, []):
            if volume["volume_id"] == state.volume_target["volume_id"] and volume.get("chapters"):
                state.volume_target = volume
        return state

    def narrative_slice(self, chapter, *_):
        """ProductionCoordinator provider. Read the current edition for every chapter."""
        state = self.rolling()
        if not state:
            raise ValueError("volume_required")
        packet = state.volume_packet_for_chapter(chapter)
        # Insertions and merges can shift the actual first chapter of a later volume.
        start = state.volume_target["start_chapter"]
        used = sum((row.get("outline_decision") or {}).get("volume_start") == start
                   for row in state.completed_chapters)
        packet["volume_chapter_index"] = used + 1
        packet["is_volume_start"] = not used
        return packet

    def record_result(self, result, *, tag_updates=None, open_threads=(), deepening_requests=()):
        """Mirror a sealed ProductionCoordinator result without appending to the ledger again."""
        if (result.committed_version != result.chapter or not result.draft
                or not result.plan or not result.compression
                or not self.knowledge_base().matches_source(result.chapter, result.draft)):
            raise ValueError("uncommitted_chapter_result")
        return self.record_chapter(result.chapter, compression=result.compression,
                                   plan_metadata=result.plan.to_dict(), reader_profile=result.audience_profile,
                                   tag_updates=tag_updates, open_threads=open_threads,
                                   deepening_requests=deepening_requests)

    def record_chapter(self, chapter: int, *, compression: Mapping[str, Any],
                       tag_updates=None, open_threads=(), deepening_requests=(),
                       plan_metadata=None, objective="", reader_profile=None,
                       draft=None, entries=()) -> RollingNarrativeState:
        """Commit verified entries, or mirror an existing production commit.

        Compression-only calls remain observations, never forged source chapters.
        The rolling file is the final commit marker. Prior effects are replay safe.
        """
        chapter = int(chapter)
        state = self.rolling()
        if state is None:
            raise ValueError("volume_required")
        entries = tuple(entries)
        if entries and not draft:
            raise ValueError("chapter_text_required")
        if compression.get("chapter", chapter) != chapter:
            raise ValueError("compression_chapter")
        meta = dict(plan_metadata or {})
        data = dict(chapter=chapter,compression=dict(compression),tag_updates=tag_updates or {},
                    open_threads=list(open_threads),deepening_requests=list(deepening_requests),
                    plan_metadata=meta,objective=objective,reader_profile=reader_profile,
                    source=sha256(draft.encode()).hexdigest() if draft is not None else None,
                    entries_hash=sha256(_encode([_plain(e) for e in entries]).encode()).hexdigest())
        fingerprint = sha256(_encode(data).encode()).hexdigest()
        previous = next((x for x in state.completed_chapters if x["chapter"] == chapter), None)
        if previous:
            if previous.get("commit_hash") != fingerprint:
                raise ValueError("chapter_already_sealed")
            return state
        if chapter != state.next_chapter:
            raise ValueError("rolling_chapter_gap")
        if state.outline_exhausted():
            raise ValueError("volume_finished")
        # Validate all user-supplied updates before reserving this chapter.
        if tag_updates:
            self._tag_changes(tag_updates, chapter)
        for req in data["deepening_requests"]:
            WorldDeepeningRequest("validation",chapter,str(req.get("requester","chapter")),
                                  req.get("topic",""),req.get("reason",""),req.get("required_for","后续章节"))
        kb = self.knowledge_base()
        pending = self.root / "pending_commit.json"
        prior = self._read(pending, {})
        if prior.get("chapter") == chapter and prior.get("fingerprint") != fingerprint:
            raise ValueError("pending_commit_conflict")
        if draft is not None:
            kb.append(chapter,draft,entries,expected=chapter-1)
        elif kb.head() not in (0,chapter):
            raise ValueError("knowledge_head_mismatch")
        journal = dict(chapter=chapter, fingerprint=fingerprint, data=data, knowledge_head=kb.head(),
                       volume_id=state.volume_target["volume_id"])
        self._write(pending, journal)
        return self._finish_commit(state, journal)

    def recover_pending(self):
        """Finish an interrupted handoff locally. No inference, no invented ledger rows."""
        pending = self.root / "pending_commit.json"
        journal = self._read(pending, None)
        state = self.rolling()
        if journal is None:
            return state
        data = journal["data"]
        fingerprint = sha256(_encode(data).encode()).hexdigest()
        if (not state or fingerprint != journal["fingerprint"]
                or journal["chapter"] != data["chapter"]):
            raise ValueError("pending_commit_conflict")
        previous = next((x for x in state.completed_chapters if x["chapter"] == data["chapter"]), None)
        if previous and previous.get("commit_hash") == fingerprint:
            pending.unlink(missing_ok=True)
            return state
        if (data["chapter"] != state.next_chapter or state.volume_target["volume_id"] != journal["volume_id"]
                or self.knowledge_base().head() != journal["knowledge_head"]):
            raise ValueError("pending_commit_conflict")
        return self._finish_commit(state, journal)

    def _finish_commit(self, state, journal):
        data = journal["data"]
        chapter, meta = data["chapter"], data["plan_metadata"]
        if data["tag_updates"]:
            self.update_tags(data["tag_updates"], chapter=chapter)
        for req in data["deepening_requests"]:
            self.request_world_deepening(chapter=chapter, requester=str(req.get("requester","chapter")),
                topic=req["topic"], reason=req["reason"], required_for=req.get("required_for","后续章节"))
        state.book_foundation = normalize(self.foundation())
        state.record_commit(chapter=chapter, compression=data["compression"],
                            objective=data["objective"] or meta.get("objective",""), reader_profile=data["reader_profile"],
                            ending_question=meta.get("ending_question",""), plan_metadata=meta,
                            open_threads=data["open_threads"])
        state.completed_chapters[-1]["commit_hash"] = journal["fingerprint"]
        RollingNarrativeStore(self.rolling_path, state).save()
        (self.root / "pending_commit.json").unlink(missing_ok=True)
        self._audit("chapter_observed", chapter=chapter,events=list(data["compression"].get("events", ())))
        return state

    def request_world_deepening(self, *, chapter: int, requester: str, topic: str,
                                reason: str, required_for: str) -> WorldDeepeningRequest:
        """Open an explicit world-design meeting request from production."""
        request_id = sha256(_encode([self.book, chapter, requester, topic, reason]).encode()).hexdigest()[:24]
        request = WorldDeepeningRequest(request_id, int(chapter), requester, topic, reason, required_for)
        path = self.root / "world_deepening_requests.jsonl"
        rows = []
        if path.exists():
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not any(row.get("request_id") == request_id for row in rows):
            rows.append(request.to_dict())
            self._save_requests(path, rows)
        self._audit("world_deepening_requested", request_id=request_id, chapter=chapter,
                    requester=requester, topic=topic)
        return request

    @staticmethod
    def _save_requests(path, rows):
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        tmp.replace(path)

    def world_deepening_requests(self, *, status: str | None = None) -> list[dict[str, Any]]:
        path = self.root / "world_deepening_requests.jsonl"
        if not path.exists():
            return []
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [row for row in rows if status is None or row.get("status") == status]

    def resolve_world_deepening(self, request_id: str, *, status: str = "resolved", note: str = ""):
        if status not in {"resolved", "deferred", "in_meeting"}:
            raise ValueError("deepening_status")
        path = self.root / "world_deepening_requests.jsonl"
        rows = self.world_deepening_requests()
        found = False
        for row in rows:
            if row.get("request_id") == request_id:
                row["status"] = status
                row["resolution"] = str(note or "")[:500]
                found = True
        if not found:
            raise KeyError(request_id)
        self._save_requests(path, rows)
        self._audit("world_deepening_resolved", request_id=request_id, status=status)

    def _tag_changes(self, updates, chapter):
        foundation = self.foundation()
        if not foundation:
            raise ValueError("foundation_required")
        tags = {x["id"]: NarrativeTag.from_dict(x) for x in foundation.get("tags", ())}
        for ident, change in updates.items():
            if ident not in tags:
                raise KeyError(ident)
            old = tags[ident]
            if chapter and f"第{chapter}章" in old.evidence:
                continue
            tags[ident] = NarrativeTag(id=old.id, category=old.category, promise=old.promise,
                                       scope=old.scope, direction=str(change.get("direction", old.direction)),
                                       status=str(change.get("status", old.status)),
                                       evidence=old.evidence + ((f"第{chapter}章" if chapter else "更新"),
                                                                str(change.get("evidence", "观察到进展"))))
        foundation["tags"] = [x.to_dict() for x in tags.values()]
        return foundation

    def update_tags(self, updates, *, chapter=None):
        foundation = self._tag_changes(updates, chapter)
        self._write(self.foundation_path, foundation)
        self._sync_active()
        self._audit("tag_progress_updated", chapter=chapter, tags=list(updates))

    def revise_targets(self, changes: Mapping[str, Any], *, reason: str, actor: str = "author"):
        """Revise only future intent. User-locked brief fields cannot be changed."""
        foundation = self.foundation()
        brief = self.brief()
        if not foundation or not brief:
            raise ValueError("foundation_required")
        for key in changes:
            if key in brief.locked_fields:
                raise ValueError("locked_field:" + key)
        before = {key: foundation.get(key) for key in changes}
        foundation.update({key: value for key, value in changes.items()})
        if "final_goal" in changes or "ending" in changes:
            foundation["ending"] = foundation["final_goal"] = changes.get("final_goal", changes.get("ending"))
        foundation = normalize(foundation)
        foundation["revision_reason"] = _text(reason, 500)
        foundation["revision_actor"] = _text(actor, 80)
        history = self._read(self.root / "target_revisions.jsonl", [])
        history.append({"reason": reason, "actor": actor, "before": before, "changes": dict(changes)})
        self._write(self.foundation_path, foundation)
        self._write(self.root / "target_revisions.jsonl", history)
        self._sync_active()
        self._audit("future_targets_revised", actor=actor, reason=reason, fields=list(changes))
        return foundation

    def completion_report(self) -> dict[str, Any]:
        foundation = self.foundation()
        if not foundation:
            return {"status": "not_started", "tags": []}
        tags = [NarrativeTag.from_dict(x) for x in foundation.get("tags", ())]
        goals = [x for x in tags if x.scope in {"core", "goal", "tone"}]
        pending = [x.id for x in goals if x.status not in {"met"}]
        return {"status": "ready_to_close" if not pending else "in_progress",
                "pending_tags": pending, "met_tags": [x.id for x in goals if x.status == "met"],
                "setting_tags": [x.id for x in tags if x.scope == "setting"],
                "basis": "作者依据成稿与读者反馈作出的标签判断"}

    def close_book(self, *, reason: str, author_decision: str = "close"):
        if author_decision not in {"close", "continue"}:
            raise ValueError("author_decision")
        report = self.completion_report()
        self._write(self.root / "book_status.json", {"status": "closed" if author_decision == "close" else "active",
                                                       "reason": _text(reason, 500), "report": report})
        self._audit("book_closed" if author_decision == "close" else "book_continued", reason=reason)


__all__ = ["NarrativeTag", "CreationBrief", "WorldDeepeningRequest", "GenesisV3",
           "MUSE_ROUTES", "CORE_MUSE_ROUTES", "AUTHOR_FOUNDATION"]
