"""Tests for rotortools.schedule (rotorsim-schedule 1 format, docs/design/rotorsim.md §3)."""

from pathlib import Path

import pytest

from rotortools.schedule import Schedule, SwitchSchedule, read_schedule, write_schedule

CONFIGS = Path(__file__).resolve().parents[2] / "configs" / "test"


@pytest.mark.parametrize("name", ["two_rack", "four_rack", "four_rack_offset"])
def test_checked_in_schedules_parse(name):
    sch = read_schedule(CONFIGS / f"{name}.sched")
    assert sch.n_racks >= 2 and sch.switches


def test_roundtrip(tmp_path):
    sch = Schedule(4, [SwitchSchedule(100_000, 10_000, 0, [[1, 0, 3, 2], [2, 3, 0, 1]]),
                       SwitchSchedule(100_000, 10_000, 50_000, [[3, 2, 1, 0]])])
    p = tmp_path / "x.sched"
    write_schedule(sch, p, comment="test")
    assert read_schedule(p) == sch


def test_idle_ports_allowed():
    Schedule(3, [SwitchSchedule(10, 1, 0, [[1, 0, -1]])]).validate()


@pytest.mark.parametrize("matching,msg", [
    ([1, 2, 1, -1], "not symmetric"),
    ([0, 1, 2, 3], "bad peer"),            # self-loops
    ([1, 0, 3], "expected 4 entries"),
])
def test_invalid_matchings_rejected(matching, msg):
    with pytest.raises(ValueError, match=msg):
        Schedule(4, [SwitchSchedule(100, 10, 0, [matching])]).validate()


def test_reconfig_must_be_shorter_than_dwell():
    with pytest.raises(ValueError, match="dwell_ns > reconfig_ns"):
        Schedule(2, [SwitchSchedule(100, 100, 0, [[1, 0]])]).validate()
