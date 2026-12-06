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

# Never let the repo-access token reach the runner container's environment
# (docker stores -e values in the container config). It is used only by a
# separate, short-lived check container below.
REPO_ACCESS_TOKEN="${CLIPVAULT_REPO_ACCESS_TOKEN:-}"
unset CLIPVAULT_REPO_ACCESS_TOKEN

if ! docker info >/dev/null 2>&1; then
  echo "ERROR: docker daemon not reachable (add your user to the docker group)" >&2
  exit 1
fi

# Mount the socket of the daemon that just answered `docker info`, so nested
# jobs use the same daemon (rootless Docker has no /var/run/docker.sock).
DOCKER_ENDPOINT="${DOCKER_HOST:-$(docker context inspect --format '{{.Endpoints.docker.Host}}' 2>/dev/null || true)}"
case "$DOCKER_ENDPOINT" in
  unix://*) DOCKER_SOCK="${DOCKER_ENDPOINT#unix://}" ;;
  "") DOCKER_SOCK=/var/run/docker.sock ;;
  *)
    echo "ERROR: Docker endpoint $DOCKER_ENDPOINT is not a local unix socket; nested CI jobs need one" >&2
    exit 1
    ;;
esac
if [[ ! -S "$DOCKER_SOCK" ]]; then
  echo "ERROR: Docker socket $DOCKER_SOCK (from the active context) is not a socket" >&2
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
declare -a MOUNTS=(-v "$ROOT:$ROOT" -v /tmp:/tmp -v "$DOCKER_SOCK:/var/run/docker.sock")
case "$GIT_COMMON" in
  "$ROOT"/*) ;;
  *) MOUNTS+=(-v "$GIT_COMMON:$GIT_COMMON") ;;
esac

# Live repo-access check in its own container: the token goes in on stdin
# (never -e, never a host file) and is read only by the check process.
# HEAD is read before the check runs; ci_local.sh records PASS only from the
# proof file this container writes after the check itself succeeded.
PROOF_DIR=""
if [[ -n "$REPO_ACCESS_TOKEN" && "${CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS:-}" != "1" ]]; then
  CHECKED_HEAD="$(git rev-parse HEAD)"
  PROOF_DIR="$(mktemp -d /tmp/clipvault-repo-access.XXXXXX)"
  trap 'rm -rf "$PROOF_DIR"' EXIT
  echo "========== repo-access (separate container) =========="
  # printf is a shell builtin: the token never appears in a process listing.
  if ! printf '%s' "$REPO_ACCESS_TOKEN" | docker run --rm -i --privileged "${MOUNTS[@]}" \
    -w "$ROOT" "$IMAGE" \
    bash -c 'CLIPVAULT_REPO_ACCESS_TOKEN="$(cat)" python3 ./scripts/check_repo_access.py \
      && printf "result=PASS\nhead=%s\n" "$1" >"$2/proof"' _ "$CHECKED_HEAD" "$PROOF_DIR"; then
    echo "ERROR: live repo-access check failed" >&2
    exit 1
  fi
  CLIPVAULT_REPO_ACCESS_PROOF="$PROOF_DIR/proof"
  export CLIPVAULT_REPO_ACCESS_PROOF
fi
unset REPO_ACCESS_TOKEN

# Pass by name only (`-e VAR`) so values never appear in the docker command line.
declare -a ENVS=()
for var in CLIPVAULT_CI_QUICK CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS CLIPVAULT_FUZZ_SECONDS \
  CLIPVAULT_UPGRADE_FROM CLIPVAULT_REPO_ACCESS_PROOF; do
  if [[ -n "${!var:-}" ]]; then
    ENVS+=(-e "$var")
  fi
done

TTY=()
if [[ -t 0 && -t 1 ]]; then
  TTY=(-it)
fi

# Not exec: the EXIT trap must still remove the proof directory afterwards.
rc=0
docker run --rm "${TTY[@]}" --privileged \
  "${MOUNTS[@]}" "${ENVS[@]}" \
  -w "$ROOT" \
  "$IMAGE" "$@" || rc=$?
exit "$rc"
