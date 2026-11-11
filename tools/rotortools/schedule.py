"""Read/write `rotorsim-schedule 1` files (format: docs/design/rotorsim.md §3).

A schedule lists, for each rotor switch, its dwell time (per matching, including
reconfiguration), reconfiguration time, offset, and matchings. matchings[m][r] is the rack
connected to rack r in matching m, or -1 if r's port is idle. Generators for RotorNet and
Opera schedules are added in PLAN step 1.2.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SwitchSchedule:
    dwell_ns: int
    reconfig_ns: int
    offset_ns: int
    matchings: list[list[int]] = field(default_factory=list)


@dataclass
class Schedule:
    n_racks: int
    switches: list[SwitchSchedule]

    def validate(self) -> None:
        if self.n_racks < 2:
            raise ValueError("need at least 2 racks")
        for s, sw in enumerate(self.switches):
            if not 0 <= sw.reconfig_ns < sw.dwell_ns:
                raise ValueError(f"switch {s}: need dwell_ns > reconfig_ns >= 0")
            if not sw.matchings:
                raise ValueError(f"switch {s}: no matchings")
            for m, peer in enumerate(sw.matchings):
                if len(peer) != self.n_racks:
                    raise ValueError(f"switch {s} matching {m}: expected {self.n_racks} entries")
                for r, p in enumerate(peer):
                    if p == r or not -1 <= p < self.n_racks:
                        raise ValueError(f"switch {s} matching {m}: bad peer {p} for rack {r}")
                    if p >= 0 and peer[p] != r:
                        raise ValueError(f"switch {s} matching {m}: {r}->{p} is not symmetric")


def write_schedule(sch: Schedule, path: str | Path, comment: str = "") -> None:
    sch.validate()
    lines = ["rotorsim-schedule 1"]
    if comment:
        lines += [f"# {c}" for c in comment.splitlines()]
    lines += [f"racks {sch.n_racks}", f"switches {len(sch.switches)}"]
    for s, sw in enumerate(sch.switches):
        lines.append(f"switch {s} dwell_ns {sw.dwell_ns} reconfig_ns {sw.reconfig_ns} "
                     f"offset_ns {sw.offset_ns} matchings {len(sw.matchings)}")
        lines += [" ".join(str(p) for p in peer) for peer in sw.matchings]
    Path(path).write_text("\n".join(lines) + "\n")


def read_schedule(path: str | Path) -> Schedule:
    rows = []
    for raw in Path(path).read_text().splitlines():
        line = raw.split("#", 1)[0].split()
        if line:
            rows.append(line)
    if rows[0] != ["rotorsim-schedule", "1"]:
        raise ValueError(f"{path}: not a 'rotorsim-schedule 1' file")
    n_racks = int(rows[1][1])
    n_sw = int(rows[2][1])
    i, switches = 3, []
    for _ in range(n_sw):
        h = rows[i]
        sw = SwitchSchedule(dwell_ns=int(h[3]), reconfig_ns=int(h[5]), offset_ns=int(h[7]))
        k = int(h[9])
        sw.matchings = [[int(x) for x in rows[i + 1 + m]] for m in range(k)]
        switches.append(sw)
        i += 1 + k
    sch = Schedule(n_racks, switches)
    sch.validate()
    return sch
