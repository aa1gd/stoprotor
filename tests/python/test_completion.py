"""Opt-in completion termination: real packet delivery, future arrivals, and capped runs."""

import importlib.util
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from rotortools import opera as op
from rotortools.packet import run_packet

needs_sst = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")


@pytest.fixture(scope="module")
def net(tmp_path_factory):
    lay = op.opera_layout(8, 4, seed=2, n_runs=1)
    return lay, op.to_schedule(lay, 100_000, 10_000), op.write_routes(lay, tmp_path_factory.mktemp("completion_routes"))


def run(net, flows, **kwargs):
    lay, sch, routes = net
    return run_packet(sch, routes, flows, 100_000, lay.n_slices, stop="10ms", **kwargs)


@needs_sst
@pytest.mark.parametrize("threads", [1, 2])
def test_waits_for_future_flows_and_all_destination_racks(net, threads):
    # Different destinations, plus a long idle gap before a future source starts.
    flows = pd.DataFrame({"src": [0, 6, 12], "dst": [7, 13, 19], "size_bytes": [1500, 3000, 1500],
                          "start_ns": [10_000, 20_000, 3_000_000]})
    base = run(net, flows)
    early = run(net, flows, threads=threads, stop_on_completion=True, util_period_ns=1_000_000)
    pd.testing.assert_frame_equal(base.fct, early.fct)
    t = early.termination
    assert t["reason"] == "all_flows_completed"
    assert t["flows_completed"] == t["flows_expected"] == len(flows)
    assert t["flows_unfinished"] == 0 and early.switch_drops == 0
    assert 3 <= t["last_completion_ms"] <= t["end_ms"] < 4
    assert base.termination["reason"] == "time_limit" and base.termination["end_ms"] == pytest.approx(10)
    assert json.loads((early.workdir / "out/termination.json").read_text()) == t
    assert (early.util.duration_ms > 0).all() and (early.util.duration_ms <= 1).all()
    last = early.util.iloc[-1]
    assert last.duration_ms == pytest.approx(t["end_ms"] - last.t_ms)


@needs_sst
def test_bulk_and_lowlat_completion_with_holds(net):
    lay, _, _ = net
    peer = lay.per_switch[2][0][0]
    assert peer >= 0
    flows = pd.DataFrame({"src": [0, 6], "dst": [peer * 6 + 1, 19], "size_bytes": [1_000_000, 100_000],
                          "start_ns": [0, 500_000], "bulk": [True, False]})
    cfg = {"policy": "leftover", "log": 1, "hold_aware": 1, "held_boost": 1}
    base = run(net, flows, rlb=True, stoprotor=cfg)
    early = run(net, flows, rlb=True, stoprotor=cfg, stop_on_completion=True)
    pd.testing.assert_frame_equal(base.fct, early.fct)
    assert early.termination["reason"] == "all_flows_completed" and len(early.fct) == len(flows)
    assert early.termination["end_ms"] < 10 and early.controller["holds"] > 0
    assert early.switch_drops == 0
    assert int(early.racks.rlb_rx.astype(int).sum()) == int(early.racks.rlb_in.astype(int).sum())


@needs_sst
def test_maximum_time_retains_unfinished_flows(net):
    # One flow finishes early; the other has not started when the safeguard fires.
    flows = pd.DataFrame({"src": [0, 6], "dst": [7, 13], "size_bytes": [1500, 1500],
                          "start_ns": [10_000, 20_000_000]})
    r = run(net, flows, stop_on_completion=True)
    assert r.termination["reason"] == "time_limit"
    assert r.termination["end_ms"] == pytest.approx(10)
    assert r.termination["flows_expected"] == 2 and r.termination["flows_unfinished"] == 1
    assert len(r.fct) == 1


@needs_sst
def test_maximum_time_stops_an_active_large_flow(net):
    flows = pd.DataFrame({"src": [0], "dst": [7], "size_bytes": [20_000_000], "start_ns": [0], "bulk": [True]})
    r = run(net, flows, rlb=True, stop_on_completion=True)
    assert r.termination["reason"] == "time_limit" and r.termination["end_ms"] == pytest.approx(10)
    assert r.termination["flows_unfinished"] == 1 and r.fct.empty
    assert int(r.racks.rlb_rx.astype(int).sum()) > 0, "data was in flight, not just awaiting a future start"


@needs_sst
def test_empty_and_intra_rack_inputs_end_without_waiting(net):
    for flows in (pd.DataFrame(columns=["src", "dst", "size_bytes", "start_ns"]),
                  pd.DataFrame({"src": [0], "dst": [1], "size_bytes": [1500], "start_ns": [20_000_000]})):
        r = run(net, flows, stop_on_completion=True)
        assert r.termination["reason"] == "all_flows_completed" and r.fct.empty
        assert r.termination["flows_expected"] == 0 and r.termination["end_ms"] < 1


def runner():
    path = Path(__file__).resolve().parents[2] / "experiments/stoprotor/run_all.py"
    spec = importlib.util.spec_from_file_location("stoprotor_runner", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_best_case_rejects_censored_or_invalid_results(tmp_path, monkeypatch):
    mod = runner()
    monkeypatch.setattr(mod, "results_dir", lambda *args: tmp_path)
    good = pd.DataFrame({"config": ["opera", mod.HEADLINE], "load": ["matching-1perrack-100MB"] * 2,
                         "flows": [24, 24], "flows_done": [24, 24], "bulk_mean_ms": [30., 20.],
                         "switch_drops": [0, 0], "no_route": [0, 0]})
    good.to_csv(tmp_path / "runs.csv", index=False)
    assert mod.best_case_ok()
    for col, value in (("flows_done", 12), ("bulk_mean_ms", float("nan")), ("switch_drops", 1), ("no_route", 1)):
        bad = good.copy()
        bad.loc[1, col] = value
        bad.to_csv(tmp_path / "runs.csv", index=False)
        assert not mod.best_case_ok()


def test_completion_outputs_do_not_reuse_fixed_or_quick_results(tmp_path, monkeypatch):
    from rotortools import stopexp
    import sys

    p = {"workload": "shuffle", "loads": {"100KB": {}}, "configs": {"tier1": []},
         "quick": {"small": {"racks": 24}}}
    fixed = tmp_path / "runs.csv"
    fixed.write_text("config,load,flows_done\nopera,100KB,999\n")
    original = fixed.read_bytes()
    monkeypatch.setattr(stopexp.ex, "load_params", lambda _: (dict(p), tmp_path))
    monkeypatch.setattr(stopexp, "network", lambda *args: None)
    monkeypatch.setattr(stopexp, "build_library", lambda: None)
    monkeypatch.setattr(stopexp, "per_size_table", lambda *args: pd.DataFrame())
    monkeypatch.setattr(stopexp, "hop_table", lambda *args: pd.DataFrame())
    monkeypatch.setattr(stopexp, "plot", lambda *args: None)
    calls = []

    def fake_run(p, name, cfg, load, *args):
        calls.append(bool(p.get("small")))
        return {"config": name, "load": load, "flows_done": 1}

    monkeypatch.setattr(stopexp, "run_one", fake_run)
    for flags in (("--quick",), (), ()):
        monkeypatch.setattr(sys, "argv", ["run.py", "--stop-on-completion", *flags])
        stopexp.main_for("unused")
    assert calls == [True, False], "full completion must run once, then resume its own records"
    assert fixed.read_bytes() == original
