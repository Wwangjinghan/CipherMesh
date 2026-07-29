from __future__ import annotations

import random
from dataclasses import dataclass

from .schemas import FaultProfile, FaultType


@dataclass
class FaultInjector:
    profile: FaultProfile
    occurrences: int = 0

    def trigger(self, target: str, attempt: int) -> FaultType | None:
        if self.profile.fault_type == FaultType.NONE:
            return None
        if target != self.profile.target or attempt != self.profile.trigger_attempt:
            return None
        if self.occurrences >= self.profile.maximum_occurrences:
            return None
        random.Random(self.profile.deterministic_seed).random()
        self.occurrences += 1
        return self.profile.fault_type

    def reset(self) -> None:
        self.occurrences = 0
