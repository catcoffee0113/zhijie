"""Branch-local world simulations for the canonical LitMind architecture.

The sandbox wraps the existing :mod:`world196` transaction engine. A trial is
always evaluated on an isolated ``WorldEngine.branch()``. It never changes the
parent engine or the KnowledgeBase. A caller must explicitly commit a trial to
the selected sandbox branch after reviewing the result.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, Any

from .world196 import Evidence, Transaction, WorldEngine, WorldState


OperationBuilder = Callable[[Transaction], Any]


@dataclass
class WorldTrial:
    """A proposed branch event and its simulated state."""

    branch: str
    accepted: bool
    state: WorldState
    transaction: Transaction | None = None
    error: str | None = None

    @property
    def digest(self) -> str:
        return self.state.digest()

    @property
    def event_count(self) -> int:
        return len(self.state.events)

    def commit(self):
        """Commit this event to the isolated sandbox branch.

        This operation never writes a KnowledgeBase. It returns the committed
        ``EventRecord`` so the Coordinator can decide separately whether a
        selected branch should become canonical.
        """
        if not self.accepted or self.transaction is None:
            raise ValueError("trial_not_accepted")
        event = self.transaction.commit()
        self.state = self.transaction.engine.state
        self.transaction = None
        return event

    def rollback(self):
        if self.transaction is not None:
            self.transaction.rollback()
            self.transaction = None


class WorldSandbox:
    """Manage isolated named branches over a WorldEngine state."""

    def __init__(self, engine: WorldEngine, *, root: str = "main"):
        if not isinstance(engine, WorldEngine):
            raise TypeError("world_engine")
        if not isinstance(root, str) or not root.strip():
            raise ValueError("root_branch")
        self._branches: dict[str, WorldEngine] = {root: engine.branch()}
        self.root = root

    @property
    def branches(self) -> tuple[str, ...]:
        return tuple(sorted(self._branches))

    def engine(self, branch: str = "main") -> WorldEngine:
        try:
            return self._branches[branch]
        except KeyError as exc:
            raise ValueError("unknown_sandbox_branch") from exc

    def fork(self, name: str, *, from_branch: str = "main") -> WorldEngine:
        if not isinstance(name, str) or not name.strip() or name in self._branches:
            raise ValueError("sandbox_branch")
        self._branches[name] = self.engine(from_branch).branch()
        return self._branches[name]

    def trial(self, *, branch: str, order: tuple[int, int], evidence: Evidence,
              label: str, build: OperationBuilder) -> WorldTrial:
        """Build and simulate one event without changing the branch state."""
        engine = self.engine(branch)
        tx = engine.begin(order, evidence, label)
        try:
            result = build(tx)
            if isinstance(result, Transaction) and result is not tx:
                raise TypeError("operation_builder_transaction")
            state = tx.simulate()
            return WorldTrial(branch, True, state, tx)
        except Exception as exc:
            tx.rollback()
            return WorldTrial(branch, False, engine.state,
                              error=f"{type(exc).__name__}:{exc}")

    def snapshot(self, branch: str = "main") -> Mapping[str, Any]:
        """Return a compact privileged state summary for model review."""
        state = self.engine(branch).state
        return {
            "branch": branch,
            "version": state.version,
            "digest": state.digest(),
            "entities": len(state.entities),
            "active_relations": sum(1 for row in state.relations.values()
                                     if row.status == "active"),
            "events": len(state.events),
        }


__all__ = ["WorldSandbox", "WorldTrial"]
