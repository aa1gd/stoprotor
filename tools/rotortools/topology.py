"""Rotor matchings and schedules (PLAN step 1.2; Opera generators added in 3.1).

RotorNet (SIGCOMM '17 Sec 3.1, 4.1.2, Fig 4):
* Full connectivity among N_R racks needs N_R - 1 matchings: a 1-factorization of K_{N_R}.
* The matchings are spread over N_sw rotor switches, N_m = ceil((N_R - 1) / N_sw) each, and
  all switches step through their lists in lockstep (offset 0). If N_m * N_sw > N_R - 1, the
  leftover (switch, slot) positions are *idle* matchings (every port -1).
* Matching fill factor = (N_R - 1) / (N_m * N_sw) upper-bounds throughput (Sec 7.2).

Matchings are lists `peer` with peer[r] = rack connected to r, or -1 for an idle port.
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass

import numpy as np

from rotortools.schedule import Schedule, SwitchSchedule, write_schedule

Matching = list[int]


# --------------------------------------------------------------------------------------------
# Matching constructions
# --------------------------------------------------------------------------------------------

def circle_factorization(n: int) -> list[Matching]:
    """1-factorization of K_n by the circle (round-robin tournament) method.

    Even n: n - 1 perfect matchings. Odd n: n matchings, each leaving one rack idle (-1).
    Every unordered pair {i, j} appears in exactly one matching.
    """
    if n < 2:
        raise ValueError("need at least 2 racks")
    m = n if n % 2 == 0 else n + 1  # odd n: add a dummy rack m-1 whose partner sits idle
    fixed, ring = m - 1, m - 1
    out: list[Matching] = []
    for r in range(m - 1):
        peer = [-1] * m
        peer[r], peer[fixed] = fixed, r
        for i in range(1, m // 2):
            a, b = (r + i) % ring, (r - i) % ring
            peer[a], peer[b] = b, a
        if m != n:  # drop the dummy: its partner becomes idle
            partner = peer[fixed]
            peer[partner] = -1
            peer = peer[:n]
        out.append(peer)
    return out


# The authors' "crossover" combination lists (C{1..} in their Main_RotorLB_*.m drivers).
# Each slot a's adjacency is mc{a} + sum_b (prod_{c in C{b}} mc{c}) * mc{a}; every term is a
# symmetric perfect matching, assigned here to one switch.
_CROSSOVER = {
    # Figure8a_throughput16racks/RotorNet_model/Main_RotorLB_16.m: N=16, Nmatch=4, NS=4
    16: (4, [[1, 2, 3], [1, 2, 3, 4], [4]]),
    # Figure9/11/12/8bc Main_RotorLB_256*.m: N=256, Nmatch=8, NS=32 (identical lists)
    256: (8, [[1, 2, 3], [1, 4, 5], [1, 6, 7], [2, 4, 6], [2, 5, 7], [3, 4, 7], [3, 5, 6],
              [1, 2, 3, 4], [1, 2, 5, 6], [1, 2, 7, 8], [1, 3, 5, 7], [1, 3, 6, 8], [1, 4, 5, 8],
              [1, 4, 6, 7], [2, 3, 5, 8], [2, 3, 6, 7], [2, 4, 5, 7], [2, 4, 6, 8], [3, 4, 5, 6],
              [3, 4, 7, 8], [5, 6, 7, 8], [1, 2, 4, 7, 8], [1, 2, 5, 6, 8], [1, 3, 4, 6, 8],
              [1, 3, 5, 7, 8], [2, 3, 4, 5, 8], [2, 3, 6, 7, 8], [4, 5, 6, 7, 8],
              [1, 2, 3, 4, 5, 6, 7], [1, 2, 3, 4, 5, 6, 7, 8], [8]]),
}


def rotornet_crossover(n: int) -> list[list[Matching]]:
    """The authors' exact RotorNet matchings for n = 16 (Fig 8a) or n = 256 (Figs 8b/c, 9, 11, 12).

    Mirrors TritonNetworking/rotornet Main_RotorLB_16.m / Main_RotorLB_256*.m (commit 1ac89e5;
    BSD-3, Copyright 2017 Regents of the University of California). Term 0 (mc{a}) goes to
    switch 0 and term b (combination C{b}) to switch b. Terms equal to the identity are
    removed by the authors ("ensure main diagonal is zero"), so that switch is idle in that slot.

    Returns per_switch[s][slot] = matching.
    """
    if n not in _CROSSOVER:
        raise ValueError(f"the authors' crossover layout exists for n in {sorted(_CROSSOVER)}")
    nmatch, combos = _CROSSOVER[n]
    k = int(math.log2(n))

    def mc(a: int) -> np.ndarray:  # "construct bidirectional matchings"
        mat = np.zeros((n, n), dtype=int)
        for b in range(1, n // 2**a + 1):
            for c in range(2**a):
                mat[(2**a) * b - c - 1, (2**a) * b - ((2**a - 1) - c) - 1] = 1
        return mat

    # mc{a} as permutations (index arrays) so products stay cheap at n = 256
    perm = {a: mc(a).argmax(axis=1) for a in range(1, k + 1)}
    per_switch: list[list[Matching]] = [[] for _ in range(len(combos) + 1)]
    ident = np.arange(n)
    for a in range(1, nmatch + 1):
        terms = [perm[a]]
        for cb in combos:
            p = ident.copy()
            for c in cb:          # temp = temp * mc{c}  (row i of A*B is row A[i] of B)
                p = perm[c][p]
            terms.append(perm[a][p])  # temp * mc{a}
        for s, t in enumerate(terms):
            per_switch[s].append([-1 if t[r] == r else int(t[r]) for r in range(n)])
    return per_switch


def rotornet_crossover16() -> list[list[Matching]]:
    """The authors' exact 16-rack, 4-switch, 4-slot matchings (RotorNet Fig 8a)."""
    return rotornet_crossover(16)


# --------------------------------------------------------------------------------------------
# RotorNet schedules
# --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RotorNetLayout:
    n_racks: int
    n_switches: int
    per_switch: list[list[Matching]]  # per_switch[s][slot]

    @property
    def n_m(self) -> int:  # matchings (slots) per switch, including idle padding
        return len(self.per_switch[0])

    @property
    def fill_factor(self) -> float:
        real = sum(1 for sw in self.per_switch for m in sw if any(p >= 0 for p in m))
        return real / (self.n_m * self.n_switches)


def idle_matching(n: int) -> Matching:
    return [-1] * n


def rotornet_layout(n_racks: int, n_switches: int, seed: int | None = None) -> RotorNetLayout:
    """Distribute a 1-factorization of K_{n_racks} over n_switches (RotorNet Fig 4b).

    Switch s gets consecutive matchings [s*N_m, (s+1)*N_m); the last switches are padded
    with idle matchings. With `seed`, the factorization's matching order and the rack
    labels are shuffled (deterministically), giving a different but equally valid layout.
    """
    if n_switches < 1:
        raise ValueError("need at least 1 switch")
    ms = circle_factorization(n_racks)
    if seed is not None:
        rng = np.random.default_rng(seed)
        label = rng.permutation(n_racks)  # relabel racks
        relabeled = []
        for peer in ms:
            new = [-1] * n_racks
            for r, p in enumerate(peer):
                if p >= 0:
                    new[label[r]] = int(label[p])
            relabeled.append(new)
        ms = [relabeled[i] for i in rng.permutation(len(relabeled))]
    n_m = math.ceil(len(ms) / n_switches)
    ms = ms + [idle_matching(n_racks)] * (n_m * n_switches - len(ms))
    per_switch = [ms[s * n_m:(s + 1) * n_m] for s in range(n_switches)]
    return RotorNetLayout(n_racks, n_switches, per_switch)


def crossover_layout(n: int) -> RotorNetLayout:
    per_switch = rotornet_crossover(n)
    return RotorNetLayout(n, len(per_switch), per_switch)


def crossover16_layout() -> RotorNetLayout:
    return crossover_layout(16)


def fill_factor(n_racks: int, n_switches: int) -> float:
    """(N_R - 1) / (N_m * N_sw) for even N_R (RotorNet Sec 7.2)."""
    n_matchings = n_racks - 1 if n_racks % 2 == 0 else n_racks
    return n_matchings / (math.ceil(n_matchings / n_switches) * n_switches)


def to_schedule(layout: RotorNetLayout, slot_ns: int, reconfig_ns: int) -> Schedule:
    """RotorNet timing: every switch dwells `slot_ns` per matching (including `reconfig_ns`)
    and all switches reconfigure together (offset 0; RotorNet Fig 3)."""
    return Schedule(layout.n_racks, [
        SwitchSchedule(dwell_ns=slot_ns, reconfig_ns=reconfig_ns, offset_ns=0,
                       matchings=[list(m) for m in sw])
        for sw in layout.per_switch])


# --------------------------------------------------------------------------------------------
# Checks used by tests (and handy interactively)
# --------------------------------------------------------------------------------------------

def slot_adjacency(layout: RotorNetLayout, slot: int) -> np.ndarray:
    """0/1 matrix of all circuits up in `slot` (union over switches), as in RotorLB.m's m{a}."""
    a = np.zeros((layout.n_racks, layout.n_racks), dtype=int)
    for sw in layout.per_switch:
        for r, p in enumerate(sw[slot]):
            if p >= 0:
                a[r, p] += 1
    return a


def pair_coverage(layout: RotorNetLayout) -> np.ndarray:
    """count[i, j] = number of (switch, slot) positions connecting i and j in one cycle."""
    return sum(slot_adjacency(layout, k) for k in range(layout.n_m))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Write a RotorNet rotorsim schedule.")
    p.add_argument("--racks", type=int, help="N_R (ignored with --crossover16)")
    p.add_argument("--switches", type=int, help="N_sw (ignored with --crossover16)")
    p.add_argument("--crossover16", action="store_true",
                   help="the authors' exact 16-rack/4-switch matchings (RotorNet Fig 8a)")
    p.add_argument("--seed", type=int, default=None, help="shuffle matchings and rack labels")
    p.add_argument("--slot-ns", type=int, required=True, help="dwell per matching, incl. reconfig")
    p.add_argument("--reconfig-ns", type=int, required=True)
    p.add_argument("-o", "--output", required=True)
    a = p.parse_args(argv)
    if a.crossover16:
        layout = crossover16_layout()
        desc = "RotorNet crossover16 (authors' Fig 8a matchings)"
    else:
        if not (a.racks and a.switches):
            p.error("--racks and --switches are required unless --crossover16")
        layout = rotornet_layout(a.racks, a.switches, a.seed)
        desc = f"RotorNet circle factorization, seed={a.seed}"
    sch = to_schedule(layout, a.slot_ns, a.reconfig_ns)
    write_schedule(sch, a.output, comment=(
        f"{desc}\nN_R={layout.n_racks} N_sw={layout.n_switches} N_m={layout.n_m} "
        f"fill_factor={layout.fill_factor:.6f} slot_ns={a.slot_ns} reconfig_ns={a.reconfig_ns}"))
    print(f"{desc}: N_R={layout.n_racks} N_sw={layout.n_switches} N_m={layout.n_m} "
          f"fill={layout.fill_factor:.4f} -> {a.output}")


if __name__ == "__main__":
    main()
