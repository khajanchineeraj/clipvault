#!/bin/bash
# Prepare and publish a ClipVault release tag.
# Does NOT push to remotes unless you pass --push.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

usage() {
  cat <<'EOF'
Usage: ./scripts/release.sh <version> [--push]

See also: docs/RELEASING.md

Steps this script runs locally:
  1. Verify working tree is clean (except optional untracked)
  2. Ensure version strings match in pyproject.toml, clipvault/__init__.py,
     scripts/build_deb.sh, and CHANGELOG.md
  3. Run ruff, bandit, and unit tests
  4. Build the .deb via ./scripts/build_deb.sh
  5. Create annotated tag v<version> pointing at HEAD
  6. With --push: git push origin main && git push origin v<version>

Manual / first-time GitHub publish (from a clean main):
  git remote add github https://github.com/khajanchineeraj/clipvault.git
  git push -u github main
  git tag -a v0.1.0 -m "ClipVault 0.1.0"
  git push github v0.1.0
  # Release workflow builds the .deb and uploads it to the GitHub Release.
EOF
}

PUSH=0
VERSION=""
for arg in "$@"; do
  case "$arg" in
    --push) PUSH=1 ;;
    -h|--help) usage; exit 0 ;;
    *)
      if [[ -z "$VERSION" ]]; then VERSION="$arg"; else echo "Unexpected: $arg" >&2; exit 1; fi
      ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  usage
  exit 1
fi
VERSION="${VERSION#v}"
TAG="v${VERSION}"

echo "==> Checking version consistency for ${VERSION}"
grep -q "version = \"${VERSION}\"" pyproject.toml
grep -q "__version__ = \"${VERSION}\"" clipvault/__init__.py
# build_deb.sh reads version from pyproject.toml at build time
DEB_VER="$(python3 -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")"
test "$DEB_VER" = "$VERSION"
grep -qE "^## \[?${VERSION}\]?" CHANGELOG.md

if [[ -n "$(git status --porcelain)" ]]; then
  echo "Working tree not clean. Commit or stash first." >&2
  git status --short
  exit 1
fi

echo "==> Lint and tests"
export PATH="${HOME}/.local/bin:${PATH}"
ruff check clipvault tests scripts
bandit -r clipvault -ll
python3 -m unittest discover tests

echo "==> Build .deb"
./scripts/build_deb.sh
test -f "dist/clipvault_${VERSION}_all.deb"

if git rev-parse "$TAG" >/dev/null 2>&1; then
  echo "Tag ${TAG} already exists." >&2
  exit 1
fi

echo "==> Creating annotated tag ${TAG}"
git tag -a "$TAG" -m "ClipVault ${VERSION}"

echo "Tag ${TAG} created locally."
echo "Built: dist/clipvault_${VERSION}_all.deb (gitignored — uploaded by CI on tag push)"

if ((PUSH)); then
  echo "==> Pushing main and ${TAG}"
  git push origin main
  git push origin "$TAG"
else
  cat <<EOF

Next (when ready to publish to GitHub):
  git remote add github https://github.com/khajanchineeraj/clipvault.git   # once
  git push -u github main
  git push github ${TAG}
EOF
fi
