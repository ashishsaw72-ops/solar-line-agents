"""The station agent: read this machine's sensors and judge them against its limits."""

from solar_line.config import Station


def inspect(station: Station, readings: dict[str, float]) -> list[dict]:
    """Return one finding for each check that isn't clean."""
    findings = []
    for check in station.checks:
        value = readings.get(check.metric)
        if value is None:
            # No reading is not a pass.
            raise ValueError(f"{station.id} gave no reading for {check.metric}")
        grade = check.grade(value)
        if grade != "ok":
            findings.append(
                {
                    "station": station.id,
                    "defect": check.defect,
                    "metric": check.metric,
                    "value": value,
                    "unit": check.unit,
                    "fail_limit": check.fail,
                    "grade": grade,
                    "on_fail": check.on_fail,
                    "caused_by": check.caused_by,
                }
            )
    return findings
