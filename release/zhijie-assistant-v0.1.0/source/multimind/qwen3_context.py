"""Qwen3 long-context profiles shared by local inference and training.

The base Qwen3-8B checkpoint has a 32K native context.  YaRN is enabled only
when a larger target is explicitly requested.  Keeping this decision in one
small, dependency-free module prevents local servers and training jobs from
silently using different RoPE settings.
"""
from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Qwen3ContextProfile:
    """A validated context profile for Qwen3-8B."""

    native_tokens: int = 32_768
    target_tokens: int = 32_768
    original_tokens: int = 32_768
    rope_type: str = "none"

    def __post_init__(self) -> None:
        if self.native_tokens <= 0 or self.original_tokens <= 0:
            raise ValueError("context_lengths_must_be_positive")
        if self.target_tokens < self.native_tokens and self.rope_type != "none":
            raise ValueError("rope_scaling_for_shorter_context")
        if self.target_tokens <= self.native_tokens:
            if self.rope_type != "none":
                raise ValueError("rope_scaling_not_needed")
        elif self.rope_type != "yarn":
            raise ValueError("qwen3_long_context_requires_yarn")

    @property
    def yarn_factor(self) -> float:
        if self.rope_type == "none":
            return 1.0
        return self.target_tokens / self.original_tokens

    @property
    def uses_yarn(self) -> bool:
        return self.rope_type == "yarn"

    def llama_server_args(self) -> list[str]:
        """Return arguments understood by current llama.cpp server builds."""
        args = ["-c", str(self.target_tokens)]
        if self.uses_yarn:
            args += [
                "--rope-scaling", "yarn",
                "--rope-scale", _format_factor(self.yarn_factor),
                "--yarn-orig-ctx", str(self.original_tokens),
            ]
        return args

    def rope_scaling_config(self) -> dict[str, object] | None:
        """Return a Transformers/LLaMA-Factory compatible override."""
        if not self.uses_yarn:
            return None
        return {
            "rope_type": "yarn",
            "factor": self.yarn_factor,
            "original_max_position_embeddings": self.original_tokens,
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "native_tokens": self.native_tokens,
            "target_tokens": self.target_tokens,
            "original_tokens": self.original_tokens,
            "rope_type": self.rope_type,
            "yarn_factor": self.yarn_factor,
        }


def _format_factor(value: float) -> str:
    return str(int(value)) if value.is_integer() else f"{value:.6g}"


def profile_for_target(target_tokens: int) -> Qwen3ContextProfile:
    """Build the recommended profile for 32K, 64K, 124Ki-token, or 128K evaluation."""
    target_tokens = int(target_tokens)
    if target_tokens not in {32_768, 65_536, 126_976, 131_072}:
        raise ValueError("supported_qwen3_targets_are_32768_65536_126976_131072")
    return Qwen3ContextProfile(
        target_tokens=target_tokens,
        rope_type="none" if target_tokens <= 32_768 else "yarn",
    )


def profile_from_env() -> Qwen3ContextProfile:
    """Read the production profile, defaulting to the measured 64K target."""
    raw = os.getenv("MULTIMIND_QWEN3_CONTEXT", "65536").strip()
    return profile_for_target(int(raw))

