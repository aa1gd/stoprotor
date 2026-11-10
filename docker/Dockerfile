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

ARG SST_VERSION=16.0.0
ARG SST_CORE_SHA256=20733d6334bc80dd8cf5695d1eb3bd32ada80dcf3151695b8dbdbbac28ead616
ARG SST_ELEMENTS_SHA256=e0f72777df2d0619bd529334994132d919bd0cdc8f1e84bcbc4200564482258f
# sst-elements (merlin, etc.) is not needed by our own element library; it is optional
# because it adds a long compile. Set to 1 to include it.
ARG BUILD_SST_ELEMENTS=0
ARG USER_UID=1000
ARG USER_GID=1000

ENV DEBIAN_FRONTEND=noninteractive \
    SST_PREFIX=/opt/sst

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
    make -j"$(nproc)"; \
    make install; \
    cd /; rm -rf /tmp/core /tmp/core.tgz

ENV PATH=${SST_PREFIX}/bin:${PATH}

# ---- SST elements (optional) --------------------------------------------------------------
RUN set -eux; \
    if [ "${BUILD_SST_ELEMENTS}" = "1" ]; then \
      cd /tmp; \
      curl -fsSL -o elem.tgz \
        "https://github.com/sstsimulator/sst-elements/releases/download/v${SST_VERSION}_Final/sstelements-${SST_VERSION}.tar.gz"; \
      echo "${SST_ELEMENTS_SHA256}  elem.tgz" | sha256sum -c -; \
      mkdir elem && tar xzf elem.tgz -C elem --strip-components=1; \
      cd elem; \
      ./configure --prefix="${SST_PREFIX}" --with-sst-core="${SST_PREFIX}"; \
      make -j"$(nproc)"; \
      make install; \
      cd /; rm -rf /tmp/elem /tmp/elem.tgz; \
    fi

# ---- Non-root user ------------------------------------------------------------------------
# Ubuntu 24.04 ships a default `ubuntu` user at UID 1000; replace it with `dev`.
# Rootless podman runs with --userns=keep-id so the host UID maps to `dev` and files written
# to the bind-mounted repo stay owned by the host user. HOME is world-writable so a host UID
# other than 1000 still works.
RUN set -eux; \
    userdel -r ubuntu 2>/dev/null || true; \
    groupadd -g "${USER_GID}" dev; \
    useradd -m -u "${USER_UID}" -g "${USER_GID}" -s /bin/bash dev; \
    chmod 1777 /home/dev

USER dev
ENV HOME=/home/dev
WORKDIR /work

CMD ["bash"]
