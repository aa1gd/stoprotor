# StopRotor simulation image.
#
# Contains SST-core (and optionally SST-elements) built from pinned, checksum-verified
# release tarballs. Later PLAN steps add: opera-sim/htsim reference simulator (P0.3) and
# the Python analysis toolchain (P0.4).
#
# Build via the wrappers (they pick podman or docker automatically):
#   Linux:   scripts/dev.sh build            [--with-elements]
#   Windows: scripts\dev.ps1 build           [-WithElements]

FROM docker.io/library/ubuntu:24.04

# NOTE: declare each ARG right before the step that uses it. A build arg with a non-default
# value invalidates the cache for every step after its declaration, so declaring
# BUILD_SST_ELEMENTS at the top would force the elements variant to recompile SST-core.
ARG SST_VERSION=16.0.0
ARG SST_CORE_SHA256=20733d6334bc80dd8cf5695d1eb3bd32ada80dcf3151695b8dbdbbac28ead616

ENV DEBIAN_FRONTEND=noninteractive \
    SST_PREFIX=/opt/sst

# Compile parallelism. Unbounded `make -j$(nproc)` exhausted 16 GB of RAM on a laptop while
# compiling SST-elements (global OOM). Default: one job per 2 GB of currently available
# memory, capped at nproc. Override with --build-arg BUILD_JOBS=<n>.
ARG BUILD_JOBS=auto
RUN printf '%s\n' '#!/bin/sh' \
      'if [ "$BUILD_JOBS" != auto ]; then echo "$BUILD_JOBS"; exit; fi' \
      'awk -v n="$(nproc)" '"'"'/MemAvailable/ {j=int($2/2097152); if (j<1) j=1; if (j>n) j=n; print j}'"'"' /proc/meminfo' \
      > /usr/local/bin/build-jobs && chmod +x /usr/local/bin/build-jobs

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential python3 python3-dev zlib1g-dev \
      ca-certificates curl git less nano \
 && rm -rf /var/lib/apt/lists/*

# ---- SST core -----------------------------------------------------------------------------
# MPI is disabled: single-machine runs use SST's thread parallelism (`sst -n <threads>`).
RUN set -eux; cd /tmp; \
    curl -fsSL -o core.tgz \
      "https://github.com/sstsimulator/sst-core/releases/download/v${SST_VERSION}_Final/sstcore-${SST_VERSION}.tar.gz"; \
    echo "${SST_CORE_SHA256}  core.tgz" | sha256sum -c -; \
    mkdir core && tar xzf core.tgz -C core --strip-components=1; \
    cd core; \
    ./configure --prefix="${SST_PREFIX}" --disable-mpi; \
    make -j"$(BUILD_JOBS=${BUILD_JOBS} build-jobs)"; \
    make install; \
    cd /; rm -rf /tmp/core /tmp/core.tgz

ENV PATH=${SST_PREFIX}/bin:${PATH}

# ---- SST elements (optional) --------------------------------------------------------------
# sst-elements (merlin, etc.) is not needed by our own element library; it is optional
# because it adds a long compile. Set to 1 to include it.
ARG BUILD_SST_ELEMENTS=0
ARG SST_ELEMENTS_SHA256=e0f72777df2d0619bd529334994132d919bd0cdc8f1e84bcbc4200564482258f
RUN set -eux; \
    if [ "${BUILD_SST_ELEMENTS}" = "1" ]; then \
      cd /tmp; \
      curl -fsSL -o elem.tgz \
        "https://github.com/sstsimulator/sst-elements/releases/download/v${SST_VERSION}_Final/sstelements-${SST_VERSION}.tar.gz"; \
      echo "${SST_ELEMENTS_SHA256}  elem.tgz" | sha256sum -c -; \
      mkdir elem && tar xzf elem.tgz -C elem --strip-components=1; \
      cd elem; \
      ./configure --prefix="${SST_PREFIX}" --with-sst-core="${SST_PREFIX}"; \
      make -j"$(BUILD_JOBS=${BUILD_JOBS} build-jobs)"; \
      make install; \
      cd /; rm -rf /tmp/elem /tmp/elem.tgz; \
    fi

# ---- Extra tools (kept after the SST build so adding packages doesn't recompile SST) -------
# `time` provides /usr/bin/time -v for peak-memory measurements (CLAUDE.md resource rules).
RUN apt-get update \
 && apt-get install -y --no-install-recommends time \
 && rm -rf /var/lib/apt/lists/*

# ---- Reference simulator: opera-sim (htsim) -------------------------------------------------
# Authors' simulator from the Opera paper (NSDI '20), BSD-3. Sparse, blobless checkout of only
# the source, topology files and flow-size CDFs (the repo's ~900 MB of 2020 results are skipped).
# Builds with Ubuntu's g++ 13 instead of the g++-7 its Makefiles name; no source changes needed.
# Binaries: /opt/opera-sim/src/{opera,clos,expander}/datacenter/htsim_*
ARG OPERA_SIM_COMMIT=c09861386c21b5f53cfa80e5dacbbe02483d4918
ENV OPERA_SIM=/opt/opera-sim
RUN set -eux; \
    git clone --quiet --filter=blob:none --no-checkout \
      https://github.com/TritonNetworking/opera-sim "${OPERA_SIM}"; \
    cd "${OPERA_SIM}"; \
    git sparse-checkout set --no-cone '/src/' '/topologies/*.txt' '/Figure1_traffic/*.csv' \
      '/License.txt' '/README.md'; \
    git checkout --quiet "${OPERA_SIM_COMMIT}"; \
    # Patch: the flow-file loaders loop on `while(!input.eof())` and index vtemp[0..3] even for
    # a blank line, so any flow file ending in a newline segfaults (UB). Skip short lines.
    # No effect on valid input. See docs/deviations.md.
    for f in src/*/datacenter/main*.cpp; do \
      sed -i 's|^\([[:space:]]*\)vtemp.push_back(temp);$|&\n\1if (vtemp.size() < 4) continue; // stoprotor patch: skip blank lines|' "$f"; \
    done; \
    test "$(grep -l 'stoprotor patch' src/*/datacenter/main*.cpp | wc -l)" -eq 9; \
    jobs="$(BUILD_JOBS=${BUILD_JOBS} build-jobs)"; \
    for net in opera clos expander; do \
      cd "${OPERA_SIM}/src/${net}"; \
      make -s clean; make -j"${jobs}" CC=g++ lib; \
      cd datacenter; make -s clean; make -j"${jobs}" CC=g++; \
    done; \
    rm -rf "${OPERA_SIM}/.git"; \
    ls "${OPERA_SIM}"/src/*/datacenter/htsim_*

# ---- Reference model: RotorNet Matlab scripts (run under GNU Octave) -----------------------
# Authors' fluid-flow model of RotorNet/RotorLB from the SIGCOMM '17 paper, BSD-3, one directory
# per paper figure (7-12). Used unmodified as ground truth for our SST RotorLB (PLAN 0.5).
# Their drivers need Matlab's Parallel Toolbox (parpool/parfor); our own Octave drivers in
# tools/rotornet_ref/ call their RotorLB.m functions directly instead.
ARG ROTORNET_COMMIT=1ac89e5050181a080ce89e3a78adb3566cb42c58
ENV ROTORNET_REF=/opt/rotornet
RUN apt-get update \
 && apt-get install -y --no-install-recommends octave \
 && rm -rf /var/lib/apt/lists/* \
 && git clone --quiet https://github.com/TritonNetworking/rotornet "${ROTORNET_REF}" \
 && git -C "${ROTORNET_REF}" checkout --quiet "${ROTORNET_COMMIT}" \
 && rm -rf "${ROTORNET_REF}/.git"

# ---- Python analysis toolchain (PLAN 0.4) ----------------------------------------------------
# Ubuntu-packaged versions (no pip: avoids PEP 668 and keeps builds reproducible from apt).
# Our own package lives in the bind-mounted repo at /work/tools/rotortools, so it is put on
# PYTHONPATH rather than installed; edits take effect without rebuilding the image.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3-numpy python3-scipy python3-pandas python3-matplotlib python3-networkx \
      python3-yaml python3-pytest python3-jsonschema nodejs \
 && rm -rf /var/lib/apt/lists/*
ENV PYTHONPATH=/work/tools \
    MPLBACKEND=Agg

# ---- Non-root user ------------------------------------------------------------------------
# Ubuntu 24.04 ships a default `ubuntu` user at UID 1000; replace it with `dev`.
# Rootless podman runs with --userns=keep-id so the host UID maps to `dev` and files written
# to the bind-mounted repo stay owned by the host user. HOME is world-writable so a host UID
# other than 1000 still works.
ARG USER_UID=1000
ARG USER_GID=1000
RUN set -eux; \
    userdel -r ubuntu 2>/dev/null || true; \
    groupadd -g "${USER_GID}" dev; \
    useradd -m -u "${USER_UID}" -g "${USER_GID}" -s /bin/bash dev; \
    chmod 1777 /home/dev

USER dev
ENV HOME=/home/dev
WORKDIR /work

CMD ["bash"]
