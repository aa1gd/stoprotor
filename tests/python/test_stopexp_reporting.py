"""Tier 2 reporting/preparation must include every rule and preserve reused baselines."""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import pytest
import yaml
from rotortools import experiment as ex, stopexp, tier2prep


def params(wl):
    return yaml.safe_load((ex.REPO / f"experiments/stoprotor/{wl}/params.yaml").read_text())


@pytest.mark.parametrize("with_opera", [True, False])
def test_tier2_plot_includes_every_series_and_fits_legend(tmp_path, monkeypatch, with_opera):
    p = params("datamining")
    configs = [name for name, _, _ in stopexp.run_matrix(p, {2}) if with_opera or name != "opera"]
    runs = pd.DataFrame({"config": configs, "load": "25", "bulk_mean_ms": 1.0})
    ps = pd.DataFrame([dict(config=c, load="25", size=size, n=3, p_ms=value)
                       for c in configs for size, value in [(1000, .01), (1000000, 1.)]])
    saved = []
    close = plt.close
    monkeypatch.setattr(plt, "close", lambda fig: saved.append(fig))
    stopexp.plot(p, ps, runs, tmp_path)
    fig = saved[-1]
    try:
        labels = [text.get_text() for text in fig.legends[0].get_texts()]
        assert labels == configs
        lines = [line for line in fig.axes[0].lines if line.get_label() in configs]
        assert len(lines) == len(configs)
        assert len({(line.get_color(), line.get_marker(), line.get_linestyle()) for line in lines}) == len(configs)
        fig.canvas.draw()
        bounds = fig.legends[0].get_window_extent(fig.canvas.get_renderer())
        assert bounds.x0 >= 0 and bounds.x1 <= fig.bbox.width
        assert bounds.y0 >= 0 and bounds.y1 <= fig.bbox.height
        assert (tmp_path / "datamining.png").stat().st_size > 0
    finally:
        close(fig)


def test_full_tier2_matrix_has_four_baselines_and_24_new_cases():
    matrix = [(wl, name, load) for wl in tier2prep.WORKLOADS
              for name, _, load in stopexp.run_matrix(params(wl), {2})]
    assert len(matrix) == 28
    assert len([x for x in matrix if x[1] != "opera"]) == 24
    assert {(wl, load) for wl, name, load in matrix if name == "opera"} == {
        ("elephant", "matching-1perrack-100MB"), ("shuffle", "100KB"),
        ("datamining", "25"), ("websearch", "5")}


def test_incomplete_case_is_marked_on_plot(tmp_path, monkeypatch):
    p = params("shuffle")
    runs = pd.DataFrame([dict(config="opera", load="100KB", bulk_mean_ms=1., flows_unfinished=0),
                         dict(config="sum-n3-nobump+ha+hb", load="100KB", bulk_mean_ms=2., flows_unfinished=1)])
    saved = []
    close = plt.close
    monkeypatch.setattr(plt, "close", lambda fig: saved.append(fig))
    stopexp.plot(p, pd.DataFrame({"n": [1]}), runs, tmp_path)
    fig = saved[-1]
    try:
        assert any("sum-n3-nobump+ha+hb" in t.get_text() and "*" in t.get_text()
                   for t in fig.axes[0].get_yticklabels())
        assert "Incomplete run" in fig._suptitle.get_text()
        fig.canvas.draw()
        for artist in [*fig.axes[0].get_yticklabels(), fig.axes[0].title, fig._suptitle]:
            bounds = artist.get_window_extent(fig.canvas.get_renderer())
            assert bounds.x0 >= 0 and bounds.x1 <= fig.bbox.width
    finally:
        close(fig)


@pytest.fixture
def baseline(tmp_path, monkeypatch):
    root = tmp_path / "original"
    root.mkdir()
    manifest = dict(state="completed", stop_on_completion=True, source_commit="original-commit",
                    parameter_sha256={})
    for wl in tier2prep.WORKLOADS:
        manifest["parameter_sha256"][wl] = tier2prep.sha(ex.REPO / f"experiments/stoprotor/{wl}/params.yaml")
        load = next(load for name, _, load in stopexp.run_matrix(params(wl), {2}) if name == "opera")
        out = root / f"stoprotor/{wl}/completion"
        (out / "raw").mkdir(parents=True)
        pd.DataFrame([dict(config="opera", load=load, flows=1, flows_done=1, flows_unfinished=0,
                          termination_reason="all_flows_completed", stop_on_completion=True,
                          switch_drops=0, no_route=0)]).to_csv(out / "runs.csv", index=False)
        pd.DataFrame([dict(src=0, dst=7, bytes=1000, start_ms=0, fct_ms=.1)]).to_csv(
            out / f"raw/fct_opera@{load}.csv", index=False)
        (out / f"raw/termination_opera@{load}.json").write_text(json.dumps(dict(
            reason="all_flows_completed", stop_on_completion=True,
            flows_expected=1, flows_completed=1, flows_unfinished=0)))
    (root / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(tier2prep.subprocess, "check_output",
                        lambda argv, **_: "" if "--name-only" in argv else "preparation-commit\n")
    return root


def test_preparation_copies_baselines_and_records_provenance_without_simulation(baseline, tmp_path):
    before = {str(p): p.read_bytes() for p in baseline.rglob("*") if p.is_file()}
    output = tmp_path / "prepared"
    m = tier2prep.prepare(baseline, output)
    assert m["new_case_count"] == 24 and m["reused_baseline_count"] == 4
    assert m["full_tier2_started"] is False
    assert all(case["config"] != "opera" for case in m["pending_cases"])
    for ref in m["baselines"]:
        for file in ref["files"]:
            assert tier2prep.sha(output / file["path"]) == file["sha256"]
        row = pd.read_csv(output / f"stoprotor/{ref['workload']}/completion/runs.csv").iloc[0]
        assert row.result_origin == "reused_tier1" and row.baseline_source_commit == "original-commit"
        assert not ref["diagnostics_reused"]
    assert not list(output.rglob("sst_*"))
    assert all(Path(p).read_bytes() == data for p, data in before.items())
    with pytest.raises(ValueError, match="fresh directory"):
        tier2prep.prepare(baseline, output)
    with pytest.raises(ValueError, match="outside the baseline"):
        tier2prep.prepare(baseline, baseline / "child")


def test_preparation_rejects_incomplete_baseline_before_creating_output(baseline, tmp_path):
    csv = baseline / "stoprotor/datamining/completion/runs.csv"
    rows = pd.read_csv(csv)
    rows["flows_done"] = 0
    rows.to_csv(csv, index=False)
    output = tmp_path / "invalid"
    with pytest.raises(ValueError, match="Incomplete or invalid"):
        tier2prep.prepare(baseline, output)
    assert not output.exists()


def test_preparation_rejects_changed_parameters(baseline, tmp_path):
    file = baseline / "manifest.json"
    manifest = json.loads(file.read_text())
    manifest["parameter_sha256"]["elephant"] = "different"
    file.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="parameter mismatch"):
        tier2prep.prepare(baseline, tmp_path / "invalid")


def test_resume_skips_baseline_and_keeps_new_diagnostic_counts_exact(tmp_path, monkeypatch):
    out = tmp_path / "completion"
    out.mkdir()
    pd.DataFrame([dict(config="opera", load="100KB", flows_done=1)]).to_csv(out / "runs.csv", index=False)
    p = dict(workload="shuffle", loads={"100KB": {"tiers": [2]}}, configs={"tier2": ["sum-n1"]})
    monkeypatch.setattr(stopexp.ex, "load_params", lambda _: (p, tmp_path))
    monkeypatch.setattr(stopexp, "network", lambda *_: None)
    monkeypatch.setattr(stopexp, "build_library", lambda: None)
    monkeypatch.setattr(stopexp, "per_size_table", lambda *_: pd.DataFrame())
    monkeypatch.setattr(stopexp, "hop_table", lambda *_: pd.DataFrame())
    monkeypatch.setattr(stopexp, "plot", lambda *_: None)
    calls = []
    def fake_run(p, name, cfg, load, *_):
        calls.append(name)
        return dict(config=name, load=load, flows_done=1, rlb_expired=12345678, rlb_rerelayed=9876543)
    monkeypatch.setattr(stopexp, "run_one", fake_run)
    monkeypatch.setattr(sys, "argv", ["run.py", "--tier", "2", "--stop-on-completion"])
    stopexp.main_for("unused")
    rows = pd.read_csv(out / "runs.csv")
    assert calls == ["sum-n1"]
    assert pd.isna(rows.loc[rows.config == "opera", "rlb_expired"]).all()
    assert rows.loc[rows.config == "sum-n1", "rlb_expired"].iloc[0] == 12345678
    assert rows.loc[rows.config == "sum-n1", "rlb_rerelayed"].iloc[0] == 9876543
