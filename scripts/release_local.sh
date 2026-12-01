#!/usr/bin/env bash
# Local release: require ci_local green on HEAD, build assets, checksums,
# optional cosign, then gh release create + upload. Does not use GHA Release.
#
# Usage:
#   ./scripts/release_local.sh 0.2.7
#   ./scripts/release_local.sh 0.2.7 --skip-ci   # dangerous; only if already green
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VERSION="${1:-}"
SKIP_CI=0
shift || true
for arg in "$@"; do
  case "$arg" in
    --skip-ci) SKIP_CI=1 ;;
    *) echo "Unknown arg: $arg"; exit 2 ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  echo "Usage: $0 <version> [--skip-ci]"
  exit 2
fi

TAG="v${VERSION}"
HEAD_SHA="$(git rev-parse HEAD)"
echo "Releasing $TAG from $HEAD_SHA"

# Version consistency
PY_VER="$(python3 -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")"
if [[ "$PY_VER" != "$VERSION" ]]; then
  echo "ERROR: pyproject.toml version=$PY_VER != $VERSION"
  exit 1
fi

echo "=== User-facing version sync ==="
python3 "$ROOT/scripts/check_version_sync.py" --version "$VERSION"

if [[ "$SKIP_CI" -ne 1 ]]; then
  echo "=== Running local CI (required) ==="
  ./scripts/ci_local.sh
  # Ensure we are still on the same commit
  if [[ "$(git rev-parse HEAD)" != "$HEAD_SHA" ]]; then
    echo "ERROR: HEAD moved during CI"
    exit 1
  fi
else
  echo "WARNING: --skip-ci set; trusting caller that ci_local was green on $HEAD_SHA"
fi

MARKER=".ci_local_green_${HEAD_SHA}"
date -u +"%Y-%m-%dT%H:%M:%SZ local CI green" >"$MARKER"

# Preserve ci_local reports across dist/ wipe (build_deb recreates dist/).
# Only keep reports whose embedded commit already matches HEAD_SHA — never
# re-stamp a mismatched leftover from another run / --skip-ci checkout.
REPORT_STAGE="$(mktemp -d /tmp/clipvault-ci-reports.XXXXXX)"
cleanup_report_stage() { rm -rf "$REPORT_STAGE"; }
trap cleanup_report_stage EXIT
report_embedded_sha() {
  local f="$1"
  case "$f" in
    *.md)
      sed -n 's/^- \*\*Commit:\*\* `\([^`]*\)`.*/\1/p' "$f" | head -1
      ;;
    *.xml)
      # write_ci_report sets <testsuite ... commit="...">
      sed -n 's/.*[[:space:]]commit="\([^"]*\)".*/\1/p' "$f" | head -1
      ;;
    *)
      echo ""
      ;;
  esac
}
for f in ci-report.md ci-report.junit.xml; do
  if [[ -f "dist/$f" ]]; then
    embedded="$(report_embedded_sha "dist/$f")"
    if [[ -n "$embedded" && "$embedded" == "$HEAD_SHA" ]]; then
      cp -a "dist/$f" "$REPORT_STAGE/$f"
      printf '%s\n' "$HEAD_SHA" >"$REPORT_STAGE/${f}.sha"
    else
      echo "WARNING: omitting dist/$f (embedded commit '${embedded:-none}' != $HEAD_SHA)"
    fi
  fi
done

echo "=== Build release assets ==="
rm -rf dist
mkdir -p dist
./scripts/build_deb.sh
# Restore reports from this same HEAD (if CI produced them).
for f in ci-report.md ci-report.junit.xml; do
  if [[ -f "$REPORT_STAGE/$f" && -f "$REPORT_STAGE/${f}.sha" ]]; then
    if [[ "$(cat "$REPORT_STAGE/${f}.sha")" == "$HEAD_SHA" ]]; then
      cp -a "$REPORT_STAGE/$f" "dist/$f"
    fi
  fi
done
DEB="$(ls -1 dist/clipvault_*_all.deb | head -1)"
test -f "$DEB"
# Normalize name
DEB_OUT="dist/clipvault_${VERSION}_all.deb"
if [[ "$DEB" != "$DEB_OUT" ]]; then
  cp -f "$DEB" "$DEB_OUT"
fi

# Flatpak / snap optional
FLATPAK_OUT=""
SNAP_OUT=""
if command -v flatpak-builder >/dev/null 2>&1; then
  echo "Building flatpak…"
  flatpak-builder --user --force-clean --repo=dist/flatpak-repo \
    /tmp/clipvault-rel-flatpak packaging/flatpak/io.github.khajanchineeraj.ClipVault.yml
  flatpak build-bundle dist/flatpak-repo \
    "dist/clipvault_${VERSION}_x86_64.flatpak" io.github.khajanchineeraj.ClipVault
  FLATPAK_OUT="dist/clipvault_${VERSION}_x86_64.flatpak"
else
  echo "NOTE: flatpak-builder missing — releasing without .flatpak"
fi
if command -v snapcraft >/dev/null 2>&1; then
  echo "Building snap…"
  snapcraft pack
  SNAP_FILE="$(ls -1 clipvault_*.snap 2>/dev/null | head -1 || true)"
  if [[ -n "$SNAP_FILE" ]]; then
    SNAP_OUT="dist/clipvault_${VERSION}_amd64.snap"
    cp -f "$SNAP_FILE" "$SNAP_OUT"
  fi
else
  echo "NOTE: snapcraft missing — releasing without .snap"
fi

echo "=== SHA256SUMS ==="
(
  cd dist
  rm -f SHA256SUMS
  files=( "clipvault_${VERSION}_all.deb" )
  [[ -f "clipvault_${VERSION}_x86_64.flatpak" ]] && files+=( "clipvault_${VERSION}_x86_64.flatpak" )
  [[ -f "clipvault_${VERSION}_amd64.snap" ]] && files+=( "clipvault_${VERSION}_amd64.snap" )
  # CI summary from ci_local (markdown + JUnit), when present
  [[ -f "ci-report.md" ]] && files+=( "ci-report.md" )
  [[ -f "ci-report.junit.xml" ]] && files+=( "ci-report.junit.xml" )
  sha256sum "${files[@]}" | sort -k2 > SHA256SUMS
  # Ensure .deb is always present
  test -s SHA256SUMS
  grep -q "clipvault_${VERSION}_all.deb" SHA256SUMS
  cat SHA256SUMS
)

SIGN_OK=0
if [[ -n "${GITHUB_ACTIONS:-}" ]] && command -v cosign >/dev/null 2>&1; then
  echo "=== Cosign keyless sign-blob (OIDC in GITHUB_ACTIONS) ==="
  set +e
  (
    cd dist
    for f in SHA256SUMS clipvault_${VERSION}_all.deb \
      clipvault_${VERSION}_x86_64.flatpak clipvault_${VERSION}_amd64.snap; do
      [[ -f "$f" ]] || continue
      cosign sign-blob --yes --bundle "${f}.sigstore" "$f"
    done
  )
  sc=$?
  set -e
  if [[ "$sc" -eq 0 ]]; then
    SIGN_OK=1
    echo "Cosign signing OK"
  else
    echo "NOTE: cosign keyless signing failed; continuing without sigstore bundles"
  fi
else
  echo "NOTE: skipping cosign (needs GITHUB_ACTIONS OIDC for keyless; not available on this VM)"
fi

NOTES="$(mktemp)"
python3 scripts/changelog_excerpt.py "$VERSION" >"$NOTES"
{
  echo ""
  echo "### Assets"
  echo ""
  echo "- \`clipvault_${VERSION}_all.deb\` (reproducible)"
  [[ -f "dist/clipvault_${VERSION}_x86_64.flatpak" ]] && echo "- \`clipvault_${VERSION}_x86_64.flatpak\`"
  [[ -f "dist/clipvault_${VERSION}_amd64.snap" ]] && echo "- \`clipvault_${VERSION}_amd64.snap\`"
  echo "- \`SHA256SUMS\`"
  [[ -f "dist/ci-report.md" ]] && echo "- \`ci-report.md\` (local CI summary)"
  [[ -f "dist/ci-report.junit.xml" ]] && echo "- \`ci-report.junit.xml\`"
  if [[ "$SIGN_OK" -eq 1 ]]; then
    echo "- keyless Sigstore \`*.sigstore\`"
  else
    echo "- Sigstore signatures not attached (local release without OIDC)"
  fi
  echo ""
  echo "### Verify"
  echo ""
  echo '```'
  cat dist/SHA256SUMS
  echo '```'
  echo ""
  echo "Published via \`scripts/release_local.sh\` on \`$HEAD_SHA\` (local CI green)."
} >>"$NOTES"

# Tag if missing
if git rev-parse "$TAG" >/dev/null 2>&1; then
  EXISTING="$(git rev-parse "$TAG")"
  if [[ "$EXISTING" != "$HEAD_SHA" ]]; then
    echo "ERROR: tag $TAG exists at $EXISTING != $HEAD_SHA"
    exit 1
  fi
  echo "Tag $TAG already points at HEAD"
else
  git tag -a "$TAG" -m "ClipVault $VERSION"
fi

echo "=== Push tag (github) ==="
# Tags only — never push commits or branch tips to main (protected ruleset).
# release_local must not update refs/heads/*; only refs/tags/$TAG.
if git symbolic-ref -q HEAD >/dev/null 2>&1; then
  cur_branch="$(git symbolic-ref --short HEAD)"
  if [[ "$cur_branch" == "main" || "$cur_branch" == "master" ]]; then
    echo "NOTE: on $cur_branch; will push tag only (not commits/branches)"
  fi
fi
# Refuse accidental branch pushes if someone edits this script carelessly:
assert_tag_only_ref() {
  local ref="$1"
  case "$ref" in
    refs/tags/*) ;;
    *)
      echo "ERROR: refusing to push non-tag ref '$ref' (main is protected; tags only)" >&2
      exit 1
      ;;
  esac
}
assert_tag_only_ref "refs/tags/$TAG"
if git remote | grep -qx github; then
  git push github "refs/tags/$TAG"
else
  git push origin "refs/tags/$TAG"
fi

echo "=== Create GitHub Release ==="
ASSETS=(dist/clipvault_${VERSION}_all.deb dist/SHA256SUMS)
[[ -f "dist/clipvault_${VERSION}_x86_64.flatpak" ]] && ASSETS+=("dist/clipvault_${VERSION}_x86_64.flatpak")
[[ -f "dist/clipvault_${VERSION}_amd64.snap" ]] && ASSETS+=("dist/clipvault_${VERSION}_amd64.snap")
[[ -f "dist/ci-report.md" ]] && ASSETS+=("dist/ci-report.md")
[[ -f "dist/ci-report.junit.xml" ]] && ASSETS+=("dist/ci-report.junit.xml")
if [[ "$SIGN_OK" -eq 1 ]]; then
  ASSETS+=(dist/*.sigstore)
fi

if gh release view "$TAG" -R khajanchineeraj/clipvault >/dev/null 2>&1; then
  echo "Release $TAG exists; uploading assets"
  gh release upload "$TAG" "${ASSETS[@]}" -R khajanchineeraj/clipvault --clobber
else
  gh release create "$TAG" "${ASSETS[@]}" \
    -R khajanchineeraj/clipvault \
    --title "ClipVault $VERSION" \
    --notes-file "$NOTES"
fi

rm -f "$NOTES"
echo "RELEASE OK: https://github.com/khajanchineeraj/clipvault/releases/tag/$TAG"
