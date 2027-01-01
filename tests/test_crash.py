"""Kill the program at every save, start it again, and expect the same result as with no crash."""

from argparse import Namespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from test_line import LINE, Scripted

from solar_line import cli
from solar_line.advisor import RuleAdvisor
from solar_line.line_graph import panel_config
from solar_line.machines import SimulatedMachines
from solar_line.panel_graph import build_panel_graph


class Killed(BaseException):
    """Not an Exception, so nothing in the app can catch it and carry on."""


class DyingSaver(InMemorySaver):
    """Saves normally until save number `dies_at`, then saves nothing more until revived."""

    saves = 0
    dies_at = None

    def _save(self):
        self.saves += 1
        if self.dies_at and self.saves >= self.dies_at:
            raise Killed

    def put(self, *args, **kwargs):
        self._save()
        return super().put(*args, **kwargs)

    def put_writes(self, *args, **kwargs):
        self._save()
        return super().put_writes(*args, **kwargs)


def call(command, saver, machines, **args):
    """Run a command the way a new process would: only the saver remembers anything."""
    advisor = RuleAdvisor()
    panels = build_panel_graph(LINE, machines, advisor, saver)
    command(Namespace(run="t", **args), panels, advisor, saver)


def kill_at(save, command, saver, machines, **args):
    saver.dies_at = saver.saves + save
    with pytest.raises(Killed):
        call(command, saver, machines, **args)
    saver.dies_at = None


def test_shift_killed_at_any_save_resumes_to_the_same_result(capsys):
    options = {"panels": 2, "auto_repair": True}
    saver = DyingSaver()
    call(cli.run, saver, SimulatedMachines(seed=4), **options)
    expected, saves = capsys.readouterr().out, saver.saves

    wrong = []
    for save in range(1, saves + 1):
        saver = DyingSaver()
        kill_at(save, cli.run, saver, SimulatedMachines(seed=4), **options)
        try:
            call(cli.run, saver, SimulatedMachines(seed=4), **options)
        except SystemExit:
            pass  # wrongly told the shift had finished: no report, so it counts as wrong
        if capsys.readouterr().out != expected:
            wrong.append(save)
    assert not wrong, f"{len(wrong)} of {saves} crash points resumed wrongly"


@pytest.mark.parametrize("decision", ["accept", "rework", "scrap"])
def test_review_killed_at_any_save_can_be_finished(decision, capsys):
    machines = Scripted({("pre_lam_el", "cracked_cells"): [2]})
    options = {"panel": 1, "decision": decision}

    def held():
        saver = DyingSaver()
        call(cli.run, saver, machines, panels=1, auto_repair=True)
        return saver

    def result(saver):
        graph = build_panel_graph(LINE, machines, RuleAdvisor(), saver)
        return graph.get_state(panel_config("t", 1)).values

    saver = held()
    before = saver.saves
    call(cli.review, saver, machines, **options)
    expected, saves = result(saver), saver.saves - before

    wrong = []
    for save in range(1, saves + 1):
        saver = held()
        kill_at(save, cli.review, saver, machines, **options)
        call(cli.review, saver, machines, **options)
        if result(saver) != expected:
            wrong.append(save)
    assert not wrong, f"{len(wrong)} of {saves} crash points could not be finished"
