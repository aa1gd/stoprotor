# Learning RotorNet and Opera with the visualizer

This guide is for anyone in the project who wants to understand how RotorNet and Opera
work, without first reading both papers closely. It walks through the visualizer's
ready-made scenarios in an order that builds the ideas one at a time. At each stop it says
what to click, what to look for, and what the stop teaches. It ends with how to read the
papers' main graphs, and with questions for planning StopRotor.

Budget about 90 minutes: about 40 for RotorNet, about 40 for Opera, and the rest for the
graphs and the StopRotor section. You don't need to know anything about how the simulator
was built.

> **Where the numbers come from:** every number quoted below (hops, slices, µs, bytes)
> comes from the scenario's own guide. Those are computed from the simulation and checked
> automatically when the scenarios are generated, so they match what you'll see on screen.

---

## 0. Start the visualizer

| Your machine | Command (from the repo folder) | Then open |
|---|---|---|
| Linux (Godwin) | `scripts/dev.sh viz` | http://localhost:8080 |
| Windows (Isabel) | `.\scripts\dev.ps1 viz` | http://localhost:8080 |

Pick a scenario from the dropdown at the top right. Every scenario opens with a **guide box**
(a summary, "What to watch for", and **tour buttons** that jump to the interesting moments).
The controls are a slider and ⏮ ◀ ▶ ▶| ⏭; the keyboard works too (← → to step, space to play).
The full reference for every panel is [`visualizer.md`](visualizer.md); this guide only
tells you where to look.

**Tip:** the URL updates as you click (scenario, step, selected racks), so you can send each
other a link to an exact moment.

---

## 1. The problem both papers attack

A datacenter has many **racks**. Each rack has servers (**hosts**) and a **top-of-rack
switch (ToR)**. Racks are normally connected by layers of electrical packet switches, which
are expensive and power-hungry at high bandwidth.

An **optical circuit switch** is cheaper per bit. But it can only connect each input port
to one output port at a time, and changing those connections (**reconfiguring**) takes time:
microseconds, during which nothing passes through it.

Most optical designs reconfigure *on demand*: a central controller measures traffic,
computes a good set of connections, and reprograms the switches. That control loop is slow
and complex. **RotorNet's idea is to never compute anything.** Each optical switch, a
**rotor switch**, endlessly cycles through a fixed list of connection patterns. Every pair
of racks is guaranteed a direct connection at some point in every cycle.

### Vocabulary you'll see on screen

| Term | Meaning |
|---|---|
| **Matching** | One connection pattern of a rotor switch: it pairs racks up (rack 0 ↔ 5, 1 ↔ 3, …). Each rack is in at most one pair per switch. |
| **Circuit** | One rack pair connected by one switch right now (a gray chord in the network view). |
| **Slot** (RotorNet) / **slice** (Opera) | One step of the schedule; the visualizer advances one at a time. Our small examples use 100 µs, of which the last 10 µs is reconfiguration. |
| **Cycle** | Enough slots/slices for every switch to go through all its matchings once, so every rack pair has been directly connected once. |
| **Direct (one-hop)** | Data goes straight from its rack to the destination rack over a circuit. |
| **Indirect / two-hop** | Data goes to some *intermediate* rack first, which stores it and forwards it later on its own circuit to the destination. |
| **Bandwidth tax** | Indirect data crosses the network more than once, so it uses link capacity twice (or more). Two hops = 100% tax. |
| **Circuit-slot** | (RotorNet scenarios) how much one circuit carries in one slot, used as the unit of data. |

---

## 2. RotorNet (scenarios 7, 1–5, 8)

### 2.1 Just the connections: scenario **7 · Connections only**

*Do:* step through the 2 slots with ▶|. Watch the gray chords and the **Rotor switches**
panel on the right.

*Notice:*
- There are 8 racks on a circle and 4 rotor switches (S0–S3). Each chord is labelled with
  the switch that makes it.
- All switches change at the same moment, at the end of each slot. That's RotorNet: the
  whole network reconfigures together.
- In slot 2, **S3 is idle**. 8 racks need 7 matchings to pair everyone with everyone, but 4
  switches × 2 slots = 8 positions, so one position is empty (the "fill factor" 7/8).
- The **Connectivity** panel says every rack pair gets a direct circuit once per cycle.

*Try:* click rack 0, then **shift-click** rack 2. The **Path tool** says when 0 and 2 are next
directly connected. It also draws a two-hop alternative: first hop now (solid purple), second
hop on a later slot's circuit (dashed). That alternative is what RotorLB, below, exploits.

**The idea:** the schedule is fixed and known by everyone. No controller decides
anything at run time.

### 2.2 When one-hop is enough: scenario **1 · Uniform traffic**

Every rack has exactly one circuit-slot of data for every other rack.

*Notice:* only **blue** arrows (direct). Everything is delivered by the end of slot 2, one
cycle. When demand is spread evenly, waiting for your direct circuit costs nothing,
because every circuit is busy anyway.

### 2.3 When one-hop is terrible: scenario **2 · Permutation, one-hop only**

Each rack sends 4 circuit-slots, only to its neighbour (rack i → i+1).

*Notice:* each rack uses **one** circuit (to its neighbour), once per cycle. Its other
circuits sit idle. Throughput averages 0.125: one of each rack's 4 uplinks, in one of the
2 slots of each cycle (1/8). It takes **8 slots** to drain.

**The idea:** with a fixed schedule, *skewed* traffic (a few rack pairs with lots of data)
wastes almost all the capacity if you only send directly.

### 2.4 The fix, RotorLB: scenario **3 · Same permutation with RotorLB**

Same demand. Now racks use **RotorLB** (rotor load balancing). Racks tell their current
peers how much spare room they have, and relay each other's data one extra hop.

*Do:* use the tour buttons. Turn the **slot start / slot end** toggle in the rack panel on
and off.

*Notice:*
- **Aqua** arrows in slot 1 are *new indirect* traffic: rack 0 sends its neighbour-bound
  data through every rack it's connected to.
- **Orange** arrows from slot 2 are *second hops*: intermediates deliver what they stored.
  Never in the same slot it arrived: look at the rack panel's **H** bars (held this slot)
  vs **N** bars (forwardable now).
- The same traffic drains in **3 slots instead of 8**.

**The idea:** two-hop routing (Valiant load balancing) turns skewed traffic into roughly
uniform traffic, at the cost of a bandwidth tax. RotorLB only relays when there's spare
capacity, so uniform traffic (scenario 1) pays no tax.

### 2.5 RotorLB's bookkeeping, step by step: scenario **4 · RotorNet paper Fig 5**

This replays the paper's worked example (racks 0–3 = the paper's R1–R4). Read the **RotorLB
table** in the rack panel: *offers* (how much each side wants to relay) and *accepts* (how
much the receiver agrees to buffer).

*Notice:* R1 can buffer only 0.25 more for R3, so it accepts 0.25 for R3 and 0.75 for R4,
and R2 forwards exactly that. **The idea:** each pair negotiates locally per slot; there's
still no central controller.

### 2.6 One huge flow: scenario **5 · One elephant flow**

Rack 0 has 6 circuit-slots for rack 5. One-hop alone would need 6 cycles (12 slots).

*Notice:* RotorLB relays the elephant through racks 1, 2, 3, 4, 6 and 7. Every relayed byte
reaches rack 5 within 2 slots of its first hop. Everything is delivered by slot 3.

**The idea:** in RotorNet, a big flow *does not* have to wait a cycle per circuit-slot.
RotorLB spreads it over everyone's circuits. Keep this in mind for StopRotor (section 5).

### 2.7 The authors' own layout: scenario **8** (and **6** as a sandbox)

Scenario 8 uses the authors' 16-rack matchings. Its tour shows a pair (0 → 2) where two-hop
**beats** waiting: the direct circuit is 2 slots away, but via rack 1 the data arrives in 1.
Scenario 6 is a busier mix to explore freely. Try **show only transfers touching the
selected rack**.

### RotorNet's weakness

Everything in RotorNet is one or two hops on circuits that exist *now*, and the whole network
goes dark while the switches reconfigure. A small, latency-sensitive message whose direct
circuit just passed must wait for the next one, or relay through an intermediate that waits
for *its* circuit. At datacenter scale (hundreds of racks, long cycles), that wait is
milliseconds. **Opera fixes this.**

---

## 3. Opera (scenarios Opera A–H)

Opera keeps the rotor switches but changes two things:

1. **Staggered reconfiguration.** Switches reconfigure *one at a time*, offset by one slice.
   With `u` switches, `u − 1` are always up.
2. **Multi-hop routing for small flows.** The circuits of the `u − 1` up switches together
   form an **expander graph**: a sparse random-like graph where every rack reaches every other
   rack in a few hops. Small (**low-latency**) flows go *immediately* over a multi-hop path
   through other racks' ToRs. Large (**bulk**) flows still use RotorLB like RotorNet. A flow
   counts as bulk if it is 15 MB or more, or if the application tags it bulk.

### 3.1 Slices and the expander: **Opera A**

*Do:* step slice by slice. Set a source and destination (click, shift-click) and keep them
while you step.

*Notice:*
- Exactly one switch is **dashed amber** in every slice: it reconfigures at the end of this
  slice. Low-latency paths avoid it for the *whole* slice, so no packet is ever on a circuit
  when it goes down.
- The **purple path** changes every slice, but there's always one. The direct circuit
  appears once per cycle (the "next direct circuit" countdown).
- The timeline shows average path length per slice: 1.7–2.2 hops here, never more than 5.

### 3.2 The paper's Fig 5: **Opera E**

Racks 0–7 are the paper's ToRs 1–8, S0–S3 its switches 1–4. Use the two tour buttons:
- **Slice 4 = Fig 5a:** no direct 0–7 circuit; low-latency traffic goes now on the figure's
  red path 0 → 5 → 7 (two hops: a 100% bandwidth tax).
- **Slice 8 = Fig 5b:** S1 connects 0 and 7 directly: the figure's blue path, which bulk
  traffic waits for.

(The layout is from our generator, chosen so that everything the paper says about the figure
holds; see deviation #17.)

### 3.3 Real packets: **Opera G**, then **F**, then **D**

These scenarios replay a packet-level simulation, not just the schedule. **Dark (ink)
arrows** are low-latency packets; **blue / aqua / orange** are bulk (direct / indirect /
second hop, the same meaning as in RotorNet).

- **Opera G: packets avoid the reconfiguring switch.** In slice 2 the dashed switch S2
  happens to hold the direct 0–1 circuit. The packets go **4 hops around it** instead, and
  still finish inside the slice (58 µs). That's the price of never being caught by a
  reconfiguration.
- **Opera F: small vs large flow from the same host.** At slice 4, host 0 starts a 100 KB
  flow and a 20 MB flow to rack 7.
  - The small one leaves at once on Fig 5a's path and finishes in 89 µs.
  - The large one never takes a multi-hop path. RotorLB sends it one hop at a time, to
    intermediates (aqua) or directly (blue) only in slices where 0–7 is connected.
  - Watch the **FCT chart** (flow completion time) fill in as flows finish.
- **Opera D: everything at once.**
  - A 6-to-1 **incast** overflows queues: **red ✕ badges** show packets **trimmed** to
    headers (NDP, Opera's low-latency transport). Turn on the **ctrl** toggle to see the
    receivers' **NACKs** (red), which ask for retransmissions.
  - The **rack panel** shows queues per class (low-latency, bulk local, bulk stored), and a
    table of each switch port's priority queues.
  - In the FCT chart, the **hollow square** is a 600 KB flow the application tagged bulk. It
    takes 4.17 ms, vs 0.53 ms for the same size sent as low-latency.

Uncheck **show traffic** at any time to go back to the connections-only view with the path
tool.

### 3.4 At real scale: **Opera B** and **Opera H**

- **Opera B** is the authors' 108-rack, 6-switch network: 108 slices of 60.5 µs per cycle.
  Paths are 3.05–3.17 hops on average, never more than 5. From rack 0, a direct circuit can
  be up to **102 of 108 slices** away. That's why bulk waits and low-latency doesn't. Note
  "54 circuits" per switch in the Rotor switches panel: each matching pairs up *all* racks.
- **Opera H** runs 16 slices of packets on the same network. Twelve 100 KB flows finish in
  89–94 µs over 2–5 hops. Rack 0's 20 MB bulk flow to rack 107 (direct circuit 98 slices
  away) moves only two-hop, through 16 intermediate racks.

### 3.5 When the expander breaks: **Opera C**

An unlucky random layout (one our generator would normally reject). In slice 2 the three up
switches don't connect everyone. The **Connectivity** panel turns red with two "islands"
({0,2,4,5} and {1,3,6,7}), and racks with no path from the source get a red ✕. Only the
reconfiguring switch bridges the islands, and routing can't use it. **Stopping rotors (StopRotor)
can create exactly this situation**, so this panel and the "no path" timeline chart are the
tools to watch in Phase 5.

---

## 4. Reading the papers' graphs

Our reproductions, with each paper value next to ours, are in
[`results/rotornet.md`](results/rotornet.md) and [`results/opera.md`](results/opera.md).
What each graph means:

### RotorNet

- **Fig 8 (throughput vs traffic density).**
  - *x*: what fraction of rack pairs have a lot of data. Low density = skewed traffic
    (scenarios 2, 3, 5); high = uniform (scenario 1).
  - *y*: throughput relative to an ideal packet switch.
  - One-hop only collapses at low density; RotorLB stays at least about 0.5 everywhere, with
    its minimum around 0.57 (ours: 0.561). That's scenario 2 vs 3, measured over thousands
    of random demands.
- **Fig 9 (two-hop delivery time).** How many slots a relayed piece of data takes from its
  first hop to its second. The worst case is bounded (≤ 9 slots in their setup; ours exactly
  9.000): RotorLB's two-hop never waits arbitrarily long. Scenario 5 shows the bound on a
  small network.
- **Fig 11 (buffering).** How much relayed data each rack must store. It peaks around
  350–400 MB per rack in their 256-rack setup (ours: 361 MB). That's the H/N bars in the rack
  panel, at scale.

### Opera

- **Fig 4 (path-length CDF).** For all rack pairs, how many hops the low-latency path takes.
  Opera's paths are a bit longer than a static expander's and much shorter than a fat tree's.
  That's the purple path and the path-length timeline in Opera A and B.
- **FCT-vs-size plots (Figs 7 and 9).** These are the most important graphs to learn to read:
  - *x* is flow size (log scale), *y* is flow completion time (log scale).
  - One curve per load (the percentage of network capacity in use). Each point is a tail
    latency, usually the 99th percentile.
  - A good network keeps small flows near the bottom even as load rises. A curve that shoots
    up means that network is saturated at that load.
  - **Fig 7 (Datamining, mixed sizes):** the electrical baselines saturate past 25% load,
    while Opera still carries 40%. Small flows stay fast because they ride the expander;
    flows of 15 MB and up become bulk and pay the wait for circuits.
  - **Fig 9 (Websearch, all mid-size, all low-latency):** Opera's limit is about 10% load,
    because every byte pays the multi-hop bandwidth tax.
- **Fig 8 (100 KB all-to-all shuffle, tagged bulk).** Bulk via RotorLB finishes the whole
  shuffle in about 60 ms (ours 64.3 ms) vs about 225 ms for the baselines. The application
  tag matters: the same 100 KB flows as low-latency would pay the multi-hop tax.

The visualizer's **FCT chart** (Opera D, F, H) is a tiny version of Figs 7 and 9: one dot per
flow, x = size, y = completion time, with the 15 MB cutoff drawn.

---

## 5. What this means for StopRotor

The proposal's premise: in RotorNet and Opera, a large message whose direct circuit goes
away "potentially has to wait up to one whole cycle" to continue. StopRotor stops that rotor
until the message finishes. Things the visualizer shows that should shape the plan:

1. **Bulk doesn't really sit idle for a cycle in Opera, because RotorLB spreads it.**
   - In Opera D, F and H, the 20 MB flows move two-hop from the first slices, long before
     their direct circuit comes up.
   - Our step-3.4 test found a lone 100 MB flow gets 95% of the bandwidth available to its
     host this way.
   - So the cost StopRotor removes is mostly the **bandwidth tax of two-hop**, which matters
     **when the network is loaded** (spare capacity for relaying runs out), not the waiting.
   - The evaluation should look where load is high and bulk is significant: Fig 7's 25–40%
     Datamining loads.
2. **Stopping a rotor freezes a whole matching, not one circuit.**
   - In Opera B each switch holds 54 circuits.
   - Stopping one for a single large flow also freezes 53 other pairs' circuits: good for
     pairs that happen to be on it, bad for everyone waiting for that switch's *next*
     matching.
   - This is the proposal's "many small rotors" argument, and PLAN's open question on
     **stop granularity**.
3. **A stopped rotor changes the expander.**
   - Opera's routes are precomputed per slice, assuming exactly one switch is down.
   - A stopped switch is *up* (its circuits keep working), but the schedule is no longer
     the fixed one.
   - With a resume rule where a resumed rotor carries on from where it stopped (decision
     D9), two switches can reconfigure in the same slice. Islands like Opera C become
     possible.
   - Routes must come from the live rotor map: PLAN's **routing during a stop** and
     **control latency** questions.
4. **The 15 MB cutoff is a trade-off you can see.** Opera F and D show low-latency vs bulk
   for the same sizes. Proposal step 3 raises the cutoff while a rotor is stopped. The FCT
   chart is the natural way to show that effect in a scenario.
5. **What we'll need to see next:**
   - a `STOPPED` switch state in traces and in the viewer (planned, PLAN 5.1);
   - a scenario where a rotor stops and resumes (PLAN 5.6);
   - the connectivity panel and the "no path" chart, to check that at least 3 rotors keep
     the network connected.

### Questions to settle together before Phase 5 (from PLAN's Phase 5 outline)

- **Stop granularity:** does one long flow stop the whole rotor, freezing all its N/2
  circuits?
- **Trigger:** what exactly triggers a stop? "Flow larger than one slot's worth" is
  proposal step 1. How does the ToR know the flow's size and remaining time?
- **Control latency:** how fast do stop/resume and the global rotor map reach every ToR?
  In-band, or a separate control network with a fixed delay?
- **Routing during a stop:** recompute routes online, or precompute per stopped-switch
  combination?
- **Evaluation:** which workloads and loads would show StopRotor's benefit? Given point 1:
  loaded networks with significant bulk. And what's the fair comparison: Opera with
  RotorLB, as the authors ran it?

---

## Cheat sheet

| On screen | Meaning |
|---|---|
| Gray chord, label S*k* | A circuit made by rotor switch *k* this step |
| **Dashed amber** chord (Opera) | That switch reconfigures at the end of this slice; low-latency paths avoid it |
| **Purple** line with arrows | The path tool: the low-latency path now (Opera), or direct / two-hop (RotorNet). In packet scenarios it shows when traffic is hidden. |
| Blue / aqua / orange arrows | Bulk data: direct / first hop of two-hop / second hop of two-hop |
| Ink (dark) arrows | Opera low-latency data packets; dashed = trimmed headers; thin gray = ACK/NACK/PULL (turn on "ctrl") |
| Red ✕ badge | Packets trimmed at that rack (hover for details) |
| Red "NACK ×n" arrow | Receivers asking for retransmissions |
| Blue / purple ring on a rack | Path source / destination |
| Red dashed ring with ✕ | No low-latency path from the source this slice |
| ✓ / ✕ in Connectivity | Connected / split (islands listed) |

**Keyboard:** ← → step · space play/pause · Home/End first/last.

**Mouse:** click a rack = source (or select it in RotorNet traffic scenarios) · shift-click =
destination · hover anything for details · click a point in a timeline chart to jump there.
