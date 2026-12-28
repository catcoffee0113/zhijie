"""Adapter for the trained 191/194 role checkpoints.

The historical ``roles193.Roles`` API is text based and uses the role names
``AuthorMind``/``ActorMind``/``MuseMind``/``WriterMind``.  Production uses a
structured ``ask(role, request_id, prompt, schema, limit)`` protocol.  This
adapter is the explicit boundary between them.  It never presents a Qwen
fallback as a trained checkpoint and exposes hashes for the run manifest.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from .. import STORE


ROLE_MAP = {
    "muse": "MuseMind",
    "actor": "ActorMind",
    "author": "AuthorMind",
    "writer": "WriterMind",
}


def _parse_json(text: str) -> dict[str, Any]:
    text = str(text).strip()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        begin, end = text.find("{"), text.rfind("}")
        if begin < 0 or end <= begin:
            raise ValueError("trained_role_non_json") from None
        try:
            value = json.loads(text[begin:end + 1])
        except json.JSONDecodeError:
            raise ValueError("trained_role_non_json") from None
    if not isinstance(value, dict):
        raise ValueError("trained_role_contract")
    return value


class TrainedRoleRouter:
    """Load one explicit role-checkpoint family on demand.

    ``checkpoint_dir`` may be ``autotrain191`` or ``fit194``.  The model is
    loaded lazily, which lets a staged runner release it before Qwen3-14B is
    opened on an 8 GB GPU.
    """

    def __init__(self, checkpoint_dir: str | Path = "autotrain191", *,
                 fallback: Any | None = None, backend: Any | None = None):
        self.checkpoint_dir = (STORE / checkpoint_dir if isinstance(checkpoint_dir, str)
                               else Path(checkpoint_dir))
        self.fallback = fallback
        self._roles = None
        self._hashes: dict[str, str] = {}
        self.role_trace: list[dict[str, Any]] = []
        self.backend = backend
        for name in ROLE_MAP.values():
            path = self.checkpoint_dir / (name + ".pt")
            if path.is_file():
                self._hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()

    def metadata(self) -> dict[str, Any]:
        return {
            "provider": "local-trained-role193",
            "model": "Qwen3-1.7B-role-adapter",
            "checkpoint_dir": str(self.checkpoint_dir),
            "role_checkpoints": dict(self._hashes),
        }

    def _load(self):
        if self.backend is not None:
            return self.backend
        if self._roles is None:
            from ..roles193 import Roles
            self._roles = Roles(checkpoint_dir=self.checkpoint_dir)
        return self._roles

    def ask(self, role: str, request_id: str, task: str,
            schema: Mapping[str, Any], limit: int):
        role = str(role).lower()
        mapped = ROLE_MAP.get(role)
        if mapped is None:
            if self.fallback is None:
                raise RuntimeError("trained_role_unavailable:" + role)
            result = self.fallback.ask(role, request_id, task, schema, limit)
            return result
        properties = schema.get("properties", {}) if isinstance(schema, Mapping) else {}
        instruction = (task + "\n只返回一个JSON对象，不要Markdown，不要解释。JSON结构必须符合：" +
                       json.dumps(schema, ensure_ascii=False))
        backend = self._load()
        if self.backend is not None:
            result = backend.ask(mapped, instruction, task,
                                 cap=max(64, min(int(limit), 768)))
            text = result if isinstance(result, str) else result.get("text", "")
        else:
            result = backend.ask(mapped, instruction, task,
                                 cap=max(64, min(int(limit), 768)))
            text = result.get("text", "")
        value = _parse_json(text)
        missing = [name for name in properties if name not in value]
        if missing:
            raise ValueError("trained_role_missing_fields:" + ",".join(missing))
        self.role_trace.append({
            "role": role, "request_id": request_id,
            "provider": self.metadata()["provider"], "model": self.metadata()["model"],
            "weights": dict(self._hashes), "output_hash": hashlib.sha256(
                json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
        })
        return value

    def close(self):
        if self._roles is not None:
            close = getattr(self._roles, "close", None)
            if callable(close):
                close()
            self._roles = None
        close = getattr(self.fallback, "close", None)
        if callable(close):
            close()


TrainedRoleAdapter = TrainedRoleRouter


class HybridRoleRouter:
    """Route creative roles to trained adapters and the remaining roles to a
    separately configured strong provider.  The route is explicit in metadata.
    """
    def __init__(self, trained: TrainedRoleRouter, fallback: Any):
        self.trained = trained
        self.fallback = fallback
        self.role_trace: list[dict[str, Any]] = []

    @property
    def metadata(self):
        return {
            "provider": "hybrid-trained-plus-provider",
            "trained": self.trained.metadata(),
            "fallback": getattr(self.fallback, "metadata", lambda: {"provider": "unknown"})()
            if callable(getattr(self.fallback, "metadata", None)) else {"provider": "unknown"},
        }

    def ask(self, role, request_id, task, schema, limit):
        target = self.trained if str(role).lower() in {"muse", "actor"} else self.fallback
        result = target.ask(role, request_id, task, schema, limit)
        rows = getattr(target, "role_trace", ())
        if rows:
            self.role_trace.extend(rows[len(self.role_trace):])
        return result

    def close(self):
        for target in (self.trained, self.fallback):
            close = getattr(target, "close", None)
            if callable(close):
                close()

__all__ = ["TrainedRoleRouter", "TrainedRoleAdapter", "HybridRoleRouter", "ROLE_MAP"]
