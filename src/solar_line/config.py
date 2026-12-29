"""Loads and validates config/line.yaml."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class Check(BaseModel, extra="forbid"):
    metric: str
    unit: str
    limit: Literal["max", "min"]
    warn: float
    fail: float
    defect: str
    on_fail: Literal["rework", "scrap", "downgrade"]
    caused_by: str = ""
    typical: tuple[float, float]

    @model_validator(mode="after")
    def limits_in_order(self):
        if (self.fail - self.warn) * (1 if self.limit == "max" else -1) <= 0:
            raise ValueError(f"{self.metric}: fail must be further out than warn")
        return self

    def grade(self, value: float) -> Literal["ok", "borderline", "fail"]:
        sign = 1 if self.limit == "max" else -1
        if (value - self.fail) * sign >= 0:
            return "fail"
        return "borderline" if (value - self.warn) * sign > 0 else "ok"


class Station(BaseModel, extra="forbid"):
    id: str
    name: str
    checks: list[Check] = Field(min_length=1)
    gate: bool = False
    return_to: str = ""


class Line(BaseModel, extra="forbid"):
    max_reworks: int
    stations: list[Station]

    @model_validator(mode="after")
    def fill_defaults(self):
        ids = [s.id for s in self.stations]
        if len(ids) != len(set(ids)):
            raise ValueError("Station ids must be unique")
        for station in self.stations:
            station.return_to = station.return_to or station.id
            if station.return_to not in ids:
                raise ValueError(f"{station.id}: unknown return_to {station.return_to}")
            for check in station.checks:
                check.caused_by = check.caused_by or station.id
                if check.caused_by not in ids:
                    raise ValueError(f"{check.metric}: unknown caused_by {check.caused_by}")
        return self

    def after(self, station_id: str) -> str | None:
        ids = [s.id for s in self.stations]
        i = ids.index(station_id) + 1
        return ids[i] if i < len(ids) else None


def load_line(path: Path = Path("config/line.yaml")) -> Line:
    return Line.model_validate(yaml.safe_load(path.read_text()))
