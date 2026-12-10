#!/usr/bin/env bash
# GitHub runner workaround (actions/runner-images#15501): on some Ubuntu 26.04
# runners with image 20261207.23.1, /etc/apt/sources.list.d/ubuntu.sources is
# written empty, so apt sees no Ubuntu archive and every install fails.
# If the file is missing or empty, write the standard deb822 sources (the same
# mirror list good runners use). Otherwise do nothing. Run before apt-get update.
set -euo pipefail

SOURCES=/etc/apt/sources.list.d/ubuntu.sources

# shellcheck source=/dev/null
. /etc/os-release
if [[ "${ID:-}" != "ubuntu" ]]; then
  echo "ci_apt_sources: not Ubuntu (${ID:-unknown}); nothing to do"
  exit 0
fi
if [[ -s "$SOURCES" ]]; then
  echo "ci_apt_sources: $SOURCES present ($(wc -c <"$SOURCES") bytes); nothing to do"
  exit 0
fi
# Only files apt reads count (sources.list, *.list, *.sources); a .bak or
# .save copy with an archive URI must not stop the repair.
mapfile -t ACTIVE < <(find /etc/apt/sources.list /etc/apt/sources.list.d \
  -maxdepth 1 -type f \( -name sources.list -o -name '*.list' -o -name '*.sources' \) 2>/dev/null)
if ((${#ACTIVE[@]})) && grep -qsE '^[^#]*(archive|ports)\.ubuntu\.com' "${ACTIVE[@]}"; then
  echo "ci_apt_sources: Ubuntu archive configured elsewhere; nothing to do"
  exit 0
fi

CODENAME="${VERSION_CODENAME:?VERSION_CODENAME missing from /etc/os-release}"
MIRROR="http://azure.archive.ubuntu.com/ubuntu"
if [[ -s /etc/apt/apt-mirrors.txt ]]; then
  MIRROR="mirror+file:/etc/apt/apt-mirrors.txt"
fi
echo "::warning::$SOURCES was empty (actions/runner-images#15501); writing Ubuntu sources for $CODENAME"
sudo tee "$SOURCES" >/dev/null <<EOF
Types: deb
URIs: ${MIRROR}
Suites: ${CODENAME} ${CODENAME}-updates ${CODENAME}-backports
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Types: deb
URIs: http://security.ubuntu.com/ubuntu
Suites: ${CODENAME}-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
EOF
