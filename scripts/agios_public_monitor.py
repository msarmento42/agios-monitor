#!/usr/bin/env python3
"""Read-only AGIOS queue health monitor for public repos."""

from __future__ import annotations

import base64
import datetime as dt
import json
import re
import subprocess
from pathlib import Path


ACTIVE_REPOS = [
    "msarmento42/strongpasswordgenerator.dev",
    "msarmento42/everydayaiworkflows",
    "msarmento42/motivational-quote-site-v2",
]
PAUSED_REPOS = [
    "msarmento42/life-os",
    "msarmento42/dynasty",
]
TARGET_REPOS = ACTIVE_REPOS + PAUSED_REPOS

QUEUE_LABELS = [
    "agios:ready-for-codex",
    "agios:escalate-codex",
    "agios:in-progress",
    "agios:needs-review",
    "agios:blocked",
    "agios:failed",
]
AGIOS_PR_LABELS = {"codex", "codex-automation", "agios:needs-review"}
AGIOS_TITLE_RE = re.compile(r"^\[AGIOS\]", re.I)
CLOSES_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)\b", re.I)
SCRIPT_MAP = {
    "reset_stale_locks.py": ".github/scripts/reset_stale_locks.py",
    "validate_issues.py": ".github/scripts/validate_issues.py",
    "check_scope.py": ".github/scripts/check_scope.py",
}


def gh_json(args: list[str]) -> list | dict:
    result = subprocess.run(
        ["gh", *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip())
    return json.loads(result.stdout or "[]")


def parse_time(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def repo_info(repo: str) -> dict:
    return gh_json(["repo", "view", repo, "--json", "defaultBranchRef,isArchived,visibility,url"])


def open_issues(repo: str) -> list[dict]:
    return gh_json([
        "issue", "list", "--repo", repo, "--state", "open",
        "--limit", "200", "--json", "number,title,body,labels,updatedAt,url",
    ])


def is_agios_pr(pr: dict) -> bool:
    labels = {label["name"] for label in pr.get("labels") or []}
    body = pr.get("body") or ""
    return (
        bool(labels & AGIOS_PR_LABELS)
        or AGIOS_TITLE_RE.search(pr.get("title") or "") is not None
        or "AGIOS builder router" in body
        or "Issue body snapshot" in body
    )


def open_prs(repo: str) -> list[dict]:
    prs = gh_json([
        "pr", "list", "--repo", repo, "--state", "open", "--limit", "100",
        "--json", "number,title,body,url,updatedAt,labels,isDraft",
    ])
    return [pr for pr in prs if is_agios_pr(pr)]


def all_prs(repo: str) -> list[dict]:
    return gh_json([
        "pr", "list", "--repo", repo, "--state", "all", "--limit", "100",
        "--json", "number,title,body,state,mergedAt,url,updatedAt,labels",
    ])


def issue_verification(body: str) -> str:
    match = re.search(
        r"\*\*Verification command:\*\*\s*(.*?)(?=\n\*\*[^*\n]+:\*\*|\Z)",
        body or "",
        re.I | re.S,
    )
    if not match:
        return ""
    raw = match.group(1).strip()
    fenced = re.search(r"```(?:bash|shell|sh)?\s*\n(.*?)\n```", raw, re.I | re.S)
    return (fenced.group(1) if fenced else raw).strip()


def malformed_queue_items(repo: str, issues: list[dict]) -> list[str]:
    problems = []
    for issue in issues:
        body = issue.get("body") or ""
        labels = {label["name"] for label in issue.get("labels") or []}
        verification = issue_verification(body)
        if {"agios:ready-for-codex", "agios:escalate-codex"} <= labels:
            problems.append(f"{repo}#{issue['number']} has both ready and escalate labels")
        if not verification:
            problems.append(f"{repo}#{issue['number']} has no verification command")
        if re.search(r"(?<![\w.-])python(?![\w.-])", verification):
            problems.append(f"{repo}#{issue['number']} verification uses python instead of python3")
        if "/workspace" in verification:
            problems.append(f"{repo}#{issue['number']} verification uses /workspace")
        if re.search(r"\|\s*tail\b", verification):
            problems.append(f"{repo}#{issue['number']} verification hides output with tail")
    return problems


def fetch_file(repo: str, path: str, ref: str) -> str:
    data = gh_json(["api", f"/repos/{repo}/contents/{path}?ref={ref}"])
    return base64.b64decode(data["content"]).decode("utf-8")


def downstream_drift(repo: str, branch: str) -> list[str]:
    root = Path(__file__).resolve().parents[1]
    drift = []
    for name, path in SCRIPT_MAP.items():
        canonical = (root / "canonical-scripts" / name).read_text(encoding="utf-8")
        try:
            downstream = fetch_file(repo, path, branch)
        except Exception as exc:
            drift.append(f"{repo}:{path} missing/unreadable: {exc}")
            continue
        if downstream != canonical:
            drift.append(f"{repo}:{path} differs from monitor canonical copy")
    return drift


def main() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    print("# AGIOS Public Queue Monitor")
    print()
    print(f"Generated: {now.strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print()
    print("Mode: read-only; no labels, comments, PRs, or file changes.")
    print()

    flags: list[str] = []

    for repo in TARGET_REPOS:
        info = repo_info(repo)
        branch = info["defaultBranchRef"]["name"]
        paused = repo in PAUSED_REPOS
        archived = bool(info["isArchived"])
        issues = open_issues(repo)
        issues_by_label = {
            label: [
                issue for issue in issues
                if label in {item["name"] for item in issue.get("labels") or []}
            ]
            for label in QUEUE_LABELS
        }
        counts = {label: len(items) for label, items in issues_by_label.items()}
        ready = issues_by_label["agios:ready-for-codex"]
        escalated = issues_by_label["agios:escalate-codex"]
        in_progress = issues_by_label["agios:in-progress"]
        agios_prs = open_prs(repo)
        prs = all_prs(repo)

        print(f"## {repo}")
        print(f"- Branch: `{branch}`; visibility: `{info['visibility']}`; archived: `{archived}`")
        print("- Lane: " + ("paused/status-only" if paused else "active monitor"))
        print("- Queue: " + ", ".join(f"{label.replace('agios:', '')}={counts[label]}" for label in QUEUE_LABELS))
        print(f"- Open AGIOS PRs: {len(agios_prs)}")

        if paused and (counts["agios:ready-for-codex"] or counts["agios:escalate-codex"]):
            flags.append(f"{repo}: paused repo still has active AGIOS queue labels")
            print("- Flag: paused repo still has active AGIOS queue labels")
        if repo.endswith("/dynasty") and not archived:
            flags.append("dynasty is expected to stay archived/status-only")
            print("- Flag: dynasty is expected to stay archived/status-only")

        if in_progress:
            flags.append(f"{repo}: open agios:in-progress issue exists")
            for issue in in_progress:
                print(f"  - In progress: #{issue['number']} {issue['title']} - {issue['url']}")

        for item in malformed_queue_items(repo, ready + escalated):
            flags.append(item)
            print(f"  - Malformed/blocked: {item}")

        merged_issue_numbers = set()
        for pr in prs:
            closing = {int(number) for number in CLOSES_RE.findall(pr.get("body") or "")}
            if pr.get("state") == "OPEN" and is_agios_pr(pr):
                updated = parse_time(pr["updatedAt"])
                hours = (now - updated).total_seconds() / 3600
                status = "stale" if hours >= 72 else "open"
                print(f"  - PR #{pr['number']}: {status}, updated {hours:.1f}h ago - {pr['url']}")
                if hours >= 72:
                    flags.append(f"{repo}#{pr['number']}: AGIOS PR stale >=72h")
            if pr.get("mergedAt"):
                merged_issue_numbers.update(closing)

        for number in sorted(merged_issue_numbers):
            issue = next((item for item in issues if item["number"] == number), None)
            if issue:
                flags.append(f"{repo}#{number}: linked PR merged but issue remains open")
                print(f"  - Merged PR follow-through: issue #{number} remains open - {issue['url']}")

        if not paused:
            for item in downstream_drift(repo, branch):
                flags.append(item)
                print(f"  - Downstream drift: {item}")
        print()

    print("## Monitoring Flags")
    if flags:
        for item in flags:
            print(f"- {item}")
    else:
        print("- none")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
