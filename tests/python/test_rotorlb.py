"""PLAN step 1.4: SST RotorLB vs. the authors' RotorLB.m, delivery bound, conservation.

The comparison runs identical matchings (crossover16 = the authors' 16-rack layout) and
identical demand matrices through (a) the authors' unmodified RotorLB.m under Octave and
(b) our SST RotorLB, and compares bandwidth served per matching cycle. Units: RotorLB.m
normalizes a rack's capacity per slot to 1 (linkcap = 1/NS per circuit); in SST that unit is
U = NS x C bytes with C = rate x (dwell - reconfig). We compare `throughput_active`
(= BWserved / N in RotorLB.m).
"""

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from rotortools import demand as dm
from rotortools import topology as tp
from rotortools.fluid import run_fluid

REPO = Path(__file__).resolve().parents[2]
needs_sst = pytest.mark.skipif(shutil.which("sst") is None, reason="needs SST (container)")
needs_octave = pytest.mark.skipif(shutil.which("octave-cli") is None, reason="needs Octave (container)")

SLOT, RECONF, NS, N = 100_000, 10_000, 4, 16
C = 10e9 / 8 * (SLOT - RECONF) * 1e-9          # bytes per circuit per slot
U = NS * C                                       # RotorLB.m's unit (one rack, one slot)
CYCLES = 6


def binary(n_flows, seed, value):
    return dm.random_binary(N, n_flows, seed, bytes_per_pair=value)


def reference_cases():
    """Demand matrices in RotorLB.m units. Saturated (1e3, as the authors use) and finite
    demands that drain, which exercise the allocation loop's edge cases."""
    rng = np.random.default_rng(2024)
    real = rng.uniform(0, 0.8, (N, N)) * (rng.random((N, N)) < 0.5)
    np.fill_diagonal(real, 0)
    cases = {
        "uniform_sat": dm.uniform(N, 1e3),
        "perm1_sat": dm.permutation(N, 1, 1e3),
        "perm3_sat": dm.permutation(N, 3, 1e3),
        "perm7_sat": dm.permutation(N, 7, 1e3),
        "uniform_finite_0.2": dm.uniform(N, 0.2),
        "binary61_finite_0.3": binary(61, 5, 0.3),
        "binary121_finite_0.05": binary(121, 6, 0.05),
        "real_valued_density0.5": real,
    }
    # The authors' Fig 8a sweep: number of heavy flows 1:10:240 (density = n / 240).
    for k, n_flows in enumerate([1, 11, 31, 61, 101, 151, 201, 231]):
        cases[f"binary{n_flows}_sat"] = binary(n_flows, 100 + k, 1e3)
    return cases


# Cases on which the *unmodified* RotorLB.m never terminates (floating-point infinite loop in
# the allocation step; docs/deviations.md #5). Compared against the patched reference only.
REFERENCE_HANGS = {"real_valued_density0.5"}

# The one-line fix we apply in rotorlbCore.cc, applied to a copy of the authors' RotorLB.m.
PATCH_FROM = "offerscl(d,:)=fairshare1(offerscl(d,:),R(con(d),indtemp==c)-sum(alloc(d,:)));"
PATCH_TO = ("resid=R(con(d),indtemp==c)-sum(alloc(d,:)); if resid<tol, resid=0; end; "
            "offerscl(d,:)=fairshare1(offerscl(d,:),resid);")


def patched_reference_tree(dest: Path) -> Path:
    src = Path("/opt/rotornet/Figure8a_throughput16racks/RotorNet_model")
    model = dest / "Figure8a_throughput16racks" / "RotorNet_model"
    shutil.copytree(src, model)
    text = (model / "RotorLB.m").read_text()
    assert text.count(PATCH_FROM) == 1, "reference line to patch not found"
    (model / "RotorLB.m").write_text(text.replace(PATCH_FROM, PATCH_TO))
    return dest


def run_reference(d: Path, cases: dict, ref_root: str, timeout: float) -> dict:
    for f in d.glob("*.csv"):
        f.unlink()
    for name, m in cases.items():
        dm.write_csv(m, d / f"demand_{name}.csv")
    subprocess.run(["octave-cli", "--norc", "--quiet", "--eval",
                    f"setenv('ROTORNET_REF', '{ref_root}'); "
                    f"addpath('{REPO / 'tools' / 'rotornet_ref'}'); run_rotorlb16_batch('{d}', {CYCLES});"],
                   check=True, capture_output=True, timeout=timeout,
                   cwd=d)  # Octave dumps `octave-workspace` into cwd when killed (hang test)
    return {name: np.loadtxt(d / f"ref_{name}.csv", delimiter=",")[:, 2] for name in cases}


@pytest.fixture(scope="module")
def reference_results(tmp_path_factory):
    """The authors' unmodified RotorLB.m, on every case where it terminates."""
    if shutil.which("octave-cli") is None:
        pytest.skip("needs Octave")
    cases = {k: v for k, v in reference_cases().items() if k not in REFERENCE_HANGS}
    return run_reference(tmp_path_factory.mktemp("rlbref"), cases, "/opt/rotornet", 300)


@pytest.fixture(scope="module")
def patched_reference_results(tmp_path_factory):
    """RotorLB.m with the same residual-capacity fix as ours, on every case."""
    if shutil.which("octave-cli") is None:
        pytest.skip("needs Octave")
    root = patched_reference_tree(tmp_path_factory.mktemp("rlbpatched"))
    return run_reference(tmp_path_factory.mktemp("rlbref_p"), reference_cases(), str(root), 300)


def sst_rotorlb(case):
    sched = tp.to_schedule(tp.crossover16_layout(), SLOT, RECONF)
    return run_fluid(sched, reference_cases()[case] * U, cycles=CYCLES, bulk="rotorlb")


def assert_matches(r, ref, label):
    assert np.max(np.abs(r.throughput_active - ref)) < 1e-6, (
        f"\nSST       {np.round(r.throughput_active, 6)}\n{label} {np.round(ref, 6)}")
    assert r.conservation_error() < 1e-12


@needs_sst
@needs_octave
@pytest.mark.parametrize("case", [c for c in reference_cases() if c not in REFERENCE_HANGS])
def test_matches_unmodified_authors_rotorlb_per_cycle(case, reference_results):
    """PLAN 1.4 acceptance: within 1% per cycle of the authors' code (observed ~1e-12)."""
    assert_matches(sst_rotorlb(case), reference_results[case], "RotorLB.m")


@needs_sst
@needs_octave
@pytest.mark.parametrize("case", list(reference_cases()))
def test_matches_patched_authors_rotorlb_per_cycle(case, patched_reference_results):
    assert_matches(sst_rotorlb(case), patched_reference_results[case], "RotorLB.m+fix")


@needs_octave
def test_unmodified_reference_hangs_on_real_valued_case(tmp_path):
    """Evidence for deviation #5: the authors' RotorLB.m never finishes this case."""
    case = next(iter(REFERENCE_HANGS))
    with pytest.raises(subprocess.TimeoutExpired):
        run_reference(tmp_path, {case: reference_cases()[case]}, "/opt/rotornet", timeout=15)


@needs_sst
@pytest.mark.parametrize("n_flows,seed", [(40, 1), (400, 2), (2000, 3)])
def test_two_hop_delivery_within_nm_plus_1_slots(n_flows, seed):
    """RotorNet Sec 7.3 / Fig 9: two-hop data is delivered within N_m + 1 slots (counting the
    first-hop slot), i.e. delivery slot - first-hop slot <= N_m. 64 racks / 8 switches gives
    N_m = 8 like the paper's 256-rack network. Amounts beyond the bound are only the
    reference's 1e-8 rounding quantum."""
    lay = tp.rotornet_layout(64, 8)
    assert lay.n_m == 8
    r = run_fluid(tp.to_schedule(lay, SLOT, RECONF), dm.random_binary(64, n_flows, seed),
                  cycles=4, bulk="rotorlb")
    h = r.delay
    assert h is not None and h.sum() > 0, "expected two-hop traffic"
    assert h.index.min() >= 1, "two-hop data must never be forwarded in the slot it arrived"
    beyond = h[h.index > lay.n_m].sum() / h.sum()
    assert beyond < 1e-6, f"fraction beyond N_m+1 slots: {beyond:.3g}\n{h}"


@needs_sst
def test_rotorlb_beats_one_hop_on_skewed_traffic():
    """RotorLB recovers bandwidth one-hop wastes under skew (RotorNet Fig 8a)."""
    sched = tp.to_schedule(tp.crossover16_layout(), SLOT, RECONF)
    d = dm.permutation(N, 5)
    direct = run_fluid(sched, d, cycles=4, bulk="direct").throughput_active[1:].mean()
    rlb = run_fluid(sched, d, cycles=4, bulk="rotorlb").throughput_active[1:].mean()
    assert direct == pytest.approx(1 / 16)  # one circuit of 4, one slot of 4, per cycle
    assert rlb > 6 * direct


@needs_sst
def test_rotorlb_uniform_is_one_hop_optimal():
    sched = tp.to_schedule(tp.rotornet_layout(8, 4), SLOT, RECONF)
    r = run_fluid(sched, dm.uniform(8), cycles=3, bulk="rotorlb")
    np.testing.assert_allclose(r.throughput_active, 7 / 8, rtol=1e-12)
    assert r.delay is None or r.delay.sum() == 0, "uniform traffic needs no indirection"
