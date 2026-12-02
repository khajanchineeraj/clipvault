#!/usr/bin/env python3
"""Require GitHub Actions check-run ``repo access (live)`` success on a SHA.

Used by ``scripts/release_local.sh`` before publication. Fail closed when the
named check is missing, pending, cancelled, skipped, or not ``success``.

Queries ``GET /repos/{owner}/{repo}/commits/{sha}/check-runs`` with full
pagination and selects the newest run for the exact check name.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any
from xml.etree.ElementTree import ElementTree, SubElement

API = "https://api.github.com"
REPO = "khajanchineeraj/clipvault"
CHECK_NAME = "repo access (live)"


class GateError(Exception):
    """Missing or unsuccessful live repo-access check-run."""


def _token_from_env() -> str | None:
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
        raise GateError(
            "No GitHub token available to query check-runs "
            "(set GH_TOKEN/GITHUB_TOKEN for publication)"
        )
    return tok


def api_get_json(token: str, url: str) -> Any:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "clipvault-require-repo-access-check",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8")
            if resp.status == 204 or not body.strip():
                return {}
            return json.loads(body)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:500]
        raise GateError(f"GitHub API HTTP {e.code} for check-runs: {detail}") from e
    except urllib.error.URLError as e:
        raise GateError(f"GitHub API network error for check-runs: {e}") from e


def fetch_all_check_runs(
    token: str,
    sha: str,
    *,
    repo: str = REPO,
    per_page: int = 100,
) -> list[dict[str, Any]]:
    """Paginate commit check-runs until exhausted (fail closed on API errors)."""
    runs: list[dict[str, Any]] = []
    page = 1
    while True:
        url = (
            f"{API}/repos/{repo}/commits/{sha}/check-runs"
            f"?per_page={per_page}&page={page}"
        )
        payload = api_get_json(token, url)
        if not isinstance(payload, dict):
            raise GateError("check-runs response is not a JSON object")
        batch = payload.get("check_runs")
        if batch is None:
            raise GateError("check-runs response missing check_runs array")
        if not isinstance(batch, list):
            raise GateError("check_runs is not a list")
        for item in batch:
            if not isinstance(item, dict):
                raise GateError("check_runs entry is not an object")
            runs.append(item)
        total = payload.get("total_count")
        if isinstance(total, int) and total >= 0 and len(runs) >= total:
            break
        if len(batch) < per_page:
            break
        page += 1
        if page > 50:
            raise GateError("check-runs pagination exceeded safety limit")
    return runs


def _sort_key(run: dict[str, Any]) -> tuple:
    """Newest first: completed_at, then started_at, then id."""
    return (
        str(run.get("completed_at") or ""),
        str(run.get("started_at") or ""),
        int(run.get("id") or 0),
    )


def select_newest_named(
    runs: list[dict[str, Any]],
    name: str = CHECK_NAME,
) -> dict[str, Any] | None:
    named = [r for r in runs if str(r.get("name") or "") == name]
    if not named:
        return None
    return max(named, key=_sort_key)


def evaluate_check_run(run: dict[str, Any] | None, *, name: str = CHECK_NAME) -> dict[str, Any]:
    """Return id/html_url on success; raise GateError otherwise."""
    if run is None:
        raise GateError(
            f"No check-run named {name!r} on this commit — fail closed "
            "(push/PR must run .github/workflows/repo-access.yml first)"
        )
    status = str(run.get("status") or "")
    conclusion = run.get("conclusion")
    run_id = run.get("id")
    html_url = str(run.get("html_url") or "")
    if status != "completed":
        raise GateError(
            f"Check-run {name!r} id={run_id} status={status!r} "
            f"(not completed) — fail closed"
        )
    if conclusion != "success":
        raise GateError(
            f"Check-run {name!r} id={run_id} conclusion={conclusion!r} "
            f"(want success) — fail closed url={html_url}"
        )
    if run_id is None:
        raise GateError(f"Check-run {name!r} missing id — fail closed")
    return {
        "id": int(run_id),
        "html_url": html_url,
        "name": name,
        "status": status,
        "conclusion": str(conclusion),
    }


def annotate_markdown(path: str, *, check_id: int, html_url: str, name: str = CHECK_NAME) -> None:
    block = (
        "\n## Live repository access (GitHub Actions)\n"
        "\n"
        f"- **Check run:** `{name}`\n"
        f"- **Check run ID:** `{check_id}`\n"
        f"- **URL:** {html_url or '(none)'}\n"
    )
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(block)


def annotate_junit(path: str, *, check_id: int, html_url: str, name: str = CHECK_NAME) -> None:
    tree = ElementTree()
    tree.parse(path)
    root = tree.getroot()
    root.set("repo_access_live_check_id", str(check_id))
    root.set("repo_access_live_check_url", html_url)
    # Record as an explicit passed testcase for visibility in JUnit consumers.
    case = SubElement(root, "testcase", classname="ci_local", name="repo-access-live-gha")
    case.set("check_run_id", str(check_id))
    case.set("check_run_url", html_url)
    case.set("check_run_name", name)
    tests = int(root.get("tests") or "0") + 1
    root.set("tests", str(tests))
    tree.write(path, encoding="utf-8", xml_declaration=True)


def require_success(
    sha: str,
    *,
    token: str | None = None,
    repo: str = REPO,
    name: str = CHECK_NAME,
    fetch_runs=None,
) -> dict[str, Any]:
    tok = token if token is not None else resolve_token()
    fetcher = fetch_runs or fetch_all_check_runs
    runs = fetcher(tok, sha, repo=repo)
    newest = select_newest_named(runs, name=name)
    return evaluate_check_run(newest, name=name)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sha", help="Release commit SHA (exact)")
    p.add_argument("--repo", default=REPO)
    p.add_argument("--name", default=CHECK_NAME)
    p.add_argument("--annotate-md", help="Append check id/url to this markdown report")
    p.add_argument("--annotate-junit", help="Stamp check id/url onto this JUnit XML")
    p.add_argument(
        "--format",
        choices=("text", "env"),
        default="text",
        help="Stdout format (env → CHECK_RUN_ID= / CHECK_RUN_URL=)",
    )
    args = p.parse_args(argv)
    try:
        info = require_success(args.sha, repo=args.repo, name=args.name)
    except GateError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if args.annotate_md:
        annotate_markdown(
            args.annotate_md,
            check_id=info["id"],
            html_url=info["html_url"],
            name=args.name,
        )
    if args.annotate_junit:
        annotate_junit(
            args.annotate_junit,
            check_id=info["id"],
            html_url=info["html_url"],
            name=args.name,
        )
    if args.format == "env":
        print(f"CHECK_RUN_ID={info['id']}")
        print(f"CHECK_RUN_URL={info['html_url']}")
    else:
        print(
            f"OK: {args.name} id={info['id']} conclusion=success "
            f"url={info['html_url']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
