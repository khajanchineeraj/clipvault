#!/usr/bin/env bash
# Run scripts/ci_local.sh inside the docker/ci runner image, so the host needs
# only Docker (no apt packages, no sudo, no pip).
#
# Usage:
#   ./scripts/ci_docker.sh                         # full suite (includes mutmut)
#   CLIPVAULT_CI_QUICK=1 ./scripts/ci_docker.sh    # skip mutmut (PR-style)
#   ./scripts/ci_docker.sh bash                    # shell in the runner
#
# The repo (and its git common dir, for worktrees) and /tmp are mounted at
# the same host paths: nested `docker run -v` calls resolve paths on the host.
# The container is --privileged and holds the host Docker socket, so treat it
# as host-root equivalent: run it only on a dev machine you control.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: docker daemon not reachable (add your user to the docker group)" >&2
  exit 1
fi

IMAGE="clipvault-ci:local"
docker build \
  --build-arg CI_UID="$(id -u)" \
  --build-arg CI_GID="$(id -g)" \
  -f docker/ci/Dockerfile \
  -t "$IMAGE" \
  "$ROOT"

GIT_COMMON="$(cd "$(git rev-parse --git-common-dir)" && pwd)"
declare -a MOUNTS=(-v "$ROOT:$ROOT" -v /tmp:/tmp -v /var/run/docker.sock:/var/run/docker.sock)
case "$GIT_COMMON" in
  "$ROOT"/*) ;;
  *) MOUNTS+=(-v "$GIT_COMMON:$GIT_COMMON") ;;
esac

# Pass by name only (`-e VAR`) so values, including the repo-access token,
# never appear in the docker command line or `docker inspect` args.
declare -a ENVS=()
for var in CLIPVAULT_CI_QUICK CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS CLIPVAULT_FUZZ_SECONDS \
  CLIPVAULT_UPGRADE_FROM CLIPVAULT_REPO_ACCESS_TOKEN; do
  if [[ -n "${!var:-}" ]]; then
    ENVS+=(-e "$var")
  fi
done

TTY=()
if [[ -t 0 && -t 1 ]]; then
  TTY=(-it)
fi

exec docker run --rm "${TTY[@]}" --privileged \
  "${MOUNTS[@]}" "${ENVS[@]}" \
  -w "$ROOT" \
  "$IMAGE" "$@"
