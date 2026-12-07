# Local CI runner image for scripts/ci_local.sh (dev/CI only — never shipped).
# Gives every host the same toolchain without installing packages on the host.
# Build + run through ./scripts/ci_docker.sh (context = repo root).
#
# The app itself stays offline; this image only exists to run the test matrix.

# ubuntu:24.04 pinned by digest (Scorecard Pinned-Dependencies).
FROM ubuntu@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391

ARG CI_UID=1000
ARG CI_GID=1000

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

# Same system packages as .github/workflows/test-suite.yml, plus what the
# GNOME Wayland smoke, GUI clicks, .deb build and nested Docker steps need:
# GTK3 + AppIndicator (tray helper), curl (osv-scanner fetch), imagemagick
# (icon contrast), wamerican (secrets dictionary path).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates git sudo \
      python3 python3-venv python3-pip python3-dev build-essential \
      python3-gi python3-gi-cairo \
      python3-cryptography python3-secretstorage python3-argon2 python3-yaml \
      gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-gdkpixbuf-2.0 \
      gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 gir1.2-secret-1 \
      libgirepository1.0-dev \
      adwaita-icon-theme librsvg2-common \
      appstream desktop-file-utils \
      xvfb x11-utils xdotool dbus dbus-x11 gnome-keyring xclip \
      sway wl-clipboard \
      gnome-shell libgtk-3-bin libglib2.0-bin libnotify-bin systemd \
      strace util-linux curl imagemagick wamerican \
      debhelper dh-python pybuild-plugin-pyproject python3-all python3-setuptools \
      dpkg-dev fakeroot \
      docker.io \
      nodejs npm \
 && rm -rf /var/lib/apt/lists/*

# Image ships a uid-1000 "ubuntu" user; replace it with one matching the host
# so files written to the bind-mounted repo keep the caller's ownership.
# The host GID may already exist in the base image (e.g. 20 on macOS hosts);
# reuse that group instead of failing the build. The group may then not be
# named "ci", so everything below refers to it by number.
RUN userdel -r ubuntu 2>/dev/null || true \
 && { getent group "${CI_GID}" >/dev/null || groupadd -g "${CI_GID}" ci; } \
 && useradd -m -u "${CI_UID}" -g "${CI_GID}" -s /bin/bash ci \
 && echo 'ci ALL=(ALL) NOPASSWD:ALL' >/etc/sudoers.d/ci \
 && chmod 0440 /etc/sudoers.d/ci

# Python tooling in a venv (Ubuntu's system pip is externally managed).
# --system-site-packages keeps the apt PyGObject / cryptography bindings.
RUN python3 -m venv --system-site-packages /opt/ci-venv \
 && chown -R "${CI_UID}:${CI_GID}" /opt/ci-venv
ENV PATH=/opt/ci-venv/bin:$PATH

# Build context is the repo root, filtered by Dockerfile.dockerignore.
COPY --chown=${CI_UID}:${CI_GID} requirements.txt requirements-dev.txt /opt/ci-req/
USER ci
RUN python3 -m pip install -q --upgrade pip \
 && python3 -m pip install -q ruff bandit coverage 'mutmut>=2.4,<3' \
      -r /opt/ci-req/requirements-dev.txt
USER root

COPY docker/ci/entrypoint.sh /usr/local/bin/clipvault-ci-entrypoint
RUN chmod 0755 /usr/local/bin/clipvault-ci-entrypoint
ENTRYPOINT ["/usr/local/bin/clipvault-ci-entrypoint"]
