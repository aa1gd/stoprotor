# Visualizer: stepping through a rotor network slot by slot

The visualizer replays a simulation one **timeslot** at a time. In each slot it shows which
circuits the rotor switches set up, what every rack sends over them, and how the queues and
RotorLB decisions change. It's a static web page (`viz/`): plain HTML, JavaScript, and SVG,
with no build step and no internet access needed.

![Overview: scenario 3, RotorLB on a permutation, slot 1](img/viz-overview.png)

> **Learning the networks rather than the tool?** Read
> [`learn-rotornet-opera.md`](learn-rotornet-opera.md) first: it walks through the scenarios
> (RotorNet 1–8, Opera A–H) in an order that explains how RotorNet and Opera work.

## Start it

| | Command | Then open |
|---|---|---|
| Linux (Fedora, Podman) | `scripts/dev.sh viz` | http://localhost:8080 |
| Windows 11 (Docker Desktop) | `.\scripts\dev.ps1 viz` | http://localhost:8080 |

Stop the server with Ctrl-C. To use a different port, set `STOPROTOR_VIZ_PORT=8099` first.

You can also run it **without a server**: open `viz/index.html` directly in a browser and
use **Open trace…** to pick a `.trace.json` file. The scenario dropdown needs the server,
because browsers block `fetch` from `file://`.

## The teaching scenarios (`viz/scenarios/`)

Pick one from the dropdown. Each comes with a **guide** at the top: a summary, a "what to
watch for" list, and **tour buttons** that jump to the right slot and rack with the right
filters set. The numbers in the guides are computed from the simulation and checked by
`tests/python/test_scenarios.py`, so they always match what you see.

| # | Scenario | The lesson |
|---|---|---|
| 1 | Uniform traffic | One-hop is already optimal: RotorLB sends nothing indirectly, everything drains in one cycle, and the idle padding slot (fill factor 7/8) is visible |
| 2 | Permutation, one-hop only | The skew problem: each rack can use only the single circuit to its neighbour, so throughput averages 1/8 and draining takes 8 slots |
| 3 | Same permutation, RotorLB | Two-hop load balancing: indirect in slot 1, second hops from slot 2 on, and the same traffic done in 3 slots |
| 4 | RotorNet paper Fig 5 | The paper's worked example, exactly: R1 accepts 0.25 for R3 and 0.75 for R4 from R2 |
| 5 | Elephant + background | One big flow is spread over 6 intermediate racks, and every relayed byte arrives within the N_m + 1 bound |
| 6 | Sandbox | A busier mix to explore |

To regenerate them after changing the simulator:

```bash
scripts/dev.sh run python3 -m rotortools.scenarios
```

## Reading the screen

**Colors mean traffic categories everywhere** (arrows, queue bars, and charts):

| Color | Arrows (transfers) | Queue bars (rack panel) |
|---|---|---|
| Blue | **direct**: local traffic sent on its one-hop path | **L**: local traffic waiting for a circuit |
| Orange | **second hop**: stored two-hop traffic delivered to its destination | **N**: stored two-hop traffic, forwardable now |
| Aqua | **new indirect**: first hop of two-hop traffic, to an intermediate rack | **H**: two-hop traffic that arrived *this* slot, held until next slot |

- **Network:**
  - Racks sit on a circle.
  - Gray chords are the circuits up this slot, labelled with the rotor switch (`S0`, `S1`,
    …) that implements them.
  - Arrow width is proportional to bytes. Hover any arrow for its exact bytes, its switch,
    and its original sources or final destinations.
  - Click a legend entry to hide that kind.
  - Tick **show only transfers touching the selected rack** to follow one rack.
- **Rotor switches:** each switch's state, its matching index (`m1/2` means matching 1 of 2
  in the cycle), and its circuit pairs. `idle slot` means the switch has no matching this
  slot; that padding is the fill factor.
- **Rack panel** (click a rack):
  - queues per destination in **circuit-slots** (1 = what one circuit carries in one slot);
    switch between **slot start** (before sending) and **slot end**;
  - the **RotorLB table** lists, per peer:
    - its offer and ours (local queue after phase 1, plus spare circuit capacity);
    - what we accept, i.e. how much we'll relay for it;
    - what it accepts from us.
- **Timeline:** throughput per slot (relative to circuit-up capacity) and bytes queued at
  slot end. Click a slot to jump there.
- **Transfers table:** the same data as the arrows, in text form.

![Scenario 4: the RotorNet paper's Fig 5 worked example](img/viz-fig5.png)

## Controls

| Action | Mouse | Keys |
|---|---|---|
| Previous / next slot | ◀ / ▶\| | ← / → |
| First / last slot | ⏮ / ⏭ | Home / End |
| Play / pause | ▶ (speed menu) | Space |
| Jump | Slider, or click the timeline | — |

**Deep links:** the URL tracks the view, so you can share a link that opens on the same
picture. The parameters are:
- `trace=scenarios/rotornet/5-elephant.trace.json`
- `step=` (0-based slot)
- `rack=`
- `focus=1`
- `kinds=direct,indirect`
- `which=end`

![Focus mode: only rack 0's direct and indirect transfers (scenario 5, slot 1)](img/viz-focus.png)

## Making your own trace

Any small fluid RotorNet run can be traced. Keep it to 8–16 racks, because traces grow with
racks² × slots.

```bash
scripts/dev.sh run python3 -m rotortools.trace --racks 8 --switches 4 \
    --demand random:20:1 --amount 2 --bulk rotorlb --cycles 3 -o viz/my.trace.json
```

Then open http://localhost:8080/?trace=my.trace.json, or use **Open trace…**. The format
is documented in [`trace-format.md`](trace-format.md).

## For developers

- **`viz/model.js`**: all trace-to-view logic, as pure functions. It's unit-tested with
  `node --test tests/viz/`: views are identical stepping forward, backward, or by random
  jumps, and every displayed number equals the trace.
- **`viz/app.js`**: rendering and input only.
- **Colors** follow the project's validated categorical palette (decision D10).
