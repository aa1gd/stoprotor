#!/usr/bin/env bash
# StopRotor container wrapper (Linux/macOS). Windows equivalent: scripts/dev.ps1
#
#   scripts/dev.sh build [--with-elements]   build the image (add SST-elements if requested)
#   scripts/dev.sh shell                     interactive shell in the container at /work
#   scripts/dev.sh test                      run the test suite inside the container
#   scripts/dev.sh run <cmd> [args...]       run any command in the container, e.g.
#                                              scripts/dev.sh run sst --version
#   scripts/dev.sh viz                       serve the visualizer at http://localhost:8080
#
# Engine: podman if installed, else docker. Override with CONTAINER_ENGINE=docker|podman.
# Memory cap per container: 8g by default. Override with STOPROTOR_MEM=12g.
set -euo pipefail

IMAGE="${STOPROTOR_IMAGE:-stoprotor-sim}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ -n "${CONTAINER_ENGINE:-}" ]]; then
  ENGINE="$CONTAINER_ENGINE"
elif command -v podman >/dev/null 2>&1; then
  ENGINE=podman
elif command -v docker >/dev/null 2>&1; then
  ENGINE=docker
else
  echo "error: neither podman nor docker found on PATH" >&2; exit 1
fi

# Bind-mount options. ':z' relabels for SELinux (Fedora); harmless elsewhere.
mount_opt=""
if command -v getenforce >/dev/null 2>&1 && [[ "$(getenforce 2>/dev/null)" != "Disabled" ]]; then
  mount_opt=":z"
fi

# Memory cap so a runaway simulation/compile can't OOM the host (16 GB laptop crashed once).
MEM="${STOPROTOR_MEM:-8g}"
run_args=(--rm --memory="$MEM" -v "$REPO:/work$mount_opt" -w /work)
if [[ "$ENGINE" == podman ]]; then
  # Rootless podman: map host UID to the container user so files stay owned by you.
  run_args+=(--userns=keep-id)
elif [[ "$(uname -s)" == Linux ]]; then
  # Rootful docker on Linux: run as the host user for the same reason.
  run_args+=(--user "$(id -u):$(id -g)")
fi
# Allocate a TTY only when attached to a terminal (so scripted/CI use works).
if [[ -t 0 && -t 1 ]]; then run_args+=(-it); fi

cmd="${1:-help}"; shift || true
case "$cmd" in
  build)
    build_args=()
    if [[ "${1:-}" == "--with-elements" ]]; then build_args+=(--build-arg BUILD_SST_ELEMENTS=1); fi
    exec "$ENGINE" build --memory="${STOPROTOR_MEM:-8g}" "${build_args[@]}" -t "$IMAGE" -f "$REPO/docker/Dockerfile" "$REPO/docker"
    ;;
  shell)
    exec "$ENGINE" run "${run_args[@]}" "$IMAGE" bash
    ;;
  test)
    exec "$ENGINE" run "${run_args[@]}" "$IMAGE" bash tests/run_all.sh "$@"
    ;;
  run)
    [[ $# -ge 1 ]] || { echo "usage: scripts/dev.sh run <cmd> [args...]" >&2; exit 2; }
    exec "$ENGINE" run "${run_args[@]}" "$IMAGE" "$@"
    ;;
  viz)
    port="${STOPROTOR_VIZ_PORT:-8080}"
    echo "Visualizer: http://localhost:$port   (Ctrl-C to stop)"
    exec "$ENGINE" run "${run_args[@]}" -p "127.0.0.1:$port:8080" "$IMAGE" \
      python3 -m http.server 8080 --bind 0.0.0.0 --directory /work/viz
    ;;
  help|-h|--help)
    sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
    ;;
  *)
    echo "unknown command: $cmd (try: build | shell | test | run | viz)" >&2; exit 2
    ;;
esac
