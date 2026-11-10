# Progress Log

Newest entries at the bottom. One entry per completed (or abandoned) `PLAN.md` step.

Format:
```
## YYYY-MM-DD — P<phase>.<step> <step name>
- **Author/session:** <who ran it>
- **PR:** #<n>
- **Done:** ...
- **Evidence:** test output / plots / numbers vs. paper
- **Follow-ups:** ...
```

---

## 2026-11-10 — P0.1 Repo scaffolding and project plan
- **Author/session:** Godwin (Claude Code)
- **PR:** #1
- **Done:** Wrote `PLAN.md` (phased roadmap with acceptance criteria and reference parameters
  extracted from the RotorNet and Opera papers), `CLAUDE.md` (workflow conventions), README,
  `.gitattributes` (LF endings for cross-platform), `.gitignore`, decision/deviation logs; moved
  papers and proposal into `docs/papers/`.
- **Evidence:** n/a (documentation only).
- **Follow-ups:** Partner to review plan; next step is P0.2 (container image with SST 16.0.0).

## 2026-11-10 — P0.2 Container image with SST
- **Author/session:** Godwin (Claude Code)
- **PR:** #2
- **Done:**
  - `docker/Dockerfile`:
    - Ubuntu 24.04 with SST-core 16.0.0 built from the release tarball. The SHA-256 is
      pinned and MPI is disabled.
    - Optional SST-elements 16.0.0 via `BUILD_SST_ELEMENTS=1`.
    - Runs as non-root user `dev`, replacing Ubuntu's default UID-1000 user.
  - Wrappers `scripts/dev.sh` (Podman/Docker on Linux) and `scripts/dev.ps1` (Windows),
    with `build | shell | test | run <cmd>`. There's no compose, because none is
    installed on Fedora (D4).
  - Smoke test `tests/smoke/`: a two-component `smoketest` element library that
    ping-pongs `StringEvent`s over a 10 ns link. Run it with `tests/run_all.sh`.
- **Evidence:**
  - `scripts/dev.sh test` on Fedora 45 / Podman 6.1.3 (rootless, SELinux enforcing):
    - prints `SST-Core Version (16.0.0)`;
    - each pinger receives 5/5 messages and the simulation ends at exactly 100 ns;
    - `ALL TESTS PASSED`.
  - Build outputs on the host are owned by UID 1000, not root.
  - The image is 1.17 GB.
  - `dev.ps1` was exercised under PowerShell 7 in a container with a stub engine:
    argument passthrough (`sst -n 4 ...`), `build -WithElements`, `test`, `help`, and the
    usage error all behave correctly. It has not yet been run on real Windows.
- **Findings:**
  - `sst-register` fails in a fresh container because no config file is writable. We use
    the stateless `sst --add-lib-path=<dir>` instead.
  - SST 16 renamed `Clock::Handler2` back to `Clock::Handler`, and `Handler2` is
    deprecated until SST 17.
  - **Incident:** building the optional SST-elements with `make -j16` ran the 16 GB
    laptop out of memory. The kernel OOM killer fired at 18:15:40 and GNOME restarted.
    Fixes:
    - `make` parallelism is now about one job per 2 GB of free RAM (`BUILD_JOBS`).
    - The wrappers cap every container and build at `STOPROTOR_MEM=8g`.
    - `CLAUDE.md` gained a "Resource limits and test sizing" section: start with the
      smallest case and ask before heavy runs.
  - After the fix, the main image rebuilt with `make -j4` in 10.3 min (i7-1260P), and the
    smoke test passed.
- **Follow-ups:**
  - Isabel to run `.\scripts\dev.ps1 build` and `test` on Windows 11.
  - The SST-elements variant (`--with-elements`) is **untested**. Nothing in the plan
    needs it. If someone tries it, keep it at 8 GB and 4 or fewer jobs.
  - Next step is P0.3 (opera-sim reference simulator).
