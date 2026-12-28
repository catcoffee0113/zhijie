"""Production entry points built on the transactional coordinator.

The normal :func:`run_one` helper is convenient when all services can stay
resident.  Real local inference usually cannot keep Qwen3-14B and the LitMind
checkpoint on an 8 GB card at the same time, so :func:`run_staged` provides a
resource-aware variant.  It opens Qwen for planning and writing, releases it,
opens LitMind for chapter evidence extraction, releases it, and finally opens
Qwen again for ledger binding.  The coordinator still owns the only database
write, and the chapter is committed atomically exactly as in ``run_one``.

``roles_factory`` is deliberately a small protocol rather than a dependency
on one runtime.  It receives a stage name (``"plan_writer"`` or ``"binder"``)
and may return either a roles object, a ``QwenProductionClient``, or a context
manager yielding either.  Returned objects with ``close``/``release`` are
closed at the end of their stage.  This makes the function usable with the
existing local Qwen server as well as test doubles.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from ..knowledge197 import KnowledgeBase
from ..world196 import WorldEngine
from .coordinator import ProductionCoordinator
from .litmind import LitMindService
from .qwen import QwenProductionClient


@contextmanager
def _managed(resource: Any) -> Iterator[Any]:
    """Yield a resource and release it, regardless of its factory shape."""
    if hasattr(resource, "__enter__") and hasattr(resource, "__exit__"):
        with resource as value:
            yield value
        return
    try:
        yield resource
    finally:
        # Runtime wrappers commonly expose either spelling.  Do not require a
        # close method from simple fakes or from a stateless HTTP role router.
        for name in ("close", "release", "shutdown"):
            method = getattr(resource, name, None)
            if callable(method):
                method()
                break


class _StagedQwen:
    """Keep one Qwen residency across plan+write, then open a binder stage."""

    def __init__(self, factory: Callable[[str], Any], *, prefix: str):
        if not callable(factory):
            raise TypeError("roles_factory")
        self.factory = factory
        self.prefix = prefix
        self._stage = None
        self._client = None
        self._roles = None
        self._trace_rows: list[dict[str, Any]] = []

    def _open(self, name: str):
        if self._client is not None:
            return self._client
        manager = _managed(self.factory(name))
        roles = manager.__enter__()
        self._stage = manager
        self._roles = roles
        self._client = (roles if isinstance(roles, QwenProductionClient)
                        else QwenProductionClient(roles, prefix=self.prefix))
        return self._client

    def plan(self, context):
        return self._open("plan_writer").plan(context)

    def muse(self, context):
        return self._open("plan_writer").muse(context)

    def actor(self, context, plan=None):
        return self._open("plan_writer").actor(context, plan)

    def select_cast(self, context):
        return self._open("plan_writer").select_cast(context)

    def write(self, context):
        try:
            # A preflight check runs between plan and write.  Keeping this same
            # residency avoids loading the 14B weights twice before prose.
            return self._open("plan_writer").write(context)
        finally:
            self.close()

    def review(self, draft, context, *, recent_text=""):
        """Run ReaderMind in its own residency after the writer is released."""
        client = self._open("reader")
        try:
            return client.review(draft, context, recent_text=recent_text)
        finally:
            self.close()

    def rewrite(self, draft, review, context):
        """Rewrite one complete chapter in a fresh writer residency."""
        client = self._open("rewrite_writer")
        try:
            return client.rewrite(draft, review, context)
        finally:
            self.close()

    def bind(self, draft, context, candidates):
        # The writer stage has already closed its resources.  Binder receives a
        # fresh Qwen residency and is always released even on malformed output.
        manager = _managed(self.factory("binder"))
        try:
            roles = manager.__enter__()
            client = (roles if isinstance(roles, QwenProductionClient)
                      else QwenProductionClient(roles, prefix=self.prefix))
            result = client.bind(draft, context, candidates)
            self._collect_trace(client)
            return result
        finally:
            manager.__exit__(None, None, None)

    def close(self):
        manager, self._stage = self._stage, None
        if self._client is not None:
            self._collect_trace(self._client)
        self._client = None
        self._roles = None
        if manager is not None:
            manager.__exit__(None, None, None)

    def _collect_trace(self, client):
        """Capture role/provider metadata before a staged model is released.

        Local ``long205`` roles expose exact model, weight hash and request
        fingerprints. Other routers are still recorded with explicit
        ``unknown`` values rather than being presented as local checkpoints.
        """
        roles = getattr(client, "roles", None)
        calls = getattr(roles, "calls", {}) if roles is not None else {}
        spec = getattr(roles, "spec", {}) if roles is not None else {}
        routes = spec.get("routes", {}) if isinstance(spec, dict) else {}
        metadata = getattr(roles, "metadata", None)
        metadata = metadata() if callable(metadata) else (metadata if isinstance(metadata, dict) else {})
        for item in getattr(client, "role_trace", ()):
            rid, role = item.get("request_id", ""), item.get("role", "")
            call = calls.get(rid, {}) if isinstance(calls, dict) else {}
            route = routes.get(role, {}) if isinstance(routes, dict) else {}
            row = {
                "role": role, "request_id": rid,
                "model": route.get("model", "unknown"),
                "weights": route.get("sha256", "unknown"),
                "input_hash": call.get("prompt", "unknown"),
                "output_hash": call.get("result", "unknown"),
            }
            if metadata:
                row["router_metadata"] = metadata
                # TrainedRoleRouter records exact weight hashes per role.
                trained = metadata.get("trained", metadata)
                if isinstance(trained, dict):
                    row["provider"] = trained.get("provider", row.get("provider", "unknown"))
                    row["model"] = trained.get("model", row.get("model", "unknown"))
                    checks = trained.get("role_checkpoints", trained.get("weights", {}))
                    if isinstance(checks, dict):
                        key = role if role in checks else {
                            "muse": "MuseMind", "actor": "ActorMind",
                            "author": "AuthorMind", "writer": "WriterMind",
                        }.get(role, role)
                        if key in checks:
                            row["weights"] = checks[key]
            if row not in self._trace_rows:
                self._trace_rows.append(row)

    def trace(self):
        if self._client is not None:
            self._collect_trace(self._client)
        return tuple(self._trace_rows)


class _StagedLitMind(LitMindService):
    """A LitMindService facade that loads the CUDA model only for postflight."""

    def __init__(self, factory: Callable[[str], Any], *, window: int = 510,
                 min_confidence: float = 0.5, max_candidates: int = 32,
                 hard_checker=None):
        # Do not call ``_load`` in this facade.  The actual model is supplied by
        # the stage factory and is released as soon as postflight completes.
        super().__init__(None, window=window, min_confidence=min_confidence,
                         max_candidates=max_candidates,
                         hard_checker=hard_checker)
        if not callable(factory):
            raise TypeError("litmind_factory")
        self.factory = factory

    def preflight(self, plan, context):
        # Preflight is rule-only in the production LitMind contract.  Keeping
        # it local avoids an unnecessary CUDA residency before writing.
        return super().preflight(plan, context)

    def postflight(self, draft, context):
        manager = _managed(self.factory("postflight"))
        try:
            service = manager.__enter__()
            if isinstance(service, LitMindService):
                return service.postflight(draft, context)
            # A factory may return the trained LightLitMind object directly.
            return LitMindService(service, window=self.window,
                                  min_confidence=self.min_confidence,
                                  max_candidates=self.max_candidates).postflight(
                                      draft, context)
        finally:
            manager.__exit__(None, None, None)

    def close(self):
        # No persistent model is held by this facade.  Included for symmetry
        # with the regular service and for callers that use a generic cleanup.
        self._model = None


def _client_trace(client: QwenProductionClient):
    """Return auditable provider metadata for a non-staged client."""
    roles = getattr(client, "roles", None)
    calls = getattr(roles, "calls", {}) if roles is not None else {}
    spec = getattr(roles, "spec", {}) if roles is not None else {}
    routes = spec.get("routes", {}) if isinstance(spec, dict) else {}
    metadata = getattr(roles, "metadata", None)
    metadata = metadata() if callable(metadata) else (metadata if isinstance(metadata, dict) else {})
    rows = []
    for item in getattr(client, "role_trace", ()):
        role, rid = item.get("role", ""), item.get("request_id", "")
        call = calls.get(rid, {}) if isinstance(calls, dict) else {}
        route = routes.get(role, {}) if isinstance(routes, dict) else {}
        row = {"role": role, "request_id": rid,
               "model": route.get("model", "unknown"),
               "weights": route.get("sha256", "unknown"),
               "input_hash": call.get("prompt", "unknown"),
               "output_hash": call.get("result", "unknown")}
        if metadata:
            row["router_metadata"] = metadata
        rows.append(row)
    return tuple(rows)


def run_one(*, kb: KnowledgeBase, branch: str, chapter: int, task: str,
            recent_text: str, roles, litmind: LitMindService | None = None,
            previous_chapter_text: str = "",
            reader=None, rewriter=None, max_review_rewrites: int = 0,
            hard_rules: Iterable[str] = (), story_base: int = 0,
            audience_profile: dict[str, Any] | None = None,
            require_world_engine: bool = True,
            require_collaborators: bool = True):
    """Run one complete chapter using the current Qwen role router.

    ``roles`` is the existing long205 role adapter. LitMind is injected so
    tests can use a fake extractor and production can control GPU residency.
    """
    client = QwenProductionClient(roles, prefix=f"production.c{chapter}")
    service = litmind or LitMindService()
    coordinator = ProductionCoordinator(
        kb, branch=branch, litmind=service, planner=client.plan,
        writer=client.write, binder=client.bind, muse=client.muse,
        actor=client.actor, cast_selector=client.select_cast,
        hard_rules=hard_rules,
        reader=reader, rewriter=rewriter,
        max_review_rewrites=max_review_rewrites,
        world_engine=WorldEngine(kb.book),
        audience_profile=audience_profile,
        require_world_engine=require_world_engine,
        require_collaborators=require_collaborators,
        role_trace_provider=lambda: _client_trace(client),
    )
    return coordinator.run_chapter(
        chapter=chapter, task=task, recent_text=recent_text,
        previous_chapter_text=previous_chapter_text,
        story_base=story_base,
    )


def run_staged(*, kb: KnowledgeBase, branch: str, chapter: int, task: str,
               recent_text: str, roles_factory: Callable[[str], Any],
               litmind_factory: Callable[[str], Any],
               previous_chapter_text: str = "",
               reader=None, rewriter=None, max_review_rewrites: int = 0,
               hard_rules: Iterable[str] = (), story_base: int = 0,
               audience_profile: dict[str, Any] | None = None,
               prefix: str | None = None, litmind_window: int = 510,
               litmind_min_confidence: float = 0.5,
               litmind_max_candidates: int = 32,
               hard_checker=None, enable_collaborators: bool = True,
               require_world_engine: bool = True):
    """Run one chapter while explicitly staging GPU-backed services.

    The calls occur in this order when collaborators are enabled.

    ``MuseMind → AuthorMind(cast+provisional plan) → ActorMind → AuthorMind(final plan) →
    LitMind(preflight rules) → Qwen(write) →
    ReaderMind → optional whole-chapter rewrite → LitMind(postflight) → Qwen(bind) →
    KnowledgeBase.append``

    ``plan`` and ``write`` share one Qwen residency.  ``bind`` gets a fresh
    residency after LitMind has been released.  A failed preflight or malformed
    claim still closes every open stage in the ``finally`` block.
    """
    prefix = prefix or f"production.c{chapter}"
    qwen = _StagedQwen(roles_factory, prefix=prefix)
    litmind = _StagedLitMind(
        litmind_factory, window=litmind_window,
        min_confidence=litmind_min_confidence,
        max_candidates=litmind_max_candidates,
        hard_checker=hard_checker,
    )
    # When no custom facade is supplied, the staged runner still wires the
    # real ReaderMind and whole-chapter rewrite calls. This keeps the default
    # production path auditable instead of silently omitting the reader stage.
    # Existing low-cost callers can omit the reader stage entirely. Production
    # callers that request the soft review loop (or pass a custom reader) get
    # the real staged facade automatically. A zero rewrite budget remains a
    # deliberate evaluation opt-in through ``reader=...``.
    reader_fn = reader
    if reader_fn is None and max_review_rewrites > 0:
        reader_fn = lambda draft, context: qwen.review(
            draft, context, recent_text=recent_text)
    rewriter_fn = rewriter or (qwen.rewrite if reader_fn is not None else None)
    coordinator = ProductionCoordinator(
        kb, branch=branch, litmind=litmind,
        planner=qwen.plan, writer=qwen.write, binder=qwen.bind,
        muse=qwen.muse if enable_collaborators else None,
        actor=qwen.actor if enable_collaborators else None,
        cast_selector=qwen.select_cast if enable_collaborators else None,
        reader=reader_fn, rewriter=rewriter_fn,
        max_review_rewrites=max_review_rewrites,
        hard_rules=hard_rules,
        audience_profile=audience_profile,
        world_engine=WorldEngine(kb.book),
        require_world_engine=require_world_engine,
        require_collaborators=enable_collaborators,
        role_trace_provider=qwen.trace,
    )
    try:
        return coordinator.run_chapter(
            chapter=chapter, task=task, recent_text=recent_text,
            previous_chapter_text=previous_chapter_text,
            story_base=story_base,
        )
    finally:
        qwen.close()
        litmind.close()


def real_local_factories(runtime_root: str | Path, spec: dict[str, Any]):
    """Return factories for the actual local Qwen3 and LitMind checkpoints.

    The returned Qwen factory uses ``long205.runtime.workers``.  That runtime
    validates the configured hashes and starts Qwen3-14B for planning and
    Qwen3-8B for full-chapter prose. LitMind is loaded only for the ``postflight``
    stage and is wrapped in ``LitMindService`` so its CUDA tensors are released
    before the binder Qwen stage starts.
    """
    root = Path(runtime_root)

    def roles_factory(stage: str):
        from ..long205.runtime import workers
        return workers(root / f"qwen-{stage}", spec, offline=False)

    def litmind_factory(stage: str):
        if stage != "postflight":
            raise ValueError("litmind_stage")
        from .litmind import LightLitMind
        return LitMindService(LightLitMind())

    return roles_factory, litmind_factory


def remote_roles_factory(primary: str, *, backup: str | None = None,
                         primary_model: str | None = None,
                         backup_model: str | None = None):
    """Build a stage factory backed by GPT, Gemini, DeepSeek, Qwen, or a
    compatible private endpoint.

    The factory deliberately creates a fresh stateless router for each stage.
    Prompt/result caching belongs to ``QwenCluster`` and the KnowledgeBase
    remains outside the provider, so a provider cannot write world state.
    API keys are read from the preset environment variables in
    :mod:`multimind.providers`.
    """
    from ..providers import build_router

    def factory(stage: str):
        del stage
        return build_router(primary, backup_name=backup,
                            primary_model=primary_model,
                            backup_model=backup_model)

    return factory


def trained_hybrid_roles_factory(fallback_factory: Callable[[str], Any], *,
                                checkpoint_dir: str | Path = "autotrain191"):
    """Use the trained MuseMind/ActorMind adapters with a strong provider.

    The fallback remains responsible for AuthorMind, WriterMind and binder
    roles.  MuseMind and ActorMind are intercepted by the explicit checkpoint
    adapter, so a trace can prove which weights produced each proposal.
    """
    from .trained_roles import HybridRoleRouter, TrainedRoleRouter

    def factory(stage: str):
        fallback = fallback_factory(stage)
        trained = TrainedRoleRouter(checkpoint_dir=checkpoint_dir,
                                    fallback=None)
        return HybridRoleRouter(trained, fallback)

    return factory


def remote_role_routes_factory(routes: dict[str, tuple[str, str | None]]):
    """Build a factory with explicit provider routes per role.

    ``routes`` maps a role such as ``writer`` or ``verifier`` to
    ``(primary_provider, backup_provider)``.  Unlisted roles use the
    ``default`` route.  This keeps a strong writer separate from a cheaper
    reviewer without changing Coordinator or QwenProductionClient.
    """
    from ..providers import RoleProviderRouter, RoleRouter, ProviderRoles, provider_config

    def factory(stage: str):
        del stage
        built = {}
        for role, (primary_name, backup_name) in routes.items():
            primary = ProviderRoles(provider_config(primary_name))
            backup = (ProviderRoles(provider_config(backup_name))
                      if backup_name else None)
            built[role] = RoleRouter(primary, backup)
        return RoleProviderRouter(built)

    return factory


def run_real_local(*, kb: KnowledgeBase, branch: str, chapter: int,
                   task: str, recent_text: str,
                   runtime_root: str | Path, spec: dict[str, Any],
                   hard_rules: Iterable[str] = (), story_base: int = 0,
                   audience_profile: dict[str, Any] | None = None,
                   prefix: str | None = None, litmind_window: int = 510,
                   litmind_min_confidence: float = 0.5,
                   litmind_max_candidates: int = 32,
                   hard_checker=None):
    """Run one chapter with the real local Qwen3-14B and LitMind weights."""
    roles_factory, litmind_factory = real_local_factories(runtime_root, spec)
    return run_staged(
        kb=kb, branch=branch, chapter=chapter, task=task,
        recent_text=recent_text, roles_factory=roles_factory,
        litmind_factory=litmind_factory, hard_rules=hard_rules,
        story_base=story_base, prefix=prefix,
        audience_profile=audience_profile,
        litmind_window=litmind_window,
        litmind_min_confidence=litmind_min_confidence,
        litmind_max_candidates=litmind_max_candidates,
        hard_checker=hard_checker, enable_collaborators=True,
    )
