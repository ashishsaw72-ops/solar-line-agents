"""Where the language model fits: it advises people. It never overrides a limit."""

import json
from typing import Protocol


class Advisor(Protocol):
    def on_panel(self, panel: int, station: str, findings: list[dict]) -> str: ...
    def on_machine(self, station: str, findings: list[dict]) -> str: ...


class RuleAdvisor:
    """Works offline and costs nothing."""

    def on_panel(self, panel, station, findings):
        parts = [
            f"{f['defect']}: {f['value']:g} {f['unit']} (fails at {f['fail_limit']:g})"
            for f in findings
        ]
        return "Borderline. " + "; ".join(parts)

    def on_machine(self, station, findings):
        defects = sorted({f["defect"] for f in findings})
        return f"Check {station}. Recent defects traced to it: {', '.join(defects)}."


class ClaudeAdvisor:
    SYSTEM = (
        "You advise operators on a crystalline silicon solar module line. Use only the findings "
        "given. In at most three sentences, say what the pattern most likely means and what to "
        "check first. Say so if the evidence is thin. The operator makes the decision."
    )

    def __init__(self, client, model: str = "claude-sonnet-5-6"):
        self._client, self._model = client, model

    def _ask(self, prompt: str) -> str:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=1000,
            system=self.SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(b.text for b in response.content if b.type == "text").strip()

    def on_panel(self, panel, station, findings):
        return self._ask(
            f"Panel {panel} is borderline at {station}. Should it pass, be reworked or be "
            f"scrapped?\n{json.dumps(findings)}"
        )

    def on_machine(self, station, findings):
        return self._ask(
            f"The line stopped because recent defects trace to {station}.\n{json.dumps(findings)}"
        )
