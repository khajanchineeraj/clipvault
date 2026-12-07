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

# Separate credentials:
#   - policy token → ci_local / check_repo_access only
#   - publish token → gh release commands only
# Do not leave either exported during version sync / packaging children.
REPO_ACCESS_TOKEN_FOR_CHECK="${CLIPVAULT_REPO_ACCESS_TOKEN:-${GITHUB_TOKEN:-${GH_TOKEN:-}}}"
PUBLISH_TOKEN="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
unset CLIPVAULT_REPO_ACCESS_TOKEN GITHUB_TOKEN GH_TOKEN || true

gh_publish() {
  # Authenticate publication without re-exporting tokens into packaging.
  if [[ -n "${PUBLISH_TOKEN:-}" ]]; then
    env GH_TOKEN="$PUBLISH_TOKEN" GITHUB_TOKEN="$PUBLISH_TOKEN" gh "$@"
  else
    gh "$@"
  fi
}

# Evidence must match the packaged source tree. Any tracked change fails.
# Untracked files outside known CI/build artifact paths also fail.
assert_clean_tree() {
  local line status path
  local bad=0
  while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    status="${line:0:2}"
    path="${line:3}"
    if [[ "$status" != "??" ]]; then
      echo "ERROR: tracked change present (reports would not match packaged source): $line" >&2
      bad=1
      continue
    fi
    case "$path" in
      dist|dist/*|.coverage|.coverage.*|.ci_local_green_*|node_modules|node_modules/*|.ruff_cache|.ruff_cache/*|__pycache__|*/__pycache__/*|*.pyc|*.egg-info|*.egg-info/*) ;;
      *)
        echo "ERROR: untracked path may enter the package: $line" >&2
        bad=1
        ;;
    esac
  done < <(git status --porcelain --untracked-files=all)
  if [[ "$bad" -ne 0 ]]; then
    exit 1
  fi
}
assert_clean_tree

# Version consistency
PY_VER="$(python3 -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")"
if [[ "$PY_VER" != "$VERSION" ]]; then
  echo "ERROR: pyproject.toml version=$PY_VER != $VERSION"
  exit 1
fi

echo "=== User-facing version sync ==="
python3 "$ROOT/scripts/check_version_sync.py" --version "$VERSION"

# Stage CI reports OUTSIDE dist/ before any wipe. Never clear prior reports on
# --skip-ci; require a matched PASS md+junit pair (same run_id + HEAD SHA).
REPORT_STAGE="$(mktemp -d /tmp/clipvault-ci-reports.XXXXXX)"
cleanup_report_stage() { rm -rf "$REPORT_STAGE"; }
trap cleanup_report_stage EXIT
report_field() {
  # report_field <file> <commit|run_id|result>
  local f="$1" field="$2"
  if [[ "$f" == *.md ]]; then
    case "$field" in
      commit) sed -n 's/^- \*\*Commit:\*\* `\([^`]*\)`.*/\1/p' "$f" | head -1 ;;
      run_id) sed -n 's/^- \*\*Run ID:\*\* `\([^`]*\)`.*/\1/p' "$f" | head -1 ;;
      result) sed -n 's/^- \*\*Result:\*\* `\([^`]*\)`.*/\1/p' "$f" | head -1 ;;
      tree) sed -n 's/^- \*\*Tree:\*\* `\([^`]*\)`.*/\1/p' "$f" | head -1 ;;
      *) echo "" ;;
    esac
  elif [[ "$f" == *.xml ]]; then
    case "$field" in
      commit) sed -n 's/.*[[:space:]]commit="\([^"]*\)".*/\1/p' "$f" | head -1 ;;
      run_id) sed -n 's/.*[[:space:]]run_id="\([^"]*\)".*/\1/p' "$f" | head -1 ;;
      result) sed -n 's/.*[[:space:]]result="\([^"]*\)".*/\1/p' "$f" | head -1 ;;
      *) echo "" ;;
    esac
  else
    echo ""
  fi
}
require_mutmut_pass_in_report() {
  # Release evidence must be an explicit mutmut PASS row in this very report
  # (never SKIP, never inferred from other files), including on --skip-ci.
  local md="$1"
  if grep -Eq '^\| `mutmut` \| PASS \|' "$md"; then
    return 0
  fi
  echo "ERROR: CI report has no explicit mutmut PASS row; run the full ci_local.sh"
  return 1
}

stage_extra_ci_artifact() {
  # Publish a detail file only if this run's manifest lists it with the same
  # run id, commit and hash; anything else is left out.
  local src="$1" name="$2" run_id="$3"
  local manifest=dist/ci-artifacts.manifest
  [[ -f "$src" ]] || return 0
  if [[ ! -f "$manifest" ]] \
    || ! grep -qx "run_id=${run_id}" "$manifest" \
    || ! grep -qx "commit=${HEAD_SHA}" "$manifest"; then
    echo "NOTE: $name not staged (no manifest for run ${run_id})"
    return 0
  fi
  local want have
  want="$(awk -v f="$name" '$2 == f { print $1 }' "$manifest")"
  have="$(sha256sum "$src" | cut -d' ' -f1)"
  if [[ -z "$want" || "$want" != "$have" ]]; then
    echo "NOTE: $name not staged (not produced by run ${run_id})"
    return 0
  fi
  cp -a "$src" "$REPORT_STAGE/$name"
  echo "Staged $name"
}

stage_ci_report_pair() {
  local md="$1" xml="$2" require="$3"
  if [[ ! -f "$md" && ! -f "$xml" ]]; then
    if [[ "$require" -eq 1 ]]; then
      echo "ERROR: CI reports missing (expected $md and $xml for $HEAD_SHA)"
      return 1
    fi
    echo "NOTE: no CI reports present to stage"
    return 0
  fi
  if [[ ! -f "$md" || ! -f "$xml" ]]; then
    echo "ERROR: CI reports must be a matched md+junit pair (missing one of $md / $xml)"
    return 1
  fi
  local md_sha xml_sha md_run xml_run md_res xml_res
  md_sha="$(report_field "$md" commit)"
  xml_sha="$(report_field "$xml" commit)"
  md_run="$(report_field "$md" run_id)"
  xml_run="$(report_field "$xml" run_id)"
  md_res="$(report_field "$md" result)"
  xml_res="$(report_field "$xml" result)"
  if [[ "$md_sha" != "$HEAD_SHA" || "$xml_sha" != "$HEAD_SHA" ]]; then
    echo "ERROR: CI report commit mismatch (md=${md_sha:-none} xml=${xml_sha:-none} want $HEAD_SHA)"
    return 1
  fi
  if [[ -z "$md_run" || "$md_run" != "$xml_run" ]]; then
    echo "ERROR: CI report run_id mismatch (md=${md_run:-none} xml=${xml_run:-none})"
    return 1
  fi
  if [[ "$md_res" != "PASS" || "$xml_res" != "PASS" ]]; then
    echo "ERROR: CI reports must be Result=PASS (md=${md_res:-none} xml=${xml_res:-none})"
    return 1
  fi
  require_mutmut_pass_in_report "$md" || return 1
  # The report must describe exactly the tree being packaged.
  local md_tree head_tree
  md_tree="$(report_field "$md" tree)"
  head_tree="$(git rev-parse "${HEAD_SHA}^{tree}")"
  if [[ -z "$md_tree" || "$md_tree" != "$head_tree" ]]; then
    echo "ERROR: CI report Tree ${md_tree:-none} != packaged tree $head_tree; run full CI again"
    return 1
  fi
  # Local repo-access may be SKIP (live policy proof is the GHA check-run gate).
  cp -a "$md" "$REPORT_STAGE/ci-report.md"
  cp -a "$xml" "$REPORT_STAGE/ci-report.junit.xml"
  printf '%s\n' "$HEAD_SHA" >"$REPORT_STAGE/ci-report.md.sha"
  printf '%s\n' "$HEAD_SHA" >"$REPORT_STAGE/ci-report.junit.xml.sha"
  printf '%s\n' "$md_run" >"$REPORT_STAGE/run_id"
  # Stage coverage / unit / mutmut artifacts so they survive dist/ wipe.
  local extra
  for extra in unit-tests.junit.xml coverage.xml coverage.txt mutmut-survivors.txt mutmut.stdout; do
    stage_extra_ci_artifact "dist/$extra" "$extra" "$md_run"
  done
  # Keep this run's manifest with its detail files, so a --skip-ci retry after
  # the dist/ wipe below can still prove (and stage) them.
  if [[ -f dist/ci-artifacts.manifest ]] \
    && grep -qx "run_id=${md_run}" dist/ci-artifacts.manifest \
    && grep -qx "commit=${HEAD_SHA}" dist/ci-artifacts.manifest; then
    cp -a dist/ci-artifacts.manifest "$REPORT_STAGE/ci-artifacts.manifest"
  fi
  echo "Staged CI report pair for $HEAD_SHA (run_id=$md_run, result=PASS, mutmut=PASS)"
  return 0
}

# Fail closed unless GitHub Actions check-run "repo access (live)" succeeded on
# this exact SHA. Query is paginated; newest matching run wins.
require_gha_repo_access_live() {
  echo "=== Require GitHub check-run: repo access (live) on $HEAD_SHA ==="
  if [[ -n "${PUBLISH_TOKEN:-}" ]]; then
    env GH_TOKEN="$PUBLISH_TOKEN" GITHUB_TOKEN="$PUBLISH_TOKEN" \
      python3 ./scripts/require_repo_access_check.py "$HEAD_SHA" \
        --annotate-md "$REPORT_STAGE/ci-report.md" \
        --annotate-junit "$REPORT_STAGE/ci-report.junit.xml"
  else
    python3 ./scripts/require_repo_access_check.py "$HEAD_SHA" \
      --annotate-md "$REPORT_STAGE/ci-report.md" \
      --annotate-junit "$REPORT_STAGE/ci-report.junit.xml"
  fi
}

if [[ "$SKIP_CI" -ne 1 ]]; then
  echo "=== Running local CI (required) ==="
  # Full suite including docker deb tests + mutmut. Never inherit quick mode
  # from the caller environment (CLIPVAULT_CI_QUICK=1 would skip mutmut).
  unset CLIPVAULT_CI_QUICK || true
  export CLIPVAULT_CI_QUICK=0
  # Live repo-access may SKIP locally; publication is gated on the GHA
  # check-run instead of a local owner PAT.
  if [[ -n "$REPO_ACCESS_TOKEN_FOR_CHECK" ]]; then
    env -u GITHUB_TOKEN -u GH_TOKEN \
      CLIPVAULT_CI_QUICK=0 \
      CLIPVAULT_REPO_ACCESS_TOKEN="$REPO_ACCESS_TOKEN_FOR_CHECK" \
      ./scripts/ci_local.sh
  else
    env CLIPVAULT_CI_QUICK=0 CLIPVAULT_CI_SKIP_LIVE_REPO_ACCESS=1 ./scripts/ci_local.sh
  fi
  if [[ "$(git rev-parse HEAD)" != "$HEAD_SHA" ]]; then
    echo "ERROR: HEAD moved during CI"
    exit 1
  fi
  assert_clean_tree
  stage_ci_report_pair "dist/ci-report.md" "dist/ci-report.junit.xml" 1
else
  echo "WARNING: --skip-ci set; requiring existing matched PASS CI reports for $HEAD_SHA"
  assert_clean_tree
  # Do not clear prior reports; require evidence already on disk for this HEAD.
  # Reject reused reports where mutmut was SKIP.
  stage_ci_report_pair "dist/ci-report.md" "dist/ci-report.junit.xml" 1
fi

require_gha_repo_access_live

MARKER=".ci_local_green_${HEAD_SHA}"
date -u +"%Y-%m-%dT%H:%M:%SZ local CI green" >"$MARKER"

echo "=== Build release assets ==="
# Reports already copied to REPORT_STAGE — safe to wipe dist/ for package build.
rm -rf dist
mkdir -p dist
# Restore the matched pair BEFORE build_deb so a failed build still leaves
# reports in dist/ for a --skip-ci retry (build_deb only removes its pkg dir).
if [[ ! -f "$REPORT_STAGE/ci-report.md" || ! -f "$REPORT_STAGE/ci-report.junit.xml" ]]; then
  echo "ERROR: staged CI report pair missing after dist wipe"
  exit 1
fi
if [[ "$(cat "$REPORT_STAGE/ci-report.md.sha")" != "$HEAD_SHA" \
   || "$(cat "$REPORT_STAGE/ci-report.junit.xml.sha")" != "$HEAD_SHA" ]]; then
  echo "ERROR: staged CI report SHA stamp mismatch"
  exit 1
fi
cp -a "$REPORT_STAGE/ci-report.md" "dist/ci-report.md"
cp -a "$REPORT_STAGE/ci-report.junit.xml" "dist/ci-report.junit.xml"
for extra in unit-tests.junit.xml coverage.xml coverage.txt mutmut-survivors.txt mutmut.stdout \
  ci-artifacts.manifest; do
  if [[ -f "$REPORT_STAGE/$extra" ]]; then
    cp -a "$REPORT_STAGE/$extra" "dist/$extra"
  fi
done
assert_clean_tree
./scripts/build_deb.sh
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
  [[ -f "unit-tests.junit.xml" ]] && files+=( "unit-tests.junit.xml" )
  [[ -f "coverage.xml" ]] && files+=( "coverage.xml" )
  [[ -f "coverage.txt" ]] && files+=( "coverage.txt" )
  [[ -f "mutmut-survivors.txt" ]] && files+=( "mutmut-survivors.txt" )
  [[ -f "mutmut.stdout" ]] && files+=( "mutmut.stdout" )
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

# Tag if missing (compare peeled commit SHA for annotated tags)
if git rev-parse "$TAG" >/dev/null 2>&1; then
  EXISTING="$(git rev-parse "$TAG^{commit}")"
  if [[ "$EXISTING" != "$HEAD_SHA" ]]; then
    echo "ERROR: tag $TAG points at $EXISTING != $HEAD_SHA"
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
[[ -f "dist/unit-tests.junit.xml" ]] && ASSETS+=("dist/unit-tests.junit.xml")
[[ -f "dist/coverage.xml" ]] && ASSETS+=("dist/coverage.xml")
[[ -f "dist/coverage.txt" ]] && ASSETS+=("dist/coverage.txt")
[[ -f "dist/mutmut-survivors.txt" ]] && ASSETS+=("dist/mutmut-survivors.txt")
[[ -f "dist/mutmut.stdout" ]] && ASSETS+=("dist/mutmut.stdout")
if [[ "$SIGN_OK" -eq 1 ]]; then
  ASSETS+=(dist/*.sigstore)
fi

# Require the matched CI report pair in the upload set.
if [[ ! -f dist/ci-report.md || ! -f dist/ci-report.junit.xml ]]; then
  echo "ERROR: refusing release without matched CI report pair in dist/"
  exit 1
fi

stale_asset_proven() {
  # True when this run's finished manifest does not list $1. Absence only
  # counts in a manifest that reached its "complete=1" line. It is read once,
  # from the private copy staged with this run's reports: a CI run starting in
  # this checkout cannot change or remove it between the checks, and a failed
  # read is never taken as proof.
  local name="$1" manifest run_id
  run_id="$(cat "$REPORT_STAGE/run_id" 2>/dev/null)" || return 1
  manifest="$(cat "$REPORT_STAGE/ci-artifacts.manifest" 2>/dev/null)" || return 1
  [[ -n "$run_id" ]] || return 1
  grep -qx "run_id=${run_id}" <<<"$manifest" || return 1
  grep -qx "commit=${HEAD_SHA}" <<<"$manifest" || return 1
  grep -qx "complete=1" <<<"$manifest" || return 1
  ! awk -v f="$name" '$2 == f { found = 1 } END { exit !found }' <<<"$manifest"
}

if gh_publish release view "$TAG" -R khajanchineeraj/clipvault >/dev/null 2>&1; then
  echo "Release $TAG exists; refreshing notes and uploading assets"
  # Hard-fail if asset inventory cannot be listed (do not treat failure as empty).
  ASSET_LIST_JSON="$(
    gh_publish release view "$TAG" -R khajanchineeraj/clipvault --json assets
  )"
  mapfile -t EXISTING_ASSETS < <(
    python3 -c 'import json,sys; print("\n".join(a["name"] for a in json.load(sys.stdin).get("assets") or []))' \
      <<<"$ASSET_LIST_JSON"
  )
  for stale in ci-report.md ci-report.junit.xml unit-tests.junit.xml \
    coverage.xml coverage.txt mutmut-survivors.txt mutmut.stdout; do
    want=0
    for a in "${ASSETS[@]}"; do
      if [[ "$(basename "$a")" == "$stale" ]]; then
        want=1
        break
      fi
    done
    if [[ "$want" -eq 0 ]]; then
      # Delete only what this run's validated manifest proves it did not
      # produce. Missing local proof (no manifest, or a listed file that was
      # not staged) is never a reason to remove a published asset.
      if ! stale_asset_proven "$stale"; then
        echo "Keeping published $stale (no local proof that this run dropped it)"
        continue
      fi
      for existing in "${EXISTING_ASSETS[@]:-}"; do
        if [[ "$existing" == "$stale" ]]; then
          echo "Removing stale release asset $stale (not in this run)"
          gh_publish release delete-asset "$TAG" "$stale" -R khajanchineeraj/clipvault --yes
          break
        fi
      done
    fi
  done
  # Upload assets before refreshing notes that embed SHA256SUMS. GitHub has no
  # single atomic notes+assets transaction; this order avoids published notes
  # describing checksums that are not yet downloadable. A crash mid-upload can
  # still leave a mixed set — retry the release script rather than deleting.
  gh_publish release upload "$TAG" "${ASSETS[@]}" -R khajanchineeraj/clipvault --clobber
  gh_publish release edit "$TAG" -R khajanchineeraj/clipvault --notes-file "$NOTES"
else
  # create bundles notes + assets in one API call (best-effort atomic publish).
  gh_publish release create "$TAG" "${ASSETS[@]}" \
    -R khajanchineeraj/clipvault \
    --title "ClipVault $VERSION" \
    --notes-file "$NOTES"
fi

rm -f "$NOTES"
echo "RELEASE OK: https://github.com/khajanchineeraj/clipvault/releases/tag/$TAG"
