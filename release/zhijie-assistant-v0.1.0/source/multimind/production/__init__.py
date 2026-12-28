"""Production multi-mind pipeline.

Qwen handles planning and prose, LitMind supplies evidence candidates, and
KnowledgeBase owns all state commits.
"""

from .contracts import (
    ActorAdvice, CandidateEvidence, CanonicalStateSnapshot, ChapterPlan, EvidenceSpan,
    GuardConflict, GuardReport, LedgerClaim, LedgerProposal, PlanBeat,
    MuseProposal, ReaderEmotionPoint, ReaderReview, WriterContext,
)
from .context import compile_writer_context, writer_payload, prompt_context
from .coordinator import ChapterRunResult, ProductionCoordinator
from .ledger import build_entries
from .engine import validate_world
from .litmind import LitMindService, WorldExtraction
from .qwen import QwenProductionClient
from .qwen_world_reasoner import QwenWorldReasoner
from .narrative import (BookFoundation, BookPlan, VolumePlan, PlannedChapter,
                        NarrativePlanStore, RollingNarrativeState,
                        RollingNarrativeStore)
from .state import fork_for_run, snapshot_from_kb, snapshot_from_view_packet
from .run import (real_local_factories, run_one, run_real_local, run_staged,
                  trained_hybrid_roles_factory)
from .ingest import SourceInitializationResult, initialize_source
from .trained_roles import TrainedRoleAdapter, TrainedRoleRouter, HybridRoleRouter
from .abstract_input import AbstractWorldInput
from .style import StyleProfile, extract_style_profile, load_style_profile, save_style_profile, default_style_profile
from ..world_interface import UnifiedWorldInterface, WorldSubmission

__all__ = [
    "ActorAdvice", "CandidateEvidence", "CanonicalStateSnapshot", "ChapterPlan",
    "EvidenceSpan", "GuardConflict", "GuardReport", "LedgerClaim",
    "LedgerProposal", "PlanBeat", "MuseProposal", "ReaderEmotionPoint",
    "ReaderReview", "WriterContext",
    "compile_writer_context", "writer_payload", "prompt_context", "ChapterRunResult",
    "ProductionCoordinator", "build_entries", "LitMindService", "WorldExtraction",
    "validate_world",
    "fork_for_run", "snapshot_from_kb", "snapshot_from_view_packet",
    "QwenProductionClient", "QwenWorldReasoner",
    "BookFoundation", "BookPlan", "VolumePlan", "PlannedChapter", "NarrativePlanStore",
    "RollingNarrativeState", "RollingNarrativeStore",
    "run_one", "run_staged", "real_local_factories", "run_real_local",
    "SourceInitializationResult", "initialize_source",
    "trained_hybrid_roles_factory", "TrainedRoleAdapter", "TrainedRoleRouter",
    "HybridRoleRouter",
    "AbstractWorldInput",
    "StyleProfile", "extract_style_profile", "load_style_profile",
    "save_style_profile", "default_style_profile",
    "UnifiedWorldInterface", "WorldSubmission",
]
