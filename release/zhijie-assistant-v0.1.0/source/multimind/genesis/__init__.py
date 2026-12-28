"""Original fiction workspace. Importing this package never starts a model."""

from .studio import Genesis
from .research import GenesisV2
from .v3 import GenesisV3, NarrativeTag, CreationBrief, WorldDeepeningRequest
from .v4 import GenesisV4
from .objects import ObjectWorld
from .world import opening, shortage

__all__ = ["Genesis", "GenesisV2", "GenesisV3", "GenesisV4", "NarrativeTag", "CreationBrief",
           "WorldDeepeningRequest", "ObjectWorld", "opening", "shortage"]
