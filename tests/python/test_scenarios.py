"""PLAN 2.2: teaching scenarios are valid, their tours point at real slots/racks, and the
committed files are exactly what the current code generates (so guide text never goes stale)."""

import json
import shutil
from pathlib import Path

import pytest

from rotortools.trace import validate

REPO = Path(__file__).resolve().parents[2]
SCEN = REPO / "viz" / "scenarios"
INDEX = json.loads((SCEN / "index.json").read_text())


@pytest.mark.parametrize("entry", INDEX, ids=[e["file"] for e in INDEX])
def test_scenario_trace_valid_and_tour_in_range(entry):
    t = json.loads((SCEN / entry["file"]).read_text())
    validate(t)
    assert entry["title"] and entry["summary"] and entry["watch"]
    n_steps, n_racks = len(t["steps"]), t["meta"]["n_racks"]
    for stop in entry["tour"]:
        assert 0 <= stop["step"] < n_steps, stop
        assert 0 <= stop.get("rack", 0) < n_racks, stop
        assert set(stop.get("kinds", [])) <= {"direct", "second_hop", "indirect"}
        assert stop.get("which", "start") in ("start", "end")


@pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")
def test_committed_scenarios_match_current_code(tmp_path):
    """Regenerate (also re-checks every asserted claim in the guide text) and compare."""
    from rotortools.scenarios import build
    build(tmp_path)
    assert json.loads((tmp_path / "index.json").read_text()) == INDEX, \
        "viz/scenarios/index.json is stale: run `python3 -m rotortools.scenarios`"
    for e in INDEX:
        assert json.loads((tmp_path / e["file"]).read_text()) == json.loads((SCEN / e["file"]).read_text()), \
            f"{e['file']} is stale: run `python3 -m rotortools.scenarios`"
