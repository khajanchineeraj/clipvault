#!/usr/bin/env bash
# Container entrypoint for the local CI runner (see docker/ci/Dockerfile).
# Runs as root only to wire up the host Docker socket and a system D-Bus,
# then drops to the unprivileged "ci" user for the actual test run.
set -euo pipefail

# Nested `docker run` steps (installed-.deb matrix, debian-sid, network
# isolation) talk to the host daemon through the mounted socket.
if [[ -S /var/run/docker.sock ]]; then
  sock_gid="$(stat -c %g /var/run/docker.sock)"
  if ! getent group "$sock_gid" >/dev/null; then
    groupadd -g "$sock_gid" dockerhost
  fi
  usermod -aG "$(getent group "$sock_gid" | cut -d: -f1)" ci
else
  echo "ERROR: /var/run/docker.sock not mounted (nested Docker steps need it)" >&2
  exit 1
fi

# The GNOME Wayland smoke registers a fake org.freedesktop.login1 on the
# system bus; containers have no system bus by default.
mkdir -p /run/dbus
dbus-daemon --system --fork

if [[ "$#" -eq 0 ]]; then
  set -- ./scripts/ci_local.sh
fi
# Numeric ids: the image may reuse a host GID whose group is not named "ci".
exec setpriv --reuid="$(id -u ci)" --regid="$(id -g ci)" --init-groups \
  env HOME=/home/ci USER=ci LOGNAME=ci PATH="$PATH" "$@"
