#!/usr/bin/env python3
"""Assert GitHub repository access policy (CI tooling only; the app stays offline).

Hard-fail: missing token, HTTP/network errors, or policy drift all exit non-zero.
Never skips. Uses a read-oriented token from ``GITHUB_TOKEN`` / ``GH_TOKEN`` or
``gh auth token``.

Checks:
  1. Only ``khajanchineeraj`` has push/maintain/admin (affiliation=all)
  2. Ruleset ``protect-main`` is active on ``~DEFAULT_BRANCH``, empty bypass,
     and includes deletion / non_fast_forward / pull_request / required_linear_history
  3. No deploy keys with ``read_only=false``
  4. No outside or pending repository invitations
  5. Any GitHub App installation with ``contents: write`` must be on the allowlist
"""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

OWNER = "khajanchineeraj"
REPO = "clipvault"
API = "https://api.github.com"
ALLOWED_OWNER = "khajanchineeraj"
REQUIRED_RULESET = "protect-main"
REQUIRED_RULE_TYPES = {
    "deletion",
    "non_fast_forward",
    "pull_request",
    "required_linear_history",
}

# Apps permitted to hold contents:write on this public repo.
# CodeRabbit needs contents:read (not write) — it must NOT appear here.
# Dependabot needs write to open version-bump PRs.
ALLOWED_CONTENTS_WRITE_APPS = {
    "dependabot",
}


class AccessError(Exception):
    """Policy drift or API failure."""


def _token_from_env() -> str | None:
    # Prefer an explicit admin-capable token for deploy-keys / invitations /
    # installation listing; otherwise fall back to GITHUB_TOKEN / GH_TOKEN.
    # All usage is GET-only (read); never mutates the repository.
    for key in ("CLIPVAULT_REPO_ACCESS_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        val = (os.environ.get(key) or "").strip()
        if val:
            return val
    return None


def _token_from_gh() -> str | None:
    try:
        out = subprocess.check_output(
            ["gh", "auth", "token"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=15,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    tok = (out or "").strip()
    return tok or None


def resolve_token() -> str:
    tok = _token_from_env() or _token_from_gh()
    if not tok:
        raise AccessError(
            "No GitHub token available (set CLIPVAULT_REPO_ACCESS_TOKEN for "
            "this process only, or run gh auth login)"
        )
    return tok


def scrub_token_env() -> None:
    """Remove repo-policy credentials from this process environment.

    Call after resolve_token() so accidental child processes cannot inherit an
    exported admin-read PAT. Prefer passing CLIPVAULT_REPO_ACCESS_TOKEN only to
    this script (see scripts/ci_local.sh).
    """
    for key in ("CLIPVAULT_REPO_ACCESS_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        os.environ.pop(key, None)


def exclude_hits_default_branch(exclude: list[Any], default_branch: str) -> list[str]:
    """Return exclude patterns that effectively match the default branch.

    GitHub ruleset ``ref_name.exclude`` entries are glob-style patterns; a match
    removes the ref from the ruleset even when ``~DEFAULT_BRANCH`` is included.
    """
    refs = (
        f"refs/heads/{default_branch}",
        default_branch,
        "~DEFAULT_BRANCH",
    )
    hits: list[str] = []
    for raw in exclude:
        pat = str(raw)
        for ref in refs:
            if pat == ref or fnmatch.fnmatchcase(ref, pat):
                hits.append(pat)
                break
    return sorted(set(hits))


def api_get(token: str, path: str, *, accept: str | None = None) -> Any:
    url = path if path.startswith("http") else f"{API}{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": accept or "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "clipvault-check-repo-access",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            if resp.status == 204 or not body.strip():
                return None
            return json.loads(body)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:500]
        raise AccessError(f"GitHub API HTTP {e.code} for {path}: {detail}") from e
    except urllib.error.URLError as e:
        raise AccessError(f"GitHub API unreachable for {path}: {e}") from e


def api_get_paginated(token: str, path: str) -> list[Any]:
    """Follow Link rel=next for list endpoints."""
    items: list[Any] = []
    url = path if path.startswith("http") else f"{API}{path}"
    if "?" not in url:
        url = f"{url}?per_page=100"
    elif "per_page=" not in url:
        url = f"{url}&per_page=100"

    while url:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "clipvault-check-repo-access",
        }
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                chunk = json.loads(body) if body.strip() else []
                if not isinstance(chunk, list):
                    raise AccessError(f"Expected list from {url}, got {type(chunk)}")
                items.extend(chunk)
                link = resp.headers.get("Link") or ""
                next_url = None
                for part in link.split(","):
                    if 'rel="next"' in part:
                        next_url = part[part.find("<") + 1 : part.find(">")]
                        break
                url = next_url
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:500]
            raise AccessError(f"GitHub API HTTP {e.code} for {url}: {detail}") from e
        except urllib.error.URLError as e:
            raise AccessError(f"GitHub API unreachable for {url}: {e}") from e
    return items


def api_get_paginated_keyed(
    token: str,
    path: str,
    key: str,
    *,
    require_total_count: bool = False,
) -> list[Any]:
    """Paginate GitHub envelope responses like {key: [...], total_count: N}.

    When ``require_total_count`` is true (app installations), every page must
    include ``total_count`` and the aggregated length must equal it — otherwise
    fail closed as incomplete inventory.
    """
    items: list[Any] = []
    reported_total: int | None = None
    url = path if path.startswith("http") else f"{API}{path}"
    if "?" not in url:
        url = f"{url}?per_page=100"
    elif "per_page=" not in url:
        url = f"{url}&per_page=100"

    while url:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "clipvault-check-repo-access",
        }
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                payload = json.loads(body) if body.strip() else {}
                if not isinstance(payload, dict) or key not in payload:
                    raise AccessError(
                        f"Expected object with {key!r} from {url}, got {type(payload)}"
                    )
                if "total_count" in payload:
                    tc = payload["total_count"]
                    if not isinstance(tc, int) or tc < 0:
                        raise AccessError(
                            f"Invalid total_count={tc!r} from {url} (want non-negative int)"
                        )
                    if reported_total is None:
                        reported_total = tc
                    elif reported_total != tc:
                        raise AccessError(
                            f"total_count changed across pages for {path}: "
                            f"{reported_total} -> {tc}"
                        )
                elif require_total_count:
                    raise AccessError(
                        f"Incomplete inventory from {url}: total_count omitted"
                    )
                chunk = payload.get(key) or []
                if not isinstance(chunk, list):
                    raise AccessError(f"Expected list at {key!r} from {url}")
                items.extend(chunk)
                link = resp.headers.get("Link") or ""
                next_url = None
                for part in link.split(","):
                    if 'rel="next"' in part:
                        next_url = part[part.find("<") + 1 : part.find(">")]
                        break
                url = next_url
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:500]
            raise AccessError(f"GitHub API HTTP {e.code} for {url}: {detail}") from e
        except urllib.error.URLError as e:
            raise AccessError(f"GitHub API unreachable for {url}: {e}") from e

    if require_total_count:
        if reported_total is None:
            raise AccessError(
                f"Incomplete inventory for {path}: total_count never reported"
            )
        if len(items) != reported_total:
            raise AccessError(
                f"Incomplete pagination for {path}: got {len(items)} items, "
                f"total_count={reported_total}"
            )
    elif reported_total is not None and len(items) != reported_total:
        raise AccessError(
            f"Incomplete pagination for {path}: got {len(items)} items, "
            f"total_count={reported_total}"
        )
    return items


def check_collaborators(token: str) -> list[str]:
    notes: list[str] = []
    collabs = api_get_paginated(token, f"/repos/{OWNER}/{REPO}/collaborators?affiliation=all")
    privileged: list[str] = []
    for c in collabs:
        login = c.get("login") or "?"
        if "permissions" not in c or not isinstance(c.get("permissions"), dict):
            raise AccessError(
                f"Collaborator {login!r}: permissions omitted/invalid (incomplete)"
            )
        perms = c["permissions"]
        if perms.get("admin") or perms.get("maintain") or perms.get("push"):
            privileged.append(login)
    unexpected = sorted({p for p in privileged if p != ALLOWED_OWNER})
    if ALLOWED_OWNER not in privileged:
        raise AccessError(
            f"Expected {ALLOWED_OWNER} to have push/maintain/admin; privileged={privileged}"
        )
    if unexpected:
        raise AccessError(
            f"Unexpected privileged collaborators (push/maintain/admin): {unexpected}"
        )
    notes.append(f"collaborators OK: only {ALLOWED_OWNER} has push/maintain/admin")
    return notes


def check_ruleset(token: str) -> list[str]:
    notes: list[str] = []
    repo = api_get(token, f"/repos/{OWNER}/{REPO}")
    default_branch = (repo or {}).get("default_branch") or "main"
    rulesets = api_get_paginated(token, f"/repos/{OWNER}/{REPO}/rulesets")
    match = next((r for r in rulesets if r.get("name") == REQUIRED_RULESET), None)
    if not match:
        raise AccessError(f"Ruleset {REQUIRED_RULESET!r} not found")
    detail = api_get(token, f"/repos/{OWNER}/{REPO}/rulesets/{match['id']}")
    if detail.get("enforcement") != "active":
        raise AccessError(
            f"{REQUIRED_RULESET}: enforcement={detail.get('enforcement')!r}, want 'active'"
        )
    ref_cond = ((detail.get("conditions") or {}).get("ref_name") or {})
    include = ref_cond.get("include") or []
    exclude = ref_cond.get("exclude") or []
    if "~DEFAULT_BRANCH" not in include:
        raise AccessError(
            f"{REQUIRED_RULESET}: conditions.ref_name.include={include!r}, want '~DEFAULT_BRANCH'"
        )
    # Exclusions win over includes — reject if any exclude pattern effectively
    # matches the default branch (exact or glob), not only string equality.
    if not isinstance(exclude, list):
        raise AccessError(
            f"{REQUIRED_RULESET}: conditions.ref_name.exclude invalid "
            f"(want list, got {type(exclude)})"
        )
    hit = exclude_hits_default_branch(exclude, default_branch)
    if hit:
        raise AccessError(
            f"{REQUIRED_RULESET}: default branch excluded from ruleset "
            f"(default_branch={default_branch!r}, exclude hits={hit})"
        )
    # Missing bypass_actors means the token cannot see bypass config — fail closed.
    if "bypass_actors" not in detail:
        raise AccessError(
            f"{REQUIRED_RULESET}: bypass_actors omitted from API response "
            "(token lacks ruleset write/visibility; cannot prove empty bypass)"
        )
    bypass = detail.get("bypass_actors")
    if bypass is None:
        raise AccessError(
            f"{REQUIRED_RULESET}: bypass_actors is null (unverified); want explicit []"
        )
    if bypass:
        raise AccessError(f"{REQUIRED_RULESET}: bypass_actors not empty: {bypass!r}")
    types = {r.get("type") for r in (detail.get("rules") or [])}
    missing = REQUIRED_RULE_TYPES - types
    if missing:
        raise AccessError(f"{REQUIRED_RULESET}: missing rules {sorted(missing)}")
    notes.append(
        f"ruleset OK: {REQUIRED_RULESET} active on ~DEFAULT_BRANCH "
        f"(default={default_branch}, exclude={exclude}), "
        f"empty bypass, rules={sorted(types)}"
    )
    return notes


def check_deploy_keys(token: str) -> list[str]:
    keys = api_get_paginated(token, f"/repos/{OWNER}/{REPO}/keys")
    writable = [k.get("title") or k.get("id") for k in keys if not k.get("read_only", True)]
    if writable:
        raise AccessError(f"Writable deploy keys present: {writable}")
    return [f"deploy keys OK: {len(keys)} key(s), none writable"]


def check_invitations(token: str) -> list[str]:
    invites = api_get_paginated(token, f"/repos/{OWNER}/{REPO}/invitations")
    if invites:
        who = [
            (i.get("invitee") or {}).get("login") or i.get("email") or i.get("id") for i in invites
        ]
        raise AccessError(f"Pending repository invitations: {who}")
    return ["invitations OK: none pending"]


def check_app_installations(token: str) -> list[str]:
    """Inventory GitHub Apps attached to this repo; gate contents:write.

    Uses ``GET /repos/{owner}/{repo}/installations`` (admin-readable, paginated
    envelope). This lists apps installed on the repository itself — not
    ``/user/installations``, which only returns installations of the
    authenticating GitHub App. Fail closed when the token cannot produce a
    non-empty inventory (owner admin-read PAT / CLIPVAULT_REPO_ACCESS_TOKEN).
    """
    notes: list[str] = []
    path = f"/repos/{OWNER}/{REPO}/installations"
    try:
        installations = api_get_paginated_keyed(
            token, path, "installations", require_total_count=True
        )
    except AccessError as e:
        raise AccessError(
            "Cannot inventory GitHub App installations for this repository "
            f"(need owner admin-read credential that can GET {path}): {e}"
        ) from e

    if not installations:
        raise AccessError(
            "Incomplete app inventory: GET "
            f"{path} returned zero installations. "
            "Set CLIPVAULT_REPO_ACCESS_TOKEN to an owner admin-read credential "
            "that can enumerate repository GitHub Apps."
        )

    writers: list[str] = []
    seen: list[str] = []
    for inst in installations:
        slug = str(inst.get("app_slug") or inst.get("app_id") or "?")
        if "permissions" not in inst or not isinstance(inst.get("permissions"), dict):
            raise AccessError(
                f"GitHub App {slug}: permissions omitted/invalid (incomplete inventory)"
            )
        perms = inst["permissions"]
        if "contents" not in perms:
            raise AccessError(
                f"GitHub App {slug}: permissions.contents omitted (incomplete inventory)"
            )
        contents = str(perms.get("contents") or "").lower()
        seen.append(f"{slug}:contents={contents or 'none'}")
        if contents == "write":
            writers.append(slug)

    unexpected = sorted({w for w in writers if w not in ALLOWED_CONTENTS_WRITE_APPS})
    if unexpected:
        raise AccessError(
            "GitHub Apps with contents:write not on allowlist: "
            f"{unexpected} (allowlist={sorted(ALLOWED_CONTENTS_WRITE_APPS)}; seen={seen})"
        )
    notes.append(
        "app installations OK: contents:write apps "
        f"{sorted(set(writers)) or '[]'} ⊆ allowlist; seen={seen}"
    )
    notes.append(
        "note: CodeRabbit should use contents:read only "
        f"(not in allowlist {sorted(ALLOWED_CONTENTS_WRITE_APPS)})"
    )
    return notes


def run_checks(token: str) -> list[str]:
    notes: list[str] = []
    notes.extend(check_collaborators(token))
    notes.extend(check_ruleset(token))
    notes.extend(check_deploy_keys(token))
    notes.extend(check_invitations(token))
    notes.extend(check_app_installations(token))
    return notes


def main(argv: list[str] | None = None) -> int:
    del argv  # unused; kept for testability
    try:
        token = resolve_token()
        # Drop env credentials immediately so only this process holds ``token``.
        scrub_token_env()
        notes = run_checks(token)
    except AccessError as e:
        scrub_token_env()
        print(f"REPO ACCESS CHECK FAILED: {e}", file=sys.stderr)
        return 1
    print("REPO ACCESS CHECK OK")
    for n in notes:
        print(f"  - {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
