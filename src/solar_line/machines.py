"""Where readings come from. Replace SimulatedMachines with your OPC UA, MES or camera client."""

import random
from dataclasses import dataclass
from typing import Protocol

from solar_line.config import Station


class Machines(Protocol):
    def read(
        self, panel: int, station: Station, attempt: int, repairs: dict[str, int]
    ) -> dict[str, float]: ...


@dataclass(frozen=True)
class SimulatedMachines:
    """Random but repeatable readings. The same seed always gives the same shift."""

    seed: int = 7
    fault_rate: float = 0.008
    # From this panel on, one machine drifts and causes defects until it is repaired.
    drift_station: str = "stringing"
    drift_from: int = 25
    drift_rate: float = 0.3

    def read(self, panel, station, attempt, repairs):
        readings = {}
        for check in station.checks:
            rng = random.Random(f"{self.seed}/{panel}/{station.id}/{check.metric}/{attempt}")
            drifting = (
                check.caused_by == self.drift_station
                and panel >= self.drift_from
                and self.drift_station not in repairs
            )
            rate = self.drift_rate if drifting and attempt == 1 else self.fault_rate
            if rng.random() < rate:
                # Lands anywhere from just past warn to well past fail.
                value = check.warn + (check.fail - check.warn) * rng.uniform(0.1, 2.0)
            else:
                value = rng.gauss(*check.typical)
            whole = check.unit in {"cells", "joints", "count"}
            readings[check.metric] = max(0.0, round(value, 0 if whole else 3))
        return readings
