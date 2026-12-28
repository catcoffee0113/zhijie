"""Genesis V4: Multi-round incremental genesis, object compilation, author-led deepening & crash recovery.

Builds directly on ``GenesisV3`` (retaining ``folder = "genesis_v3"`` and all V3/continuation
contracts) while adding:
- M1: Bounded ``Muse -> Actor -> Reader(Audience) -> Author`` per-issue discussion with
  Reader/Actor isolation, budgeted sub-issue recursion, step-level resume, and deterministic
  foundation assembly.
- M2: 3-packet 4B Binder compilation into versioned ``WorldDefinition`` + dual T0/sandbox
  projections without premature ``KnowledgeBase`` freezing.
- M3: ``AuthorMind``-initiated ``world_requests`` via ``QwenProductionClient.plan``, dynamic
  ``outline_id`` due-point recalculation, immediate pre-writer deepening, ``WorldDelta``
  whitelist quarantine, and epistemic disclosure filtering.
- M4: SQLite-staged release journal (``v4_patches``) with idempotent replay and self-healing
  reader reconciliation on reopen.
"""
from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from typing import Any, Callable, Mapping, Sequence

from ..knowledge197 import KnowledgeBase
from ..production.narrative import PlannedChapter, RollingNarrativeStore, VolumePlan
from ..world196 import WorldEngine
from .bridge import normalize, person_id, project_current, seed_records
from .compiler import compile_opening_world
from .definitions import (
    WorldDefinition,
    build_live_object_world,
    run_sandbox_trial,
    run_shortage_analysis,
)
from .deepening import (
    bind_world_request,
    recalculate_request_schedule,
    run_deepening_meeting,
    validate_and_build_world_delta_patch,
)
from .discussion import (
    AuthorDecision,
    Issue,
    PHASE_ALLOWED_SCOPES,
    ask_audience_compat,
    assemble_foundation_from_decisions,
    assess_stage1_readiness,
    build_initial_issues,
    compute_dedup_key,
    rank_blocking_questions,
    select_upstream_context,
)
from .schemas import (
    AUTHOR_DECISION_SCHEMA,
    ISSUE_ACTOR_SCHEMA,
    ISSUE_MUSE_SCHEMA,
    ISSUE_READER_SCHEMA,
)
from .studio import _encode
from .v3 import CreationBrief, GenesisV3, NarrativeTag, _text


PHASE_INSTRUCTIONS: dict[str, dict[str, str]] = {
    "world_operation": {
        "muse": (
            "你是4B创世创意模型（议题1：世界运行规律）。围绕简报与种子提出2至4条机制真正不同的候选路线；"
            "写清触发条件、运行边界、代价、可见征兆以及无主角介入时世界的自然流转。"
        ),
        "actor": (
            "你是4B利益与行为推演模型（议题1：当地生计视角）。从至少两类不同处境的普通居民角度，"
            "检验各候选机制对生计的影响、可钻漏洞或反例，以及谁承担代价。"
        ),
        "audience": (
            "你是4B读者体验评估模型（议题1）。仅阅读简报与Muse候选，指出最想看到的可感知场面、"
            "沦为设定说明书的风险，以及让主角作出真实选择还缺什么条件。"
        ),
        "author": (
            "你是9B总作者（议题1：确定世界运行规律与历史基座）。必须引用并回应Muse、Actor、Reader三方建议，"
            "说明采纳与舍弃理由。本阶段只允许产出 world_overview、world_rules、world_foundation"
            "（通过 details 填齐 ontology/geography/history/ecology）、world_axes、core_mechanisms"
            "（通过 details 填齐 mechanism_id/definition/operation/limits/cost/conflict）及 local_constraint。"
            "未决核心漏洞放入 blocking_questions，远方背景放入 deferred。"
        ),
    },
    "society_operation": {
        "muse": (
            "你是4B创世创意模型（议题2：资源分配与社会运行）。在已采纳的世界规律之上，提出2至4种资源分配、"
            "通行或凭据制度候选，说明紧缺时的摩擦成本与民间自发应对。"
        ),
        "actor": (
            "你是4B利益与行为推演模型（议题2：套利与囤积反例）。分别代表散户居民、行商/大户与基层执事，"
            "推演他们如何利用候选制度囤积套利、转嫁损失或规避义务，给出具体可执行反例。"
        ),
        "audience": (
            "你是4B读者体验评估模型（议题2）。仅看已采纳结论与Muse社会制度候选，指出最具烟火气与冲突张力的场面、"
            "制度乏味风险以及影响角色抉择的缺口。"
        ),
        "author": (
            "你是9B总作者（议题2：确定资源制度与结构性冲突）。综合三方建议，重点回应Actor提出的套利/囤积反例。"
            "本阶段只允许产出 resource_system、institutions（name/role/authority/impact）、"
            "world_foundation（补充 society/culture/power_structure）、world_conflicts"
            "（conflict_id/sides/root/stakes/visible_form/long_term）、world_rules 及 local_constraint。"
            "若制度存在影响开篇选择的兑付或边界缺口，列入 blocking_questions（foundation_blocker/opening_blocker）；"
            "远方集市或后卷制度一律列入 deferred 或 distant_future，不在此刻展开。"
        ),
    },
    "characters_direction": {
        "muse": (
            "你是4B创世创意模型（议题3：人物支点与全书方向）。结合已采纳的世界与社会冲突，提出2至4种主角介入冲突的方式、"
            "双主角差异化支点以及与核心命题挂钩的长线取舍方向。"
        ),
        "actor": (
            "你是4B角色立场推演模型（议题3：主角个体视角）。仅基于当前单人可见的出身技能、个人愿望与不愿失去之物，"
            "推演本人面对当前社会制度时的真实行动倾向、顾虑与底线，不得读取其他主角的私密动机。"
        ),
        "audience": (
            "你是4B读者体验评估模型（议题3）。评估主角关系张力、标签兑现节奏、成长弧线吸引力及长线悬念缺口。"
        ),
        "author": (
            "你是9B总作者（议题3：确定主角支点、全书终局方向与分卷路线）。回应三方意见，保护用户锁定项。"
            "本阶段只允许产出 protagonist_links（character/position/resources/lacks/obligation，确保主角条件有实质差异）、"
            "character_growth（character/direction/pressure）、final_goal、main_conflict、foreshadowing、"
            "tag_directions、initial_volumes（volume_id/title/purpose/start_chapter/end_chapter/conflict，卷长按叙事自然决定）及 world_rules。"
        ),
    },
    "opening_region": {
        "muse": (
            "你是4B创世创意模型（议题4：开场地区与第一卷揭示）。围绕首卷目标提出2至4种开场舞台布局、路线阻碍、"
            "日常烟火与首卷关键抉择设计。"
        ),
        "actor": (
            "你是4B地方人物推演模型（议题4：开场地区在场方）。从开场地区关键配角与在场主角的有限知情边界出发，"
            "推演各方在首卷开篇的具体盘算、误判与摩擦。"
        ),
        "audience": (
            "你是4B读者体验评估模型（议题4）。检查开篇三章是否既有日常质感又有迫近压力，指出信息过载风险与揭示节奏建议。"
        ),
        "author": (
            "你是9B总作者（议题4：确定开场舞台、关键配角知情边界与逐层揭示计划）。整合已采纳规则（含子议题补丁），"
            "让首卷选择真正受既有规则约束。本阶段只允许产出 opening_region（name/normal_life/conflict/routes/boundaries）、"
            "starting_humanities（填齐 customs/economy/daily_life/beliefs/taboos/local_conflict/protagonist_entry）、"
            "initial_cast（character/role/relation_to_protagonists/desire/knowledge_boundary）、"
            "reveal_plan（至少两层 stage/reveal/setup/conceal/consequence）、local_constraint 及 world_rules。"
            "把远方未展开区域登记进 deferred 作为按需扩展触发项。"
        ),
    },
    "sub_issue": {
        "muse": (
            "你是4B创世创意模型（阻塞子议题）。仅针对当前一条具体机制/制度漏洞提出2至4种可落地的修补方案与代价。"
        ),
        "actor": (
            "你是4B利益反例推演模型（阻塞子议题）。检验各修补方案是否真正堵住了套利或行动死锁，指出剩余边界与代价承担者。"
        ),
        "audience": (
            "你是4B读者体验评估模型（阻塞子议题）。只看当前争议与Muse修补候选，判断哪条规则最直观好懂且能制造戏剧性两难。"
        ),
        "author": (
            "你是9B总作者（阻塞子议题裁决）。只补齐父议题缺失的这一条局部规则、机制限制或机构边界，"
            "在 resolved_ids 中标明解决的问题，不重开整轮，不扩写远方无关设定。"
        ),
    },
}


class GenesisV4(GenesisV3):
    """Next-generation original-fiction service compatible with GenesisV3 layout."""

    folder = "genesis_v3"
    extra_roles = ("binder",)
    v4_schema_version = 1

    def __init__(self, project):
        super().__init__(project)
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS v4_meta(
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v4_runs(
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    seed TEXT NOT NULL,
                    extra_budget INTEGER NOT NULL,
                    extra_used INTEGER NOT NULL,
                    packet TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v4_issues(
                    run_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    issue_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    packet TEXT NOT NULL,
                    PRIMARY KEY(run_id, issue_id)
                );
                CREATE TABLE IF NOT EXISTS v4_steps(
                    run_id TEXT NOT NULL,
                    issue_id TEXT NOT NULL,
                    role_slot TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    input_digest TEXT NOT NULL,
                    cache_key TEXT NOT NULL,
                    input_refs TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    PRIMARY KEY(run_id, issue_id, role_slot)
                );
                CREATE TABLE IF NOT EXISTS v4_step_revisions(
                    run_id TEXT NOT NULL,
                    issue_id TEXT NOT NULL,
                    role_slot TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    PRIMARY KEY(run_id, issue_id, role_slot)
                );
                CREATE TABLE IF NOT EXISTS v4_decisions(
                    run_id TEXT NOT NULL,
                    issue_id TEXT NOT NULL,
                    decision_id TEXT NOT NULL,
                    input_digest TEXT NOT NULL,
                    packet TEXT NOT NULL,
                    PRIMARY KEY(run_id, issue_id)
                );
                CREATE TABLE IF NOT EXISTS v4_opening_drafts(
                    id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    parent_edition INTEGER NOT NULL,
                    packet TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v4_definitions(
                    definition_version INTEGER PRIMARY KEY,
                    edition INTEGER NOT NULL,
                    effective_chapter INTEGER NOT NULL,
                    packet TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v4_requests(
                    request_id TEXT PRIMARY KEY,
                    dedup_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    packet TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS v4_patches(
                    patch_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    parent_edition INTEGER NOT NULL,
                    target_edition INTEGER NOT NULL,
                    definition_version INTEGER NOT NULL,
                    effective_chapter INTEGER NOT NULL,
                    affected_outlines TEXT NOT NULL,
                    commit_state TEXT NOT NULL,
                    quarantined TEXT NOT NULL,
                    bundle TEXT NOT NULL,
                    UNIQUE(request_id, parent_edition)
                );
                """
            )
            db.execute(
                "INSERT OR IGNORE INTO v4_meta VALUES(?, ?)",
                ("schema_version", str(self.v4_schema_version)),
            )
        self._reconcile_releases()
        if (self.root / "pending_commit.json").exists():
            self.recover_pending()
        self._recover_handoffs()

    # ------------------------------------------------------------------
    # M4: Crash-recoverable release journal & reader consistency
    # ------------------------------------------------------------------

    def _export_patch_bundle(self, patch_id: str, bundle: Mapping[str, Any]) -> None:
        """Deterministically materialize staged SQLite release snapshots to JSON files."""
        if "foundation" in bundle:
            self._write(self.foundation_path, bundle["foundation"])
        if "volumes" in bundle and bundle["volumes"] is not None:
            self._write(self.volumes_path, bundle["volumes"])
        if "world" in bundle:
            self._write(self.root / "world.json", bundle["world"])
        if "engine_packet" in bundle:
            self._write(self.root / "world_engine_packet.json", bundle["engine_packet"])
        if "engine_snapshot" in bundle:
            self._write(self.root / "world_engine_snapshot.json", bundle["engine_snapshot"])

        if self.rolling_path.exists() and "foundation" in bundle:
            state = RollingNarrativeStore.load(self.rolling_path).state
            state.book_foundation = normalize(bundle["foundation"])
            for vol in bundle.get("volumes") or ():
                if vol.get("volume_id") == state.volume_target.get("volume_id") and vol.get("chapters"):
                    state.volume_target = vol
            RollingNarrativeStore(self.rolling_path, state).save()

        req_res = bundle.get("request_resolution")
        if isinstance(req_res, Mapping) and req_res.get("request_id"):
            req_path = self.root / "world_deepening_requests.jsonl"
            if req_path.exists():
                rows = self.world_deepening_requests()
                changed = False
                for row in rows:
                    if row.get("request_id") == req_res["request_id"] and row.get("status") != req_res["status"]:
                        row["status"] = req_res["status"]
                        row["resolution"] = str(req_res.get("note", ""))[:500]
                        changed = True
                if changed:
                    self._save_requests(req_path, rows)

        with self._db() as db:
            db.execute(
                "UPDATE v4_patches SET commit_state='published' WHERE patch_id=?",
                (patch_id,),
            )

    def _reconcile_releases(self) -> int:
        """Replay any SQLite-committed release bundle interrupted before JSON export finished."""
        with self._db() as db:
            pending = db.execute(
                "SELECT patch_id, bundle FROM v4_patches WHERE commit_state != 'published' ORDER BY target_edition ASC"
            ).fetchall()
        for patch_id, raw_bundle in pending:
            self._export_patch_bundle(str(patch_id), json.loads(raw_bundle))
        return len(pending)

    def foundation(self) -> dict[str, Any] | None:
        self._reconcile_releases()
        return super().foundation()

    def current(self):
        self._reconcile_releases()
        return super().current()

    def rolling(self):
        self._reconcile_releases()
        return super().rolling()

    def active_definition(self, *, chapter: int | None = None) -> WorldDefinition | None:
        """Return the latest active ``WorldDefinition`` (or the one effective at ``chapter``)."""
        self._reconcile_releases()
        with self._db() as db:
            if chapter is None:
                row = db.execute(
                    "SELECT packet FROM v4_definitions ORDER BY definition_version DESC LIMIT 1"
                ).fetchone()
            else:
                row = db.execute(
                    "SELECT packet FROM v4_definitions WHERE effective_chapter <= ? "
                    "ORDER BY definition_version DESC LIMIT 1",
                    (int(chapter),),
                ).fetchone()
                if row is None:
                    row = db.execute(
                        "SELECT packet FROM v4_definitions ORDER BY definition_version ASC LIMIT 1"
                    ).fetchone()
        if row is None:
            return None
        definition = WorldDefinition.from_dict(json.loads(row[0]))
        if not definition.staged_entities:
            return definition
        # A debut is a fact about a chapter, never a mutation of an older definition.
        kb = self.knowledge_base()
        at = kb.head() if chapter is None else min(chapter, kb.head())
        live = kb.view(chapter=at, story=2**63-1, role="world").entities
        debuted = {i:card for i,card in definition.staged_entities.items() if i in live}
        if not debuted:
            return definition
        return replace(definition, entities={**definition.entities, **debuted},
                       staged_entities={i:card for i,card in definition.staged_entities.items()
                                        if i not in debuted})

    def version_triple(self) -> dict[str, int]:
        """Keep ``definition_version``, ``committed_chapter`` and ``story_clock`` explicitly separate."""
        defn = self.active_definition()
        kb_dir = self.root / "knowledge"
        if kb_dir.exists() and self.foundation():
            kb = self.knowledge_base()
            committed = kb.head()
            story = kb.story_head()
        else:
            committed = 0
            story = 0
        return {
            "definition_version": defn.definition_version if defn else 0,
            "committed_chapter": committed,
            "story_clock": story,
        }

    def patches(self) -> list[dict[str, Any]]:
        """Inspect recorded release patches and any quarantined delta fields."""
        self._reconcile_releases()
        with self._db() as db:
            rows = db.execute(
                "SELECT patch_id, request_id, parent_edition, target_edition, definition_version, "
                "effective_chapter, affected_outlines, commit_state, quarantined "
                "FROM v4_patches ORDER BY target_edition ASC"
            ).fetchall()
        return [
            {
                "patch_id": pid,
                "request_id": rid,
                "parent_edition": int(p_ed),
                "target_edition": int(t_ed),
                "definition_version": int(d_ver),
                "effective_chapter": int(eff_ch),
                "affected_outlines": json.loads(aff),
                "commit_state": state,
                "quarantined": json.loads(quar),
            }
            for pid, rid, p_ed, t_ed, d_ver, eff_ch, aff, state, quar in rows
        ]

    # ------------------------------------------------------------------
    # Brief & M1: Issue-driven multi-round incremental genesis
    # ------------------------------------------------------------------

    def create_brief(
        self,
        *,
        title: str,
        tags: Sequence[Mapping[str, Any] | NarrativeTag],
        narrative_focus: str,
        protagonists: Sequence[str],
        secondary_structure: str,
        target_reader: str,
        emotional_tone: str,
        ending_tendency: str,
        length_policy: str,
        core_question: str,
        locked_fields: Sequence[str] = (),
        protagonist_seeds: Mapping[str, Mapping[str, Any]] | None = None,
        desired_experiences: Sequence[str] = (),
    ) -> CreationBrief:
        brief = super().create_brief(
            title=title,
            tags=tags,
            narrative_focus=narrative_focus,
            protagonists=protagonists,
            secondary_structure=secondary_structure,
            target_reader=target_reader,
            emotional_tone=emotional_tone,
            ending_tendency=ending_tendency,
            length_policy=length_policy,
            core_question=core_question,
            locked_fields=locked_fields,
        )
        ext = {
            "schema_version": self.v4_schema_version,
            "protagonist_seeds": {
                str(k): dict(v) for k, v in (protagonist_seeds or {}).items() if isinstance(v, Mapping)
            },
            "desired_experiences": [str(x).strip() for x in desired_experiences if str(x).strip()],
        }
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO v4_meta VALUES(?, ?)", ("brief_extensions", _encode(ext)))
        return brief

    def _brief_extensions(self) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute("SELECT value FROM v4_meta WHERE key='brief_extensions'").fetchone()
        return json.loads(row[0]) if row else {"protagonist_seeds": {}, "desired_experiences": []}

    def start_genesis(self, seed: Any = "", extra_budget: int = 2) -> dict[str, Any]:
        """Create a resumable incremental genesis discussion session without touching KB."""
        self._project()
        brief = self.brief()
        if brief is None:
            raise ValueError("brief_required")
        if type(extra_budget) is not int or extra_budget < 0:
            raise ValueError("invalid_extra_budget")

        seed_payload = seed if isinstance(seed, str) else _encode(seed)
        ext = self._brief_extensions()
        initial_issues = build_initial_issues()
        nonce_row = _encode([self.book, brief.to_dict(), seed_payload, extra_budget])
        with self._db() as db:
            existing_count = db.execute("SELECT COUNT(*) FROM v4_runs").fetchone()[0]
        run_id = "run_" + sha256(f"{nonce_row}:{existing_count}".encode("utf-8")).hexdigest()[:16]

        run_packet = {
            "schema_version": self.v4_schema_version,
            "id": run_id,
            "book": self.book,
            "status": "initialized",
            "seed": seed,
            "extra_budget": extra_budget,
            "extra_used": 0,
            "brief": brief.to_dict(),
            "protagonist_seeds": ext.get("protagonist_seeds", {}),
            "desired_experiences": ext.get("desired_experiences", []),
            "deferred_triggers": [],
            "unresolved_gaps": [],
            "deduplicated_questions": [],
            "quarantined_locks": [],
            "decision_trace": [],
            "stage1_readiness": None,
            "assembled_foundation": None,
        }
        with self._db() as db:
            db.execute(
                "INSERT INTO v4_runs VALUES(?,?,?,?,?,?)",
                (run_id, "initialized", str(seed_payload), extra_budget, 0, _encode(run_packet)),
            )
            for seq, issue in enumerate(initial_issues, 1):
                db.execute(
                    "INSERT INTO v4_issues VALUES(?,?,?,?,?)",
                    (run_id, seq, issue.id, issue.status, _encode(issue.to_dict())),
                )
        self._audit("v4_genesis_started", run_id=run_id, extra_budget=extra_budget)
        return self.genesis_run(run_id)

    def genesis_run(self, run_id: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                "SELECT status, extra_budget, extra_used, packet FROM v4_runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if row is None:
                raise KeyError(run_id)
            issue_rows = db.execute(
                "SELECT packet FROM v4_issues WHERE run_id=? ORDER BY seq ASC",
                (run_id,),
            ).fetchall()
            decision_rows = db.execute(
                "SELECT issue_id, packet FROM v4_decisions WHERE run_id=?",
                (run_id,),
            ).fetchall()
        packet = json.loads(row[3])
        packet["status"] = row[0]
        packet["extra_budget"] = int(row[1])
        packet["extra_used"] = int(row[2])
        issues_list = [json.loads(r[0]) for r in issue_rows]
        decisions_by_issue = {r[0]: json.loads(r[1]) for r in decision_rows}
        packet["issues"] = issues_list
        packet["decisions"] = [
            decisions_by_issue[i["id"]] for i in issues_list if i["id"] in decisions_by_issue
        ]
        return packet

    def _step_revision(self, run_id: str, issue_id: str, role_slot: str) -> int:
        with self._db() as db:
            row = db.execute(
                "SELECT revision FROM v4_step_revisions WHERE run_id=? AND issue_id=? AND role_slot=?",
                (run_id, issue_id, role_slot),
            ).fetchone()
        return int(row[0]) if row else 0

    def _run_or_resume_step(
        self,
        *,
        run_id: str,
        issue: Issue,
        role: str,
        role_slot: str,
        instruction: str,
        input_packet: Mapping[str, Any],
        input_refs: Sequence[str],
        schema: Mapping[str, Any],
        limit: int,
        roles: Any,
        notify: Callable[..., None],
    ) -> tuple[str, Any]:
        revision = self._step_revision(run_id, issue.id, role_slot)
        spec = getattr(roles, "spec", {})
        routes = spec.get("routes", {})
        route = routes.get(role, routes.get("reader") if role == "audience" else None)
        input_digest = sha256(_encode([input_packet, schema, revision, instruction, limit,
                                      route, spec.get("seed"), spec.get("temperature")]).encode("utf-8")).hexdigest()
        with self._db() as db:
            saved = db.execute(
                "SELECT revision, input_digest, cache_key, output_json FROM v4_steps "
                "WHERE run_id=? AND issue_id=? AND role_slot=?",
                (run_id, issue.id, role_slot),
            ).fetchone()
        if saved and int(saved[0]) == revision and str(saved[1]) == input_digest:
            cache_key = str(saved[2])
            notify(
                run_id=run_id,
                issue_id=issue.id,
                phase=issue.phase,
                role=role,
                status="step_resumed",
                input_refs=list(input_refs),
                artifact_id=cache_key,
            )
            return cache_key, json.loads(saved[3])

        notify(
            run_id=run_id,
            issue_id=issue.id,
            phase=issue.phase,
            role=role,
            status="request_started",
            input_refs=list(input_refs),
            artifact_id="",
        )
        variant = f"v4.{run_id[:10]}.{issue.id}.{role_slot}.r{revision}"
        if role == "audience":
            cache_key, output = ask_audience_compat(
                self._ask, roles, instruction, input_packet, schema, limit, variant
            )
        else:
            cache_key, output = self._ask(
                roles, role, instruction, input_packet, schema, limit, variant
            )
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO v4_steps VALUES(?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    issue.id,
                    role_slot,
                    revision,
                    input_digest,
                    cache_key,
                    _encode(list(input_refs)),
                    _encode(output),
                ),
            )
        notify(
            run_id=run_id,
            issue_id=issue.id,
            phase=issue.phase,
            role=role,
            status="reply_saved",
            input_refs=list(input_refs),
            artifact_id=cache_key,
        )
        return cache_key, output

    def invalidate_step(self, run_id: str, issue_id: str, role: str) -> dict[str, Any]:
        """Invalidate a role step (e.g., replacing an Actor counterexample) and only dependent decisions.

        Independent upstream issues and independent sibling steps (e.g. ``audience`` when
        ``actor`` changes) remain intact and are reused without re-calling models.
        """
        run = self.genesis_run(run_id)
        issues_by_id = {row["id"]: Issue.from_dict(row) for row in run["issues"]}
        if issue_id not in issues_by_id:
            raise KeyError(issue_id)

        # Find transitive downstream issues that depend on issue_id.
        affected_issues: set[str] = {issue_id}
        changed = True
        while changed:
            changed = False
            for cid, cissue in issues_by_id.items():
                if cid in affected_issues:
                    continue
                if cissue.parent_id in affected_issues or any(d in affected_issues for d in cissue.depends_on):
                    affected_issues.add(cid)
                    changed = True

        spawned_sub_issues = {
            cid for cid in affected_issues
            if cid != issue_id and issues_by_id[cid].parent_id in affected_issues
        }

        with self._db() as db:
            step_rows = db.execute(
                "SELECT role_slot FROM v4_steps WHERE run_id=? AND issue_id=?",
                (run_id, issue_id),
            ).fetchall()
            existing_slots = [str(r[0]) for r in step_rows]
            if role == "muse":
                slots_to_drop = existing_slots or ["muse", "actor", "audience", "author"]
                slots_to_bump = ["muse"]
            elif role == "actor":
                actor_slots = [s for s in existing_slots if s == "actor" or s.startswith("actor:")] or ["actor"]
                slots_to_drop = [*actor_slots, "author"]
                slots_to_bump = actor_slots
            elif role in ("audience", "reader"):
                slots_to_drop = ["audience", "author"]
                slots_to_bump = ["audience"]
            elif role == "author":
                slots_to_drop = ["author"]
                slots_to_bump = ["author"]
            else:
                raise ValueError(f"unknown_discussion_role:{role}")

            for slot in slots_to_bump:
                cur_rev = db.execute(
                    "SELECT revision FROM v4_step_revisions WHERE run_id=? AND issue_id=? AND role_slot=?",
                    (run_id, issue_id, slot),
                ).fetchone()
                next_rev = (int(cur_rev[0]) + 1) if cur_rev else 1
                db.execute(
                    "INSERT OR REPLACE INTO v4_step_revisions VALUES(?,?,?,?)",
                    (run_id, issue_id, slot, next_rev),
                )

            for slot in slots_to_drop:
                db.execute(
                    "DELETE FROM v4_steps WHERE run_id=? AND issue_id=? AND role_slot=?",
                    (run_id, issue_id, slot),
                )

            # Downstream issues whose upstream decision changed must drop their steps & decisions.
            for down_id in affected_issues:
                db.execute("DELETE FROM v4_decisions WHERE run_id=? AND issue_id=?", (run_id, down_id))
                if down_id != issue_id:
                    db.execute("DELETE FROM v4_steps WHERE run_id=? AND issue_id=?", (run_id, down_id))

            for sub_id in spawned_sub_issues:
                db.execute("DELETE FROM v4_issues WHERE run_id=? AND issue_id=?", (run_id, sub_id))

            for keep_id in affected_issues - spawned_sub_issues:
                pkt = issues_by_id[keep_id].to_dict()
                pkt["status"] = "pending"
                db.execute(
                    "UPDATE v4_issues SET status='pending', packet=? WHERE run_id=? AND issue_id=?",
                    (_encode(pkt), run_id, keep_id),
                )

            refunded_used = max(0, int(run["extra_used"]) - len(spawned_sub_issues))
            run_pkt = dict(run)
            for transient in ("issues", "decisions"):
                run_pkt.pop(transient, None)
            run_pkt["status"] = "in_progress"
            run_pkt["extra_used"] = refunded_used
            run_pkt["assembled_foundation"] = None
            run_pkt["stage1_readiness"] = None
            db.execute(
                "UPDATE v4_runs SET status='in_progress', extra_used=?, packet=? WHERE id=?",
                (refunded_used, _encode(run_pkt), run_id),
            )

        return {
            "invalidated_issues": sorted(affected_issues),
            "removed_sub_issues": sorted(spawned_sub_issues),
        }

    def continue_genesis(
        self,
        run_id: str,
        roles: Any,
        *,
        notify: Callable[..., None] = lambda **kw: None,
    ) -> dict[str, Any]:
        """Advance or resume an incremental genesis session to convergence."""
        self._project()
        brief = self.brief()
        if brief is None:
            raise ValueError("brief_required")

        while True:
            run = self.genesis_run(run_id)
            issues_ordered = [Issue.from_dict(r) for r in run["issues"]]
            issues_map = {iss.id: iss for iss in issues_ordered}
            with self._db() as db:
                dec_rows = db.execute(
                    "SELECT issue_id, packet FROM v4_decisions WHERE run_id=?",
                    (run_id,),
                ).fetchall()
            decisions_map: dict[str, dict[str, Any]] = {r[0]: json.loads(r[1]) for r in dec_rows}

            # First: check if any issue waiting on sub-issues now has all its child sub-issues completed!
            resumed_parent = False
            for iss in issues_ordered:
                if iss.status == "waiting_sub_issues":
                    children = [c for c in issues_ordered if c.parent_id == iss.id]
                    if all(c.status == "completed" for c in children):
                        # Complete parent issue by linking child supplement IDs without re-running whole round!
                        parent_dec = decisions_map.get(iss.id)
                        if parent_dec is not None:
                            parent_dec["supplemented_by"] = [c.id for c in children]
                            with self._db() as db:
                                db.execute(
                                    "UPDATE v4_decisions SET packet=? WHERE run_id=? AND issue_id=?",
                                    (_encode(parent_dec), run_id, iss.id),
                                )
                        updated_iss = Issue(**{**iss.to_dict(), "status": "completed"})
                        with self._db() as db:
                            db.execute(
                                "UPDATE v4_issues SET status='completed', packet=? WHERE run_id=? AND issue_id=?",
                                (_encode(updated_iss.to_dict()), run_id, iss.id),
                            )
                        notify(
                            run_id=run_id,
                            issue_id=iss.id,
                            phase=iss.phase,
                            role="author",
                            status="parent_issue_supplemented",
                            input_refs=[c.id for c in children],
                            artifact_id=parent_dec["decision_id"] if parent_dec else iss.id,
                        )
                        resumed_parent = True
                        break
            if resumed_parent:
                continue

            # Select next runnable issue: prioritizing active sub-issues before later backbone phases!
            candidates: list[Issue] = []
            for iss in issues_ordered:
                if iss.status not in ("pending", "in_progress"):
                    continue
                # All explicit dependencies AND any sub-issues attached to those dependencies must be completed.
                deps_ready = True
                for dep_id in iss.depends_on:
                    dep_iss = issues_map.get(dep_id)
                    if dep_iss is None:
                        continue
                    # A sub-issue depending on its parent can run while parent is waiting_sub_issues!
                    if iss.parent_id == dep_id:
                        if dep_id not in decisions_map:
                            deps_ready = False
                            break
                    else:
                        if dep_iss.status != "completed":
                            deps_ready = False
                            break
                        if any(c.parent_id == dep_id and c.status != "completed" for c in issues_ordered):
                            deps_ready = False
                            break
                if deps_ready:
                    candidates.append(iss)

            if not candidates:
                break

            # Run sub-issues (depth > 0) immediately before moving to the next backbone round.
            candidates.sort(key=lambda x: (-x.depth, [i.id for i in issues_ordered].index(x.id)))
            current_issue = candidates[0]

            if current_issue.status != "in_progress":
                in_prog = Issue(**{**current_issue.to_dict(), "status": "in_progress"})
                with self._db() as db:
                    db.execute(
                        "UPDATE v4_issues SET status='in_progress', packet=? WHERE run_id=? AND issue_id=?",
                        (_encode(in_prog.to_dict()), run_id, current_issue.id),
                    )
                current_issue = in_prog

            self._execute_single_issue(
                run_id=run_id,
                run_packet=run,
                issue=current_issue,
                issues_map=issues_map,
                decisions_map=decisions_map,
                roles=roles,
                notify=notify,
            )

        # All runnable issues finished: deterministically assemble foundation & Stage-1 readiness!
        final_run = self.genesis_run(run_id)
        ordered_decisions = final_run["decisions"]

        deferred_triggers: list[dict[str, Any]] = []
        seen_trigger_keys: set[str] = set()
        for dec in ordered_decisions:
            for d_item in dec.get("deferred", ()):
                tkey = compute_dedup_key(d_item.get("topic_id", ""), d_item.get("topic", ""), d_item.get("trigger_condition", ""))
                if tkey not in seen_trigger_keys:
                    seen_trigger_keys.add(tkey)
                    deferred_triggers.append({
                        "trigger_id": d_item["topic_id"],
                        "question": d_item["topic"],
                        "trigger_condition": d_item["trigger_condition"],
                        "needed_for": d_item["needed_for"],
                        "source_issue": dec["issue_id"],
                    })
            for bq in dec.get("blocking_questions", ()):
                if bq.get("urgency") in ("distant_future", "scene_detail"):
                    tkey = compute_dedup_key(bq.get("target_object", ""), bq.get("conflict_condition", ""), bq.get("decision_needed", ""))
                    if tkey not in seen_trigger_keys:
                        seen_trigger_keys.add(tkey)
                        deferred_triggers.append({
                            "trigger_id": bq["question_id"],
                            "question": bq["question"],
                            "trigger_condition": bq["trigger_condition"],
                            "needed_for": bq["needed_for"],
                            "source_issue": dec["issue_id"],
                        })

        unresolved_gaps = list(final_run.get("unresolved_gaps", ()))
        assembled, quarantined_locks = assemble_foundation_from_decisions(
            brief.to_dict(),
            final_run.get("protagonist_seeds", {}),
            ordered_decisions,
            deferred_triggers,
            unresolved_gaps,
        )
        stage1 = assess_stage1_readiness(brief.to_dict(), assembled, unresolved_gaps)
        final_status = "converged" if stage1["ready"] else "incomplete_gaps"

        stored_pkt = dict(final_run)
        for k_drop in ("issues", "decisions"):
            stored_pkt.pop(k_drop, None)
        stored_pkt.update(
            status=final_status,
            deferred_triggers=deferred_triggers,
            quarantined_locks=quarantined_locks,
            stage1_readiness=stage1,
            assembled_foundation=assembled,
            decision_trace=[
                {
                    "issue_id": d["issue_id"],
                    "decision_id": d["decision_id"],
                    "upstream_decision_ids": d.get("upstream_decision_ids", []),
                    "accepted_refs": d.get("accepted_refs", []),
                    "supplemented_by": d.get("supplemented_by", []),
                }
                for d in ordered_decisions
            ],
        )
        with self._db() as db:
            db.execute(
                "UPDATE v4_runs SET status=?, packet=? WHERE id=?",
                (final_status, _encode(stored_pkt), run_id),
            )
        self._audit(
            "v4_genesis_converged",
            run_id=run_id,
            status=final_status,
            issues=len(final_run["issues"]),
            extra_used=final_run["extra_used"],
        )
        return self.genesis_run(run_id)

    def _execute_single_issue(
        self,
        *,
        run_id: str,
        run_packet: Mapping[str, Any],
        issue: Issue,
        issues_map: Mapping[str, Issue],
        decisions_map: Mapping[str, Mapping[str, Any]],
        roles: Any,
        notify: Callable[..., None],
    ) -> None:
        upstream_ids, upstream_decisions = select_upstream_context(issue, issues_map, decisions_map)
        brief_compact = {
            "title": run_packet["brief"]["title"],
            "tags": [
                {"id": t["id"], "category": t["category"], "promise": t["promise"], "scope": t["scope"]}
                for t in run_packet["brief"]["tags"]
            ],
            "narrative_focus": run_packet["brief"]["narrative_focus"],
            "protagonists": run_packet["brief"]["protagonists"],
            "emotional_tone": run_packet["brief"]["emotional_tone"],
            "core_question": run_packet["brief"]["core_question"],
            "locked_fields": run_packet["brief"].get("locked_fields", []),
            "desired_experiences": run_packet.get("desired_experiences", []),
        }
        if issue.phase in ("world_operation", "sub_issue") or not upstream_decisions:
            brief_compact["seed"] = run_packet.get("seed", "")

        prompts = PHASE_INSTRUCTIONS.get(issue.phase, PHASE_INSTRUCTIONS["sub_issue"])
        shared_issue_base = {
            "issue_id": issue.id,
            "parent_id": issue.parent_id,
            "phase": issue.phase,
            "question": issue.question,
            "needed_for": issue.needed_for,
            "allowed_scopes": list(issue.scope),
            "brief": brief_compact,
            "accepted_upstream_decisions": upstream_decisions,
        }
        if issue.dispute_context:
            shared_issue_base["dispute_focus"] = dict(issue.dispute_context)

        # 1. MuseMind (4B)
        k_muse, muse_out = self._run_or_resume_step(
            run_id=run_id,
            issue=issue,
            role="muse",
            role_slot="muse",
            instruction=prompts["muse"],
            input_packet=shared_issue_base,
            input_refs=upstream_ids or ["brief"],
            schema=ISSUE_MUSE_SCHEMA,
            limit=2200,
            roles=roles,
            notify=notify,
        )

        # 2. ActorMind (4B) — per-protagonist isolated calls in characters_direction; local livelihood stakeholders otherwise.
        protagonists = list(run_packet["brief"].get("protagonists", ()))
        p_seeds = run_packet.get("protagonist_seeds", {})
        actor_perspectives: list[dict[str, Any]] = []
        actor_step_keys: list[str] = []

        if issue.phase == "characters_direction" and len(protagonists) >= 2:
            for pname in protagonists:
                own_seed = p_seeds.get(pname, {"character": pname})
                actor_pkt = {
                    "issue_id": issue.id,
                    "phase": issue.phase,
                    "question": issue.question,
                    "character": pname,
                    "own_seed_only": own_seed,
                    "public_upstream_decisions": upstream_decisions,
                    "muse_options": muse_out["options"],
                }
                k_act, act_out = self._run_or_resume_step(
                    run_id=run_id,
                    issue=issue,
                    role="actor",
                    role_slot=f"actor:{pname}",
                    instruction=prompts["actor"] + f" 当前仅代表角色「{pname}」发言。",
                    input_packet=actor_pkt,
                    input_refs=[*upstream_ids, k_muse],
                    schema=ISSUE_ACTOR_SCHEMA,
                    limit=1800,
                    roles=roles,
                    notify=notify,
                )
                actor_step_keys.append(k_act)
                actor_perspectives.extend(act_out["perspectives"])
        else:
            actor_pkt = {
                **shared_issue_base,
                "muse_options": muse_out["options"],
            }
            k_act, act_out = self._run_or_resume_step(
                run_id=run_id,
                issue=issue,
                role="actor",
                role_slot="actor",
                instruction=prompts["actor"],
                input_packet=actor_pkt,
                input_refs=[*upstream_ids, k_muse],
                schema=ISSUE_ACTOR_SCHEMA,
                limit=2000,
                roles=roles,
                notify=notify,
            )
            actor_step_keys.append(k_act)
            actor_perspectives.extend(act_out["perspectives"])

        # 3. ReaderMind / Audience (4B) — strictly isolated from Actor outputs!
        reader_pkt = {
            **shared_issue_base,
            "muse_options": muse_out["options"],
        }
        k_reader, reader_out = self._run_or_resume_step(
            run_id=run_id,
            issue=issue,
            role="audience",
            role_slot="audience",
            instruction=prompts["audience"],
            input_packet=reader_pkt,
            input_refs=[*upstream_ids, k_muse],
            schema=ISSUE_READER_SCHEMA,
            limit=1500,
            roles=roles,
            notify=notify,
        )

        # 4. AuthorMind (9B) — sees Muse, Actor(s) and Reader, outputs structured AuthorDecision.
        author_pkt = {
            **shared_issue_base,
            "protagonist_seeds": p_seeds if issue.phase in ("characters_direction", "opening_region") else {},
            "muse_options": muse_out["options"],
            "actor_perspectives": actor_perspectives,
            "reader_feedback": reader_out["feedback"],
        }
        author_refs = [*upstream_ids, k_muse, *actor_step_keys, k_reader]
        k_author, author_out = self._run_or_resume_step(
            run_id=run_id,
            issue=issue,
            role="author",
            role_slot="author",
            instruction=prompts["author"],
            input_packet=author_pkt,
            input_refs=author_refs,
            schema=AUTHOR_DECISION_SCHEMA,
            limit=3600,
            roles=roles,
            notify=notify,
        )

        decision_id = f"dec.{issue.id}.{k_author[:10]}"
        decision = AuthorDecision(
            decision_id=decision_id,
            issue_id=issue.id,
            phase=issue.phase,
            accepted_refs=tuple(author_out["accepted_refs"]),
            rejected_notes=tuple(author_out["rejected_notes"]),
            response_to=tuple(author_out["response_to"]),
            rationale=author_out["rationale"],
            changes=tuple(author_out["changes"]),
            consequences=tuple(author_out["consequences"]),
            blocking_questions=tuple(author_out["blocking_questions"]),
            deferred=tuple(author_out["deferred"]),
            resolved_ids=tuple(author_out["resolved_ids"]),
            upstream_decision_ids=tuple(upstream_ids),
        )

        # Evaluate blocking questions for bounded sub-issue recursion (depth 0 -> depth 1 only).
        spawned_children: list[Issue] = []
        if issue.depth == 0 and author_out["blocking_questions"]:
            true_blockers = [
                q for q in author_out["blocking_questions"]
                if q["urgency"] in ("foundation_blocker", "opening_blocker")
            ]
            ranked_blockers = rank_blocking_questions(
                true_blockers,
                [*list(decisions_map.values()), decision.to_dict()],
            )
            with self._db() as db:
                run_row = db.execute(
                    "SELECT extra_budget, extra_used, packet FROM v4_runs WHERE id=?",
                    (run_id,),
                ).fetchone()
                existing_issue_rows = db.execute(
                    "SELECT seq, packet FROM v4_issues WHERE run_id=? ORDER BY seq ASC",
                    (run_id,),
                ).fetchall()
            extra_budget = int(run_row[0])
            extra_used = int(run_row[1])
            stored_run_pkt = json.loads(run_row[2])
            max_seq = max((int(r[0]) for r in existing_issue_rows), default=0)
            existing_dedups = {
                str(json.loads(r[1]).get("dedup_key", ""))
                for r in existing_issue_rows
            }
            dedup_log = list(stored_run_pkt.get("deduplicated_questions", ()))
            unresolved_log = list(stored_run_pkt.get("unresolved_gaps", ()))

            for q in ranked_blockers:
                dkey = compute_dedup_key(
                    q["target_object"],
                    q["conflict_condition"],
                    q["decision_needed"],
                )
                if dkey in existing_dedups:
                    dedup_log.append({
                        "parent_issue": issue.id,
                        "question_id": q["question_id"],
                        "question": q["question"],
                        "dedup_key": dkey,
                        "reason": "duplicate_blocking_question",
                    })
                    continue
                existing_dedups.add(dkey)
                if extra_used < extra_budget:
                    extra_used += 1
                    max_seq += 1
                    sub_id = f"{issue.id}.sub.{extra_used:02d}"
                    child = Issue(
                        id=sub_id,
                        parent_id=issue.id,
                        phase="sub_issue",
                        question=q["question"],
                        depends_on=(issue.id,),
                        needed_for=q["needed_for"],
                        scope=tuple(sorted(PHASE_ALLOWED_SCOPES["sub_issue"])),
                        status="pending",
                        depth=issue.depth + 1,
                        dedup_key=dkey,
                        dispute_context=q,
                    )
                    spawned_children.append((max_seq, child))
                else:
                    unresolved_log.append({
                        "parent_issue": issue.id,
                        "question_id": q["question_id"],
                        "question": q["question"],
                        "target_object": q["target_object"],
                        "urgency": q["urgency"],
                        "reason": "extra_budget_exhausted",
                    })

            stored_run_pkt["extra_used"] = extra_used
            stored_run_pkt["deduplicated_questions"] = dedup_log
            stored_run_pkt["unresolved_gaps"] = unresolved_log
            with self._db() as db:
                db.execute(
                    "UPDATE v4_runs SET status='in_progress', extra_used=?, packet=? WHERE id=?",
                    (extra_used, _encode(stored_run_pkt), run_id),
                )
                for seq_num, child_obj in spawned_children:
                    db.execute(
                        "INSERT INTO v4_issues VALUES(?,?,?,?,?)",
                        (run_id, seq_num, child_obj.id, child_obj.status, _encode(child_obj.to_dict())),
                    )

        next_issue_status = "waiting_sub_issues" if spawned_children else "completed"
        updated_issue = Issue(**{**issue.to_dict(), "status": next_issue_status})
        decision_digest = sha256(_encode(author_pkt).encode("utf-8")).hexdigest()
        with self._db() as db:
            db.execute(
                "INSERT OR REPLACE INTO v4_decisions VALUES(?,?,?,?,?)",
                (run_id, issue.id, decision_id, decision_digest, _encode(decision.to_dict())),
            )
            db.execute(
                "UPDATE v4_issues SET status=?, packet=? WHERE run_id=? AND issue_id=?",
                (next_issue_status, _encode(updated_issue.to_dict()), run_id, issue.id),
            )

        notify(
            run_id=run_id,
            issue_id=issue.id,
            phase=issue.phase,
            role="author",
            status="decision_adopted",
            input_refs=author_refs,
            artifact_id=decision_id,
        )

    # ------------------------------------------------------------------
    # M2: Pre-adoption compilation, dual projections & T0 establishment
    # ------------------------------------------------------------------

    def compile_opening(
        self,
        run_id: str,
        roles: Any,
        *,
        notify: Callable[..., None] = lambda **kw: None,
    ) -> dict[str, Any]:
        """Compile ONLY approved M1 decisions into a WorldDefinition draft without sealing KB."""
        self._project()
        run = self.genesis_run(run_id)
        stage1 = run.get("stage1_readiness") or {}
        foundation = run.get("assembled_foundation")
        if not foundation or not stage1.get("ready"):
            missing = ",".join(stage1.get("missing", ("run_not_converged",)))
            raise ValueError(f"stage1_not_ready:{missing}")

        parent_edition = self._edition_version()
        compiled = compile_opening_world(
            book=self.book,
            run_id=run_id,
            foundation=foundation,
            decisions=run["decisions"],
            roles=roles,
            ask_fn=self._ask,
            variant=f"v4-compile.{run_id[:10]}",
            notify=notify,
        )
        draft_packet = {
            "schema_version": self.v4_schema_version,
            "run_id": run_id,
            "parent_edition": parent_edition,
            "stage1_readiness": stage1,
            "foundation": foundation,
            **compiled,
        }
        draft_id = "open_" + sha256(_encode(draft_packet).encode("utf-8")).hexdigest()[:20]
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO v4_opening_drafts VALUES(?,?,?,?)",
                (draft_id, run_id, parent_edition, _encode(draft_packet)),
            )
        self._audit("v4_opening_compiled", draft_id=draft_id, run_id=run_id)
        return {"id": draft_id, **draft_packet}

    def opening_draft(self, draft_id: str) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute(
                "SELECT packet FROM v4_opening_drafts WHERE id=?",
                (draft_id,),
            ).fetchone()
        if row is None:
            raise KeyError(draft_id)
        return {"id": draft_id, **json.loads(row[0])}

    def world_engine_packet(self, foundation: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Use compiled ``opening_cards`` directly when present to avoid leaking global mechanism cards."""
        f = dict(foundation or self.foundation() or {})
        if not f:
            raise ValueError("foundation_required")
        if not f.get("v4_compiled_opening"):
            return super().world_engine_packet(f)

        entities = {
            str(card["id"]): deepcopy(dict(card))
            for card in f.get("opening_cards", ())
            if isinstance(card, Mapping) and card.get("id")
        }
        return {
            "book": self.book,
            "chapter": 0,
            "entity_cards": entities,
            "initial_relations": deepcopy(list(f.get("initial_relations", ()))),
            "initial_memories": deepcopy(list(f.get("initial_memories", ()))),
            "world_overview": f.get("world_overview", ""),
            "world_foundation": dict(f.get("world_foundation", {})),
            "starting_humanities": dict(f.get("starting_humanities", {})),
            "world_conflicts": list(f.get("world_conflicts", ())),
            "initial_cast": list(f.get("initial_cast", ())),
            "reveal_plan": list(f.get("reveal_plan", ())),
            "world_rules": [
                dict(r) if isinstance(r, Mapping) else {"content": r}
                for r in f.get("world_rules", ())
            ],
            "world_axes": list(f.get("world_axes", ())),
            "resource_system": f.get("resource_system", ""),
            "main_conflict": f.get("main_conflict", ""),
            "final_goal": f.get("final_goal", f.get("ending", "")),
            "known_unknowns": list(f.get("known_unknowns", ())),
            "expansion_triggers": list(f.get("expansion_triggers", ())),
            "timeline": {"mode": "planned_foundation", "chapter": 0},
        }

    def _build_release_bundle(
        self,
        *,
        stored_foundation: Mapping[str, Any],
        defn: WorldDefinition,
        volumes: Sequence[Mapping[str, Any]],
        request_resolution: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        engine_packet = self.world_engine_packet(stored_foundation)
        engine = WorldEngine.from_abstract_context(engine_packet)
        engine_snapshot = {
            "book": engine.state.book,
            "chapter": 0,
            "entities": {
                key: {
                    "label": value.label,
                    "kind": value.kind,
                    "components": {item.name: item.value for item in value.components},
                }
                for key, value in engine.state.entities.items()
            },
            "rules": engine_packet["world_rules"],
            "digest": engine.state.digest(),
            "status": "abstract_foundation_baseline",
        }
        world_json = {
            "mode": "original",
            "status": "foundation_adopted",
            "definition_version": defn.definition_version,
            "overview": stored_foundation["world_overview"],
            "rules": stored_foundation["world_rules"],
            "world_foundation": stored_foundation["world_foundation"],
            "starting_humanities": stored_foundation["starting_humanities"],
            "world_conflicts": stored_foundation["world_conflicts"],
            "initial_cast": stored_foundation["initial_cast"],
            "reveal_plan": stored_foundation["reveal_plan"],
            "core_mechanisms": stored_foundation["core_mechanisms"],
            "institutions": stored_foundation["institutions"],
            "opening_region": stored_foundation["opening_region"],
            "types": deepcopy(dict(defn.types)),
            "methods": [deepcopy(dict(m)) for m in defn.methods],
            "entities": deepcopy(dict(defn.entities)),
            "relations": [deepcopy(dict(r)) for r in defn.relations],
            "needs": [deepcopy(dict(n)) for n in defn.needs],
            "facts": [],
        }
        return {
            "foundation": dict(stored_foundation),
            "volumes": [dict(v) for v in volumes],
            "world": world_json,
            "engine_packet": engine_packet,
            "engine_snapshot": engine_snapshot,
            "request_resolution": dict(request_resolution) if request_resolution else None,
        }

    def adopt_opening(
        self,
        draft_id: str,
        *,
        notify: Callable[..., None] = lambda **kw: None,
    ) -> int:
        """Validate pre-opening readiness, adopt Edition 1 + WorldDefinition v1, and establish KB T0."""
        self._project()
        self._reconcile_releases()
        draft = self.opening_draft(draft_id)
        stage1 = draft.get("stage1_readiness") or {}
        if not stage1.get("ready"):
            raise ValueError("stage1_not_ready:" + ",".join(stage1.get("missing", ())))

        req_key = f"opening.{draft_id}"
        patch_id = f"patch.open.{draft_id[:16]}"
        with self._db() as db:
            existing_patch = db.execute(
                "SELECT target_edition, commit_state, bundle FROM v4_patches WHERE patch_id=?",
                (patch_id,),
            ).fetchone()
        if existing_patch:
            if existing_patch[1] != "published":
                self._export_patch_bundle(patch_id, json.loads(existing_patch[2]))
            self.knowledge_base()
            return int(existing_patch[0])

        current_version = self._edition_version()
        if current_version or self.rolling_path.exists():
            raise ValueError("opening_already_sealed")
        if int(draft["parent_edition"]) != current_version:
            raise ValueError("stale_proposal")

        defn = WorldDefinition.from_dict(draft["definition"])
        # Validate ObjectWorld sandbox build before committing anything.
        build_live_object_world(self.book, defn, kb=None)

        target_edition = current_version + 1
        proj = draft["opening_projection"]
        stored_foundation = deepcopy(dict(draft["foundation"]))
        stored_foundation.update(
            version=target_edition,
            definition_version=defn.definition_version,
            v4_compiled_opening=True,
            opening_cards=list(proj["opening_cards"]),
            initial_relations=list(proj["initial_relations"]),
            initial_memories=list(proj["initial_memories"]),
        )
        stored_foundation = normalize(stored_foundation)
        changes, memories = seed_records(self.world_engine_packet(stored_foundation))
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            check = KnowledgeBase(directory, self.book)
            check.seed_opening(changes, memories)
        if (self.root / "knowledge").exists():
            existing = KnowledgeBase(self.root / "knowledge", self.book)
            if existing.head() or existing.has_opening():
                raise ValueError("opening_already_sealed")

        initial_volumes: list[dict[str, Any]] = []
        for raw in stored_foundation.get("initial_volumes", ()):
            try:
                vol = VolumePlan(
                    volume_id=_text(raw["volume_id"], 48),
                    title=_text(raw.get("title", raw["volume_id"]), 100),
                    purpose=_text(raw.get("purpose", ""), 400),
                    start_chapter=int(raw["start_chapter"]),
                    end_chapter=int(raw["end_chapter"]),
                    central_conflict=_text(raw.get("conflict", "未定"), 400),
                )
                initial_volumes.append(vol.to_dict())
            except (KeyError, TypeError, ValueError):
                continue
        initial_volumes.sort(key=lambda x: int(x["start_chapter"]))
        existing_vols = self._read(self.volumes_path, [])
        volumes_to_write = existing_vols if existing_vols else initial_volumes

        bundle = self._build_release_bundle(
            stored_foundation=stored_foundation,
            defn=defn,
            volumes=volumes_to_write,
        )

        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO v3_editions VALUES(?,?,?,?)",
                (target_edition, draft_id, "v4_opening", _encode(stored_foundation)),
            )
            db.execute(
                "INSERT OR REPLACE INTO v4_definitions VALUES(?,?,?,?)",
                (defn.definition_version, target_edition, 0, _encode(defn.to_dict())),
            )
            db.execute(
                "INSERT INTO v4_patches VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    patch_id,
                    req_key,
                    current_version,
                    target_edition,
                    defn.definition_version,
                    0,
                    _encode([]),
                    "staged",
                    _encode(draft.get("quarantined", [])),
                    _encode(bundle),
                ),
            )

        self._export_patch_bundle(patch_id, bundle)
        # Single canonical T0 initialization path via GenesisV3.knowledge_base().seed_opening!
        self.knowledge_base()
        notify(
            run_id=str(draft["run_id"]),
            issue_id="adopt_opening",
            phase="adopt_opening",
            role="host",
            status="world_effective",
            input_refs=[draft_id],
            artifact_id=f"edition:{target_edition}",
        )
        self._audit("v4_opening_adopted", draft_id=draft_id, edition=target_edition)
        return target_edition

    # ------------------------------------------------------------------
    # Dynamic ObjectWorld trials & supply-delay analysis
    # ------------------------------------------------------------------

    def live_object_world(
        self,
        *,
        chapter: int | None = None,
        definition: WorldDefinition | Mapping[str, Any] | None = None,
    ):
        defn = (
            WorldDefinition.from_dict(definition)
            if isinstance(definition, Mapping)
            else (definition or self.active_definition(chapter=chapter))
        )
        if defn is None:
            raise ValueError("definition_required")
        kb_dir = self.root / "knowledge"
        kb = self.knowledge_base() if (definition is None and kb_dir.exists() and self.foundation()) else None
        _, world = build_live_object_world(self.book, defn, kb, chapter=chapter)
        return world

    def trial_actions(
        self,
        actions: Sequence[Mapping[str, str]],
        *,
        chapter: int | None = None,
        definition: WorldDefinition | Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run isolated sandbox action trials reading latest KB values without mutating facts."""
        defn = (
            WorldDefinition.from_dict(definition)
            if isinstance(definition, Mapping)
            else (definition or self.active_definition(chapter=chapter))
        )
        if defn is None:
            raise ValueError("definition_required")
        kb_dir = self.root / "knowledge"
        kb = self.knowledge_base() if (definition is None and kb_dir.exists() and self.foundation()) else None
        return run_sandbox_trial(self.book, defn, actions, kb=kb, chapter=chapter)

    def analyze_shortage(
        self,
        unavailable: Sequence[str],
        *,
        horizon: int = 10,
        chapter: int | None = None,
        definition: WorldDefinition | Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run earliest-risk supply-shortage propagation without claiming disaster occurred."""
        defn = (
            WorldDefinition.from_dict(definition)
            if isinstance(definition, Mapping)
            else (definition or self.active_definition(chapter=chapter))
        )
        if defn is None:
            raise ValueError("definition_required")
        kb_dir = self.root / "knowledge"
        kb = self.knowledge_base() if (definition is None and kb_dir.exists() and self.foundation()) else None
        return run_shortage_analysis(
            self.book, defn, unavailable, horizon=horizon, kb=kb, chapter=chapter
        )

    # ------------------------------------------------------------------
    # Volume outline & stable outline_id management
    # ------------------------------------------------------------------

    def save_volume_outline(self, volume_id: str, chapters: Sequence[Mapping[str, Any]]) -> VolumePlan:
        """Preserve or assign deterministic ``outline_id`` on every unconsumed planned chapter."""
        rows = self._read(self.volumes_path, [])
        raw = next((x for x in rows if x.get("volume_id") == volume_id), None)
        if raw is None:
            raise KeyError(volume_id)
        state = self.rolling()
        by_number = {int(c["number"]): dict(c) for c in raw.get("chapters", [])}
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
                prev_oid = (by_number.get(n) or {}).get("outline_id")
                merged_row = dict(row)
                merged_row["outline_id"] = str(
                    row.get("outline_id") or prev_oid or f"{volume_id}.ch.{n:03d}"
                ).strip()
                by_number[n] = merged_row
        for n, existing in by_number.items():
            if not existing.get("outline_id"):
                existing["outline_id"] = f"{volume_id}.ch.{n:03d}"

        ids = [c["outline_id"] for c in by_number.values()]
        ids.extend(c["outline_id"] for v in rows if v["volume_id"] != volume_id
                   for c in v.get("chapters", ()) if c.get("outline_id"))
        if not all(ids) or len(ids) != len(set(ids)):
            raise ValueError("invalid_or_duplicate_outline_id")
        ordered_rows = [by_number[n] for n in sorted(by_number)]
        planned = tuple(
            PlannedChapter(
                number=int(x["number"]),
                objective=_text(x.get("objective", "推进本卷目标"), 300),
                required_events=tuple(x.get("required_events", ())),
                route_constraints=tuple(x.get("route_constraints", ())),
                ending_question=str(x.get("ending_question", "")),
                cast=tuple(x.get("cast", ())),
                pov_character=str(x.get("pov_character", "")),
                character_goals=tuple(x.get("character_goals", ())),
                relationship_changes=tuple(x.get("relationship_changes", ())),
                scene_anchor=str(x.get("scene_anchor", "")),
                requires_fact=str(x.get("requires_fact", "")),
                fallback_objective=str(x.get("fallback_objective", "")),
                outline_id=str(x.get("outline_id", f"{volume_id}.ch.{int(x['number']):03d}")),
            )
            for x in ordered_rows
        )
        volume = VolumePlan(
            volume_id=raw["volume_id"],
            title=raw["title"],
            purpose=raw["purpose"],
            start_chapter=int(raw["start_chapter"]),
            end_chapter=int(raw["end_chapter"]),
            central_conflict=raw["central_conflict"],
            turning_points=raw.get("turning_points", ()),
            character_arcs=raw.get("character_arcs", ()),
            chapters=planned,
        )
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
        """Process only due pre-volume world requests (0 calls if none), then run segmented expander."""
        self._reconcile_releases()
        self.process_world_requests(roles, notify=notify, target_volume_id=volume_id)
        return super().generate_volume_outline(volume_id, roles, notify=notify)

    def begin_volume(
        self,
        volume_id: str,
        roles: Any | None = None,
        *,
        notify: Callable[..., None] = lambda **kw: None,
    ):
        """Start or switch active volume; never opens a useless meeting when no requests match."""
        self._reconcile_releases()
        if roles is not None:
            self.process_world_requests(roles, notify=notify, target_volume_id=volume_id)
        return super().begin_volume(volume_id)

    # ------------------------------------------------------------------
    # M3: Disclosure-aware narrative slice, world requests & WorldDelta
    # ------------------------------------------------------------------

    def _compute_undisclosed_rules(
        self,
        foundation: Mapping[str, Any],
        defn: WorldDefinition | None,
        chapter_target: Mapping[str, Any] | None = None,
    ) -> list[str]:
        if defn is None or not defn.rule_disclosure:
            return []
        # Names in a proposed objective are not evidence of contact. Only a committed
        # disclosure to the reader can open a contact-bound rule to the writer.
        disclosed = set()
        if (self.root / "knowledge").exists():
            kb = self.knowledge_base()
            visible = kb.view(chapter=kb.head(), story=2**63-1, role="reader").entities
            disclosed = set(visible)
        contacts = {**defn.entities, **defn.staged_entities}
        undisclosed = []
        for rule in foundation.get("world_rules", ()):
            policy = defn.rule_disclosure.get(str(rule), "public")
            if policy == "public":
                continue
            if policy == "on_contact":
                named = {i for i,c in contacts.items() if c.get("label") and c["label"] in rule
                         and i in foundation.get("card_disclosure", {})}
                if named and named <= disclosed:
                    continue
            undisclosed.append(str(rule))
        return undisclosed

    def public_hard_rules(self, *, chapter: int | None = None) -> tuple[str, ...]:
        """Return world rules filtered to the active chapter's writer disclosure scope."""
        f = self.foundation() or {}
        defn = self.active_definition(chapter=chapter)
        state = self.rolling()
        target = {}
        if state is not None and (chapter is None or chapter == state.next_chapter):
            target = state.volume_packet_for_chapter().get("chapter_target", {})
        undisclosed = set(self._compute_undisclosed_rules(f, defn, target))
        return tuple(str(r) for r in f.get("world_rules", ()) if str(r) not in undisclosed)

    def narrative_slice(self, chapter, *_):
        self._reconcile_releases()
        packet = super().narrative_slice(chapter, *_)
        f = self.foundation() or {}
        defn = self.active_definition()
        open_triggers = [
            {
                "trigger_id": t["trigger_id"],
                "question": t["question"],
                "trigger_condition": t.get("trigger_condition", ""),
                "needed_for": t.get("needed_for", ""),
            }
            for t in f.get("structured_triggers", ())
            if isinstance(t, Mapping) and t.get("status", "open") == "open"
        ][:8]

        undisclosed = self._compute_undisclosed_rules(f, defn, packet.get("chapter_target"))
        bf = dict(packet.get("book_foundation") or {})
        bf["undisclosed_rules"] = undisclosed
        overview = str(f.get("world_overview", ""))
        bf["writer_world_overview"] = "" if any(rule in overview for rule in undisclosed) else overview
        packet["book_foundation"] = bf
        packet["allow_world_requests"] = True
        packet["relevant_triggers"] = open_triggers
        return packet

    @staticmethod
    def _request_fields(bound_req):
        return dict(
            chapter=int(bound_req["source_chapter"]),
            requester="author",
            topic=f"[{bound_req['trigger_id']}] {bound_req['question']}",
            reason=f"target={bound_req['target_outline_id']} fallback={bound_req['fallback']}",
            required_for=str(bound_req["required_for"]),
        )

    def _register_bound_request(self, bound_req: Mapping[str, Any]) -> dict[str, Any]:
        """Persist a verified bound request into ``v4_requests`` + V3 JSONL (deduplicated)."""
        if not bound_req.get("eligible"):
            self._audit(
                "world_request_left_to_binder",
                trigger_id=bound_req.get("trigger_id"),
                question=bound_req.get("question"),
                reason=bound_req.get("eligibility_reason"),
            )
            return {**dict(bound_req), "status": "deferred_to_binder", "request_id": ""}

        with self._db() as db:
            existing = db.execute(
                "SELECT request_id, status, packet FROM v4_requests WHERE dedup_key=?",
                (bound_req["dedup_key"],),
            ).fetchone()
        if existing:
            pkt = json.loads(existing[2])
            pkt["status"] = existing[1]
            return pkt

        v3_req = self.request_world_deepening(**self._request_fields(bound_req))
        stored = {
            **dict(bound_req),
            "request_id": v3_req.request_id,
            "status": "open",
        }
        with self._db() as db:
            db.execute(
                "INSERT OR IGNORE INTO v4_requests VALUES(?,?,?,?)",
                (v3_req.request_id, bound_req["dedup_key"], "open", _encode(stored)),
            )
        return stored

    def v4_world_requests(self, *, status: str | None = None) -> list[dict[str, Any]]:
        """List structured V4 world requests along with live recalculated schedule metadata."""
        self._reconcile_releases()
        with self._db() as db:
            if status is None:
                rows = db.execute("SELECT status, packet FROM v4_requests ORDER BY rowid ASC").fetchall()
            else:
                rows = db.execute(
                    "SELECT status, packet FROM v4_requests WHERE status=? ORDER BY rowid ASC",
                    (status,),
                ).fetchall()
        state = self.rolling()
        volumes = self._read(self.volumes_path, [])
        result: list[dict[str, Any]] = []
        for st, raw_pkt in rows:
            pkt = json.loads(raw_pkt)
            pkt["status"] = st
            if st == "open":
                pkt["schedule"] = recalculate_request_schedule(
                    pkt, rolling_state=state, volumes=volumes
                )
            result.append(pkt)
        return result

    def _recover_handoffs(self):
        """Finish committed work, even if the caller lost the chapter result before record_result."""
        if not (self.root / "knowledge").exists() or not self.rolling_path.exists():
            return
        kb = self.knowledge_base()
        for chapter, job in kb.pending_handoffs():
            state = self.rolling()
            if (job.get("kind") != "genesis_v4" or state is None or
                    job["volume_id"] != state.volume_target["volume_id"] or
                    chapter != kb.head() or state.next_chapter not in (chapter, chapter + 1)):
                raise ValueError("chapter_handoff_conflict")
            # V3 checks the fingerprint on replay, including compression and the final plan.
            self.record_chapter(chapter, compression=job["compression"],
                                plan_metadata=job["plan"], reader_profile=job["reader_profile"])
            for request in job["requests"]:
                self._register_bound_request(request)
            kb.acknowledge_handoff(chapter)
            self._audit("chapter_handoff_recovered", chapter=chapter, requests=len(job["requests"]))

    def record_result(
        self,
        result,
        *,
        tag_updates=None,
        open_threads=(),
        deepening_requests=(),
        staged_world_requests: Sequence[Mapping[str, Any]] | None = None,
    ):
        """Commit chapter result and enqueue ONLY committed future AuthorMind world requests."""
        self._reconcile_releases()
        state_before = self.rolling()
        cursor_before = state_before.outline_cursor if state_before else result.chapter
        active_vol = state_before.volume_target if state_before else {}

        state = super().record_result(
            result,
            tag_updates=tag_updates,
            open_threads=open_threads,
            deepening_requests=deepening_requests,
        )

        # The durable payload wins if the original result is resubmitted after interruption.
        kb = self.knowledge_base()
        job = next((data for n,data in kb.pending_handoffs() if n == result.chapter), None)
        if job is not None:
            staged_world_requests = job["requests"]
        elif state_before and result.chapter < state_before.next_chapter:
            return state
        f = self.foundation() or {}
        defn = self.active_definition()
        edition = self._edition_version()
        volumes = self._read(self.volumes_path, [])

        if staged_world_requests is not None:
            for bound in staged_world_requests:
                self._register_bound_request(bound)
        elif result.plan and getattr(result.plan, "world_requests", ()):
            for raw_req in result.plan.world_requests:
                bound = bind_world_request(
                    raw_req,
                    book=self.book,
                    source_edition=edition,
                    definition_version=defn.definition_version if defn else 1,
                    source_chapter=result.chapter,
                    active_volume=active_vol,
                    outline_cursor=cursor_before,
                    foundation=f,
                    defn=defn,
                    volumes=volumes,
                )
                if not bound["is_immediate"]:
                    self._register_bound_request(bound)

        if job is not None:
            kb.acknowledge_handoff(result.chapter)
        return state

    def apply_world_delta(
        self,
        request_id: str,
        raw_delta: Mapping[str, Any],
        *,
        pre_quarantined: Sequence[Mapping[str, Any]] = (),
        in_flight_writing: bool = False,
        notify: Callable[..., None] = lambda **kw: None,
    ) -> dict[str, Any]:
        """Validate, stage and publish a ``WorldDelta`` idempotently via ``v4_patches``."""
        self._project()
        self._reconcile_releases()
        parent_edition, current_foundation = self._edition()
        delta_fp = sha256(_encode([request_id, raw_delta]).encode("utf-8")).hexdigest()[:20]
        patch_id = f"patch.{request_id[:12]}.{delta_fp}"
        with self._db() as db:
            existing = db.execute(
                "SELECT patch_id, target_edition, definition_version, affected_outlines, "
                "commit_state, quarantined, bundle FROM v4_patches "
                "WHERE request_id=? ORDER BY target_edition LIMIT 1", (request_id,)
            ).fetchone()
            if existing and existing[0] != patch_id:
                raise ValueError("world_request_already_resolved")

        if existing is not None:
            pid, t_ed, d_ver, aff_json, c_state, quar_json, bundle_json = existing
            if c_state != "published":
                self._export_patch_bundle(str(pid), json.loads(bundle_json))
            return {
                "patch_id": str(pid),
                "request_id": request_id,
                "already_applied": True,
                "parent_edition": int(t_ed) - 1,
                "target_edition": int(t_ed),
                "definition_version": int(d_ver),
                "affected_outlines": json.loads(aff_json),
                "quarantined": json.loads(quar_json),
            }

        with self._db() as db:
            request = db.execute("SELECT status, packet FROM v4_requests WHERE request_id=?",
                                 (request_id,)).fetchone()
        if request:
            if request[0] != "open":
                raise ValueError("world_request_not_open")
            if raw_delta.get("resolved_trigger_id") != json.loads(request[1])["trigger_id"]:
                raise ValueError("world_request_trigger_mismatch")
        elif not any(r["request_id"] == request_id and r["status"] in ("open","in_meeting")
                     for r in self.world_deepening_requests()):
            raise ValueError("world_request_not_open")

        defn = self.active_definition()
        if defn is None:
            # Construct minimal baseline WorldDefinition if invoked on a legacy V3 project.
            defn = WorldDefinition(
                definition_version=1,
                effective_from_chapter=0,
                types={},
                methods=(),
                uncompiled_methods=(),
                entities={},
                relations=(),
                needs=(),
                entity_visibility={},
                component_audience={},
                relation_visibility=(),
                initial_memories=(),
                text_rules=(),
            )

        kb = self.knowledge_base()
        committed_chapter = kb.head()
        state = self.rolling()
        volumes = self._read(self.volumes_path, [])

        built = validate_and_build_world_delta_patch(
            book=self.book,
            raw_delta=raw_delta,
            pre_quarantined=pre_quarantined,
            foundation=current_foundation,
            defn=defn,
            volumes=volumes,
            rolling_state=state,
            committed_chapter=committed_chapter,
            in_flight_writing=in_flight_writing,
        )

        target_edition = parent_edition + 1
        next_foundation = built["foundation"]
        next_foundation["version"] = target_edition
        next_defn: WorldDefinition = built["definition"]
        next_volumes = built["volumes"]
        quarantined = built["quarantined"]
        affected_outlines = built["affected_outlines"]

        note_str = f"patch={patch_id} def_v={next_defn.definition_version}"

        bundle = self._build_release_bundle(
            stored_foundation=next_foundation,
            defn=next_defn,
            volumes=next_volumes,
            request_resolution={
                "request_id": request_id,
                "status": "resolved",
                "note": note_str,
            },
        )

        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM v4_patches WHERE request_id=?", (request_id,)).fetchone():
                raise ValueError("world_request_already_resolved")
            if db.execute("SELECT MAX(version) FROM v3_editions").fetchone()[0] != parent_edition:
                raise ValueError("stale_world_delta")
            db.execute(
                "INSERT INTO v3_editions VALUES(?,?,?,?)",
                (target_edition, patch_id, "v4_world_delta", _encode(next_foundation)),
            )
            db.execute(
                "INSERT OR REPLACE INTO v4_definitions VALUES(?,?,?,?)",
                (
                    next_defn.definition_version,
                    target_edition,
                    next_defn.effective_from_chapter,
                    _encode(next_defn.to_dict()),
                ),
            )
            req_row = db.execute(
                "SELECT packet FROM v4_requests WHERE request_id=?",
                (request_id,),
            ).fetchone()
            if req_row:
                req_pkt = json.loads(req_row[0])
                req_pkt["status"] = "resolved"
                req_pkt["patch_id"] = patch_id
                db.execute(
                    "UPDATE v4_requests SET status='resolved', packet=? WHERE request_id=?",
                    (_encode(req_pkt), request_id),
                )
            db.execute(
                "INSERT INTO v4_patches VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    patch_id,
                    request_id,
                    parent_edition,
                    target_edition,
                    next_defn.definition_version,
                    next_defn.effective_from_chapter,
                    _encode(affected_outlines),
                    "staged",
                    _encode(quarantined),
                    _encode(bundle),
                ),
            )

        self._export_patch_bundle(patch_id, bundle)
        if quarantined:
            self._audit("world_delta_quarantined", patch_id=patch_id, request_id=request_id, items=quarantined)
        self._audit(
            "v4_world_delta_applied",
            patch_id=patch_id,
            request_id=request_id,
            edition=target_edition,
            definition_version=next_defn.definition_version,
            affected_outlines=affected_outlines,
        )
        notify(
            run_id=f"deepen.{request_id[:16]}",
            issue_id=request_id,
            phase="world_deepening",
            role="host",
            status="world_effective",
            input_refs=[request_id],
            artifact_id=patch_id,
        )
        return {
            "patch_id": patch_id,
            "request_id": request_id,
            "already_applied": False,
            "parent_edition": parent_edition,
            "target_edition": target_edition,
            "definition_version": next_defn.definition_version,
            "affected_outlines": affected_outlines,
            "quarantined": quarantined,
        }

    def process_world_requests(
        self,
        roles: Any,
        *,
        notify: Callable[..., None] = lambda **kw: None,
        target_volume_id: str | None = None,
        include_reader: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Process ONLY due open world requests. Repeated calls do not re-open resolved meetings."""
        self._project()
        self._reconcile_releases()
        self._recover_handoffs()
        with self._db() as db:
            open_rows = db.execute(
                "SELECT request_id, packet FROM v4_requests WHERE status='open' ORDER BY rowid ASC"
            ).fetchall()
        if not open_rows:
            return []

        state = self.rolling()
        volumes = self._read(self.volumes_path, [])
        due_requests: list[tuple[int, int, dict[str, Any]]] = []

        for req_id, raw_pkt in open_rows:
            req_meta = json.loads(raw_pkt)
            if target_volume_id is not None and str(req_meta.get("volume_id")) != target_volume_id:
                continue
            sched = recalculate_request_schedule(req_meta, rolling_state=state, volumes=volumes)
            if sched["should_cancel"]:
                req_meta["status"] = "deferred"
                req_meta["cancel_reason"] = sched["cancel_reason"]
                with self._db() as db:
                    db.execute(
                        "UPDATE v4_requests SET status='deferred', packet=? WHERE request_id=?",
                        (_encode(req_meta), req_id),
                    )
                try:
                    self.resolve_world_deepening(req_id, status="deferred", note=sched["cancel_reason"])
                except KeyError:
                    pass
                self._audit("world_request_cancelled", request_id=req_id, reason=sched["cancel_reason"])
                continue
            if sched["is_due"] or (
                target_volume_id is not None
                and str(req_meta.get("volume_id")) == target_volume_id
                and sched["outline_number"] == next(
                    (int(v["start_chapter"]) for v in volumes if v.get("volume_id") == target_volume_id),
                    -1,
                )
            ):
                due_requests.append((sched["outline_number"], int(req_meta.get("source_chapter", 0)), req_meta))

        if not due_requests:
            return []

        due_requests.sort(key=lambda item: (item[0], item[1], str(item[2]["request_id"])))
        processed: list[dict[str, Any]] = []

        for _, _, req_meta in due_requests:
            req_id = str(req_meta["request_id"])
            f = self.foundation() or {}
            defn = self.active_definition()
            if defn is None:
                continue
            kb = self.knowledge_base()
            live_state = self.rolling()
            use_reader = (
                include_reader
                if include_reader is not None
                else any(
                    tok in (str(req_meta.get("question", "")) + str(req_meta.get("required_for", "")))
                    for tok in ("揭示", "公开", "读者", "悬念", "期待", "场面")
                )
            )
            meeting = run_deepening_meeting(
                genesis_obj=self,
                req_meta=req_meta,
                foundation=f,
                defn=defn,
                kb=kb,
                rolling_state=live_state,
                roles=roles,
                include_reader=use_reader,
                immediate_plan=None,
                notify=notify,
            )
            patch_res = self.apply_world_delta(
                req_id,
                meeting["delta"],
                pre_quarantined=meeting["pre_quarantined"],
                in_flight_writing=False,
                notify=notify,
            )
            processed.append({**patch_res, "trace": meeting["trace"]})

        return processed

    def run_original_chapter(
        self,
        coordinator: Any,
        roles: Any,
        *,
        task: str = "",
        chapter: int | None = None,
        story_base: int = 0,
        notify: Callable[..., None] = lambda **kw: None,
    ):
        """Run one original chapter end-to-end through ``ProductionCoordinator`` and ``record_result``.

        1. Settles due inter-chapter requests before planning (0 calls if none due).
        2. Intercepts ``ChapterPlan.world_requests``:
           - Runs at most ONE immediate pre-writer deepening meeting if the current chapter
             critically lacks a rule/setting, returning the concluding Author's complete plan
             so WriterMind writes the chapter in a single pass.
           - Seals future requests in the KB transaction, dispatching them only after ``record_result``
             confirms the chapter committed to ``KnowledgeBase``.
        """
        self._project()
        self._reconcile_releases()
        if (self.root / "pending_commit.json").exists():
            self.recover_pending()

        self._recover_handoffs()
        state = self.rolling()
        if state is None:
            raise ValueError("volume_required")
        target_chapter = int(chapter if chapter is not None else state.next_chapter)
        if state.outline_exhausted():
            raise ValueError("volume_finished")
        if target_chapter != state.next_chapter:
            raise ValueError("rolling_chapter_gap")
        kb = self.knowledge_base()
        if any(owner.branch != kb.MAIN or owner.kb.book != kb.book or
               owner.kb.path.resolve() != kb.path.resolve()
               for owner in (coordinator, coordinator.world)):
            raise ValueError("coordinator_project_mismatch")
        if kb.head() != target_chapter - 1:
            raise ValueError("knowledge_head_mismatch")
        provider = getattr(coordinator.narrative_slice_provider, "__self__", None)
        if isinstance(provider, GenesisV3) and provider.root.resolve() != self.root.resolve():
            raise ValueError("coordinator_project_mismatch")
        if not callable(coordinator.compressor):
            raise ValueError("original_compressor_required")

        self.process_world_requests(roles, notify=notify)
        state = self.rolling()
        # Keep the caller's coordinator unchanged, including on interrupted meetings.
        caller = coordinator
        coordinator = copy(caller)
        coordinator.narrative_slice_provider = self.narrative_slice
        coordinator.require_plan_progress = False
        coordinator.max_review_rewrites = 0
        effective_task = task or (
            state.volume_packet_for_chapter(target_chapter)
            .get("chapter_target", {})
            .get("objective", f"推进第{target_chapter}章")
        )

        orig_planner = coordinator.planner
        coordinator.hard_rules = self.public_hard_rules(chapter=target_chapter)

        staged_future_requests: list[dict[str, Any]] = []
        immediate_handled = False

        def wrapped_planner(ctx):
            nonlocal immediate_handled
            plan = orig_planner(ctx)
            raw_reqs = getattr(plan, "world_requests", ())
            if not raw_reqs:
                return plan

            live_f = self.foundation() or {}
            live_defn = self.active_definition()
            live_edition = self._edition_version()
            live_state = self.rolling()
            live_vol = live_state.volume_target if live_state else {}
            live_cursor = live_state.outline_cursor if live_state else ctx.chapter
            live_volumes = self._read(self.volumes_path, [])

            # Reset staged future requests on planner retry so only the accepted plan's requests count!
            staged_future_requests.clear()
            immediate_candidates: list[dict[str, Any]] = []

            for raw_req in raw_reqs:
                bound = bind_world_request(
                    raw_req,
                    book=self.book,
                    source_edition=live_edition,
                    definition_version=live_defn.definition_version if live_defn else 1,
                    source_chapter=ctx.chapter,
                    active_volume=live_vol,
                    outline_cursor=live_cursor,
                    foundation=live_f,
                    defn=live_defn,
                    volumes=live_volumes,
                )
                if not bound["eligible"]:
                    self._audit(
                        "world_request_left_to_binder",
                        chapter=ctx.chapter,
                        trigger_id=bound["trigger_id"],
                        question=bound["question"],
                        reason=bound["eligibility_reason"],
                    )
                    continue
                if bound["is_immediate"]:
                    immediate_candidates.append(bound)
                else:
                    staged_future_requests.append(bound)

            if immediate_candidates and not immediate_handled and live_defn is not None:
                immediate_handled = True
                unique = list({b["dedup_key"]: b for b in immediate_candidates}.values())
                imm_bound = dict(unique[0], related_questions=unique[1:])
                # Use the same ID as V3 without leaving a pending request on bad model output.
                fields = self._request_fields(imm_bound)
                identity = [self.book, fields["chapter"], fields["requester"], fields["topic"], fields["reason"]]
                req_id = sha256(_encode(identity).encode()).hexdigest()[:24]
                reg = dict(imm_bound, request_id=req_id)
                # A failed writer may resume after this exact meeting was already published.
                with self._db() as db:
                    done = db.execute("SELECT 1 FROM v4_patches WHERE request_id=?", (req_id,)).fetchone()
                if not done:
                    meeting = run_deepening_meeting(
                        genesis_obj=self,
                        req_meta=reg,
                        foundation=live_f,
                        defn=live_defn,
                        kb=self.knowledge_base(),
                        rolling_state=live_state,
                        roles=roles,
                        include_reader=False,
                        immediate_plan=plan,
                        notify=notify,
                    )
                    if meeting["updated_plan"] is None:
                        raise ValueError("missing_immediate_plan")
                    if meeting["delta"].get("resolved_trigger_id") != imm_bound["trigger_id"]:
                        raise ValueError("world_request_trigger_mismatch")
                    reg = self._register_bound_request(imm_bound)
                    self.apply_world_delta(
                        reg["request_id"],
                        meeting["delta"],
                        pre_quarantined=meeting["pre_quarantined"],
                        in_flight_writing=False,
                        notify=notify,
                    )
                    coordinator.hard_rules = self.public_hard_rules(chapter=target_chapter)
                    plan = replace(meeting["updated_plan"], world_requests=tuple(staged_future_requests))

            return plan

        def handoff(plan, compression, profile):
            if not compression or compression.get("chapter") != target_chapter:
                raise ValueError("compression_chapter")
            return dict(kind="genesis_v4", volume_id=state.volume_target["volume_id"],
                        plan=plan.to_dict(), compression=compression, reader_profile=dict(profile),
                        requests=staged_future_requests)

        coordinator.planner = wrapped_planner
        from ..production.qwen import original_single_pass
        with original_single_pass():
            result = coordinator.run_chapter(
                chapter=target_chapter, task=effective_task, story_base=story_base,
                handoff_factory=handoff, allow_plan_fallback=False,
            )
        caller.audience_profile = coordinator.audience_profile

        kb = self.knowledge_base()
        if (
            result.committed_version == target_chapter
            and result.draft
            and result.plan
            and result.compression
            and kb.matches_source(target_chapter, result.draft)
        ):
            self.record_result(result, staged_world_requests=staged_future_requests)
        else:
            # Uncommitted/failed chapter: never persist staged future requests!
            staged_future_requests.clear()

        return result


__all__ = ["GenesisV4", "PHASE_INSTRUCTIONS"]
