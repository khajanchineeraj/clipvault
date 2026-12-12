# Debian packaging (maintainer steps)

This repository contains a Debian source package under `debian/` for
**clipvault** (`0.3.11-1`, `UNRELEASED` until upload). CI builds it in
Debian unstable and runs lintian. The informal `scripts/build_deb.sh`
path remains for GitHub Release assets only — do not mix the two.

Replace these fields before sending mail or uploading:

| Field | Meaning |
|-------|---------|
| `<EMAIL>` | Your Debian-facing address in `docs/debian/ITP.txt` and `RFS.txt` |
| `neeraj.khajanchi@example.com` | Temporary address in `debian/control`, `copyright`, and `changelog` (must be RFC-valid for lintian; replace with your real address) |
| `#ITP_NUMBER` | Bug number returned when the ITP is filed (also in `debian/changelog`) |

Do not leave `example.com` or `#ITP_NUMBER` in place for a mentors/ftp upload.

## Prerequisites

1. Upstream GitHub repository should be **public** (uscan, Vcs-Browser, and
   mentors reviewers need to fetch sources and the Homepage).
2. AppStream screenshot URLs in
   `data/io.github.khajanchineeraj.ClipVault.metainfo.xml` must be reachable
   without authentication.
3. A Debian account / mentors.debian.net login and a GPG key registered for
   uploads.

## 1. File the ITP

**Option A — reportbug (recommended on a Debian machine):**

```bash
reportbug wnpp
# Select "ITP", package name clipvault, paste the description from
# docs/debian/ITP.txt
```

**Option B — email:**

```bash
# Edit docs/debian/ITP.txt (set From/EMAIL), then:
sendmail -t < docs/debian/ITP.txt
# or use your MUA to send the same headers/body to submit@bugs.debian.org
```

Record the bug number as `#ITP_NUMBER`. Update:

- `debian/changelog` (`Closes: #ITP_NUMBER`)
- `docs/debian/RFS.txt`

## 2. Build source artifacts locally

On Debian unstable (or a sid chroot/container):

```bash
sudo apt-get update
sudo apt-get install -y build-essential debhelper dh-python \
  pybuild-plugin-pyproject python3-setuptools python3-all \
  devscripts lintian git

VERSION=$(dpkg-parsechangelog -S Version | cut -d- -f1)   # 0.3.11
ORIG="../clipvault_${VERSION}.orig.tar.gz"
# Create the original tarball once per upstream version. Reuse it for later
# Debian revisions (e.g. 0.3.11-2); regenerating from a newer HEAD breaks mentors.
if [[ ! -f "$ORIG" ]]; then
  git archive --format=tar.gz --prefix="clipvault-${VERSION}/" -o "$ORIG" HEAD
else
  echo "Reusing existing $ORIG (same upstream $VERSION)"
fi

dpkg-buildpackage -us -uc
lintian -EvIL +pedantic ../clipvault_*.changes

# Source-only build produces the *_source.changes file mentors expects.
# First upload of this upstream: include the .orig.tar.gz (-sa).
# Subsequent Debian revisions of the same upstream: use -sd instead of -sa.
dpkg-buildpackage -S -us -uc -sa
# dpkg-buildpackage -S -us -uc -sd
```

Fix any errors/warnings (or add justified `debian/clipvault.lintian-overrides`).

## 3. Upload to mentors.debian.net

1. Create an account at https://mentors.debian.net/
2. Sign the source package (replace key id):

   ```bash
   # Full Debian version including revision (e.g. 0.3.11-1), not upstream-only.
   DEB_VER=$(dpkg-parsechangelog -S Version)
   debsign -kYOURKEYID "../clipvault_${DEB_VER}_source.changes"
   ```

3. Upload:

   ```bash
   DEB_VER=$(dpkg-parsechangelog -S Version)
   dput mentors "../clipvault_${DEB_VER}_source.changes"
   ```

4. Confirm the package page appears under your mentors account.

## 4. File the RFS

Edit `docs/debian/RFS.txt` (EMAIL, ITP number, mentors URLs). Send to
`submit@bugs.debian.org` (package `sponsorship-requests`), or use
`reportbug sponsorship-requests`.

## 5. Respond to the sponsor

- Address lintian / review comments promptly in git, rebuild, re-upload to
  mentors, and reply on the RFS bug with the new `.changes` URL.
- When sponsored and accepted, change `debian/changelog` distribution from
  `UNRELEASED` to `unstable` for subsequent uploads (sponsor may do the
  first upload).

## CI

GitHub Actions job **Debian packaging** (`.github/workflows/ci.yml`) builds
in `debian:sid`, runs `lintian -EvIL +pedantic`, and runs autopkgtest when
possible. It is separate from `scripts/build_deb.sh`.

## Drafts

- ITP: [`docs/debian/ITP.txt`](debian/ITP.txt)
- RFS: [`docs/debian/RFS.txt`](debian/RFS.txt)
