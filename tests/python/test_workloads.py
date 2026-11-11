"""Tests for rotortools.workloads (PLAN step 0.4). Run in the container: scripts/dev.sh test."""

import numpy as np
import pytest

from rotortools import workloads as wl

ALL = sorted(wl.WORKLOAD_FILES)


@pytest.fixture(scope="module", params=ALL)
def cdf(request):
    return wl.load_workload(request.param)


def test_cdf_tables_are_valid(cdf):
    assert np.all(np.diff(cdf.sizes) > 0)
    assert np.all(np.diff(cdf.cdf) >= 0)
    assert cdf.cdf[-1] == pytest.approx(1.0)
    assert cdf.pmf.sum() == pytest.approx(1.0)


def test_mean_flow_size_matches_authors_formula(cdf):
    # generate_traffic.m: avg_flowsize = sum(flowsize(2:end).*diff(flowcdf))
    expected = np.sum(cdf.sizes[1:] * np.diff(cdf.cdf)) + cdf.sizes[0] * cdf.cdf[0]
    assert cdf.mean_bytes() == pytest.approx(expected)


def test_sampled_sizes_match_source_cdf_ks_below_0p01(cdf):
    """PLAN 0.4 acceptance: KS distance between sampled and source CDF < 0.01."""
    rng = np.random.default_rng(12345)
    x = cdf.sample(rng, 200_000)
    assert set(np.unique(x)) <= set(cdf.sizes)  # discrete: only table values
    empirical = np.searchsorted(np.sort(x), cdf.sizes, side="right") / x.size
    ks = np.max(np.abs(empirical - cdf.cdf))
    assert ks < 0.01, f"{cdf.name}: KS distance {ks:.4f}"


def test_arrival_rate_reproduces_authors_published_flow_count():
    """The authors' Fig 7 Datamining 1%-load file for 648 hosts over 10.001 s
    (opera-sim Figure7_datamining/opera/traffic_gen/flows_1percLoad_10sec_648hosts.htsim)
    contains 10383 flows. Our rate formula must predict that within Poisson noise."""
    dm = wl.load_workload("datamining")
    expected = wl.arrival_rate(dm, n_hosts=648, load=0.01) * 10.001
    assert abs(10383 - expected) < 4 * np.sqrt(expected), expected


def test_generated_flows_shape_and_constraints():
    dm = wl.load_workload("datamining")
    racks, hpr = 8, 6
    f = wl.generate_flows(dm, racks, hpr, load=0.2, duration_s=0.5, seed=7)
    n_hosts = racks * hpr
    assert list(f.columns) == ["src", "dst", "size_bytes", "start_ns"]
    assert f["src"].between(0, n_hosts - 1).all() and f["dst"].between(0, n_hosts - 1).all()
    assert (f["src"] // hpr != f["dst"] // hpr).all(), "all flows must be inter-rack"
    assert (np.diff(f["start_ns"]) >= 0).all() and f["start_ns"].max() < 0.5e9
    lam_t = wl.arrival_rate(dm, n_hosts, 0.2) * 0.5
    assert abs(len(f) - lam_t) < 4 * np.sqrt(lam_t)
    # every inter-rack destination rack is reachable from rack 0 (pairs uniform)
    dst_racks = set((f.loc[f["src"] // hpr == 0, "dst"] // hpr).tolist())
    assert dst_racks == set(range(1, racks))


def test_same_seed_same_flows_different_seed_different_flows():
    ws = wl.load_workload("websearch")
    a = wl.generate_flows(ws, 4, 6, 0.1, 0.05, seed=1)
    b = wl.generate_flows(ws, 4, 6, 0.1, 0.05, seed=1)
    c = wl.generate_flows(ws, 4, 6, 0.1, 0.05, seed=2)
    assert a.equals(b)
    assert not a.equals(c)


def test_htsim_roundtrip_no_trailing_newline(tmp_path):
    hd = wl.load_workload("hadoop")
    f = wl.generate_flows(hd, 4, 6, 0.05, 0.02, seed=3)
    p = tmp_path / "flows.htsim"
    wl.write_htsim(f, p)
    raw = p.read_bytes()
    assert not raw.endswith(b"\n"), "authors' format has no trailing newline"
    back = wl.read_htsim(p)
    assert back.reset_index(drop=True).equals(
        f.sort_values("start_ns", kind="stable").reset_index(drop=True))


def test_cli_writes_file(tmp_path, capsys):
    out = tmp_path / "x.htsim"
    wl.main(["--workload", "datamining", "--racks", "4", "--load", "0.1",
             "--duration", "0.01", "--seed", "1", "-o", str(out)])
    assert out.exists() and "flows" in capsys.readouterr().out
