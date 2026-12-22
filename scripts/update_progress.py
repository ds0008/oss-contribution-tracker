#!/usr/bin/env python3
"""Fetch live external PR metrics for a GitHub user and write progress.json & PROGRESS.md."""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

USERNAME = os.environ.get("TRACK_USER", "ds0008")
TARGET_SUBMISSIONS = int(os.environ.get("TARGET_SUBMISSIONS", "150"))
TARGET_MERGES = int(os.environ.get("TARGET_MERGES", "100"))
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""

HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": f"{USERNAME}-oss-tracker",
}
if TOKEN:
    HEADERS["Authorization"] = f"Bearer {TOKEN}"


def gh_get(url: str):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def fetch_external_prs(username: str):
    items = []
    seen = set()
    page = 1
    q = urllib.parse.quote(f"author:{username} type:pr is:public -user:{username}")
    while True:
        data = gh_get(f"https://api.github.com/search/issues?q={q}&per_page=100&page={page}")
        batch = data.get("items", [])
        for item in batch:
            key = item["html_url"]
            if key in seen:
                continue
            seen.add(key)
            items.append(item)
        if len(items) >= data.get("total_count", 0) or not batch:
            break
        page += 1
    return items


def inspect_open_pr(repo: str, number: int):
    pr = gh_get(f"https://api.github.com/repos/{repo}/pulls/{number}")
    sha = pr["head"]["sha"]
    checks = gh_get(f"https://api.github.com/repos/{repo}/commits/{sha}/check-runs").get("check_runs", [])
    failed_checks = [c["name"] for c in checks if c.get("conclusion") in ("failure", "timed_out", "action_required")]
    pending_checks = [c["name"] for c in checks if c.get("status") != "completed"]
    reviews = gh_get(f"https://api.github.com/repos/{repo}/pulls/{number}/reviews")
    changes_requested = sorted({r["user"]["login"] for r in reviews if r.get("state") == "CHANGES_REQUESTED"})
    return {
        "repo": repo,
        "number": number,
        "title": pr["title"],
        "url": pr["html_url"],
        "updated_at": pr["updated_at"],
        "mergeable": pr.get("mergeable"),
        "mergeable_state": pr.get("mergeable_state"),
        "total_checks": len(checks),
        "failed_checks": failed_checks,
        "pending_checks": len(pending_checks),
        "changes_requested_by": changes_requested,
    }


def render_markdown(snapshot: dict) -> str:
    m = snapshot["metrics"]
    lines = [
        "# Open-Source Contribution Progress",
        "",
        f"Tracked account: [{snapshot['account']}](https://github.com/{snapshot['account']})",
        f"Updated: `{snapshot['updated_at']}`",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Total submitted | {m['total_submitted']} / {snapshot['targets']['submissions']} |",
        f"| Merged | {m['merged']} / {snapshot['targets']['merges']} |",
        f"| Pending review | {m['pending_review']} |",
        f"| Closed without merging | {m['closed_without_merging']} |",
        f"| Changes requested | {m['changes_requested']} |",
        f"| Remaining submissions | {m['remaining_submissions']} |",
        f"| Remaining merges | {m['remaining_merges']} |",
        f"| Merge rate | {m['merge_rate_pct']}% |",
        f"| Unique repositories | {m['unique_repositories']} |",
        "",
        "## Open Pull Requests & Collision Locks",
        "",
    ]

    if not snapshot["open_prs"]:
        lines.append("No open external pull requests.")
    else:
        lines.extend([
            "| Pull Request | Mergeable | CI | Changes Requested |",
            "| --- | --- | --- | --- |",
        ])
        for p in snapshot["open_prs"]:
            merge_label = f"{p['mergeable']} ({p['mergeable_state']})"
            if p["failed_checks"]:
                ci_label = f"FAIL: {', '.join(p['failed_checks'])}"
            elif p["pending_checks"]:
                ci_label = f"pending ({p['pending_checks']})"
            elif p["total_checks"] == 0:
                ci_label = "none"
            else:
                ci_label = f"pass ({p['total_checks']})"
            cr_label = ", ".join(p["changes_requested_by"]) if p["changes_requested_by"] else "none"
            lines.append(f"| [{p['repo']}#{p['number']}]({p['url']}) | {merge_label} | {ci_label} | {cr_label} |")

        lines.extend([
            "",
            "### Locked Repositories (skip for new contributions)",
            "",
        ])
        for repo in snapshot["locked_repos"]:
            lines.append(f"- `{repo}`")

    actionable = snapshot["actionable_alerts"]
    lines.extend(["", "## Actionable Alerts", ""])
    if actionable:
        for alert in actionable:
            lines.append(f"- {alert}")
    else:
        lines.append("No failing CI checks, merge conflicts, or requested changes.")
    lines.append("")
    return "\n".join(lines)


def main():
    items = fetch_external_prs(USERNAME)
    merged = 0
    closed_unmerged = 0
    open_refs = []
    repos = set()

    for item in items:
        repo = "/".join(item["repository_url"].split("/")[-2:])
        repos.add(repo)
        if item.get("pull_request", {}).get("merged_at"):
            merged += 1
        elif item["state"] == "open":
            open_refs.append((repo, item["number"]))
        else:
            closed_unmerged += 1

    open_prs = [inspect_open_pr(repo, num) for repo, num in sorted(open_refs)]
    changes_requested_count = sum(1 for p in open_prs if p["changes_requested_by"])
    locked_repos = sorted({p["repo"].lower() for p in open_prs})

    alerts = []
    for p in open_prs:
        if p["failed_checks"]:
            alerts.append(f"CI failed on [{p['repo']}#{p['number']}]({p['url']}): {', '.join(p['failed_checks'])}")
        if p["changes_requested_by"]:
            alerts.append(f"Changes requested on [{p['repo']}#{p['number']}]({p['url']}) by {', '.join(p['changes_requested_by'])}")
        if p["mergeable"] is False:
            alerts.append(f"Merge conflict on [{p['repo']}#{p['number']}]({p['url']})")

    total = len(items)
    merge_rate = round((merged / total) * 100, 1) if total else 0.0
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    snapshot = {
        "account": USERNAME,
        "updated_at": now,
        "targets": {
            "submissions": TARGET_SUBMISSIONS,
            "merges": TARGET_MERGES,
        },
        "metrics": {
            "total_submitted": total,
            "merged": merged,
            "pending_review": len(open_prs),
            "closed_without_merging": closed_unmerged,
            "changes_requested": changes_requested_count,
            "remaining_submissions": max(0, TARGET_SUBMISSIONS - total),
            "remaining_merges": max(0, TARGET_MERGES - merged),
            "merge_rate_pct": merge_rate,
            "unique_repositories": len(repos),
        },
        "locked_repos": locked_repos,
        "open_prs": open_prs,
        "actionable_alerts": alerts,
    }

    root = Path(__file__).resolve().parent.parent
    progress_path = root / "progress.json"
    markdown_path = root / "PROGRESS.md"

    # Avoid churn commits when only updated_at changed.
    if progress_path.exists():
        previous = json.loads(progress_path.read_text(encoding="utf-8"))
        prev_cmp = {k: v for k, v in previous.items() if k != "updated_at"}
        curr_cmp = {k: v for k, v in snapshot.items() if k != "updated_at"}
        if prev_cmp == curr_cmp:
            snapshot["updated_at"] = previous.get("updated_at", now)
            print("No progress changes detected.")
        else:
            progress_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
            markdown_path.write_text(render_markdown(snapshot), encoding="utf-8")
            print("Updated progress.json and PROGRESS.md.")
    else:
        progress_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
        markdown_path.write_text(render_markdown(snapshot), encoding="utf-8")
        print("Created progress.json and PROGRESS.md.")

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as f:
            f.write(render_markdown(snapshot) + "\n")

    print(
        f"Submitted: {total}/{TARGET_SUBMISSIONS} | Merged: {merged}/{TARGET_MERGES} | "
        f"Pending: {len(open_prs)} | Closed unmerged: {closed_unmerged} | Merge rate: {merge_rate}%"
    )
    if alerts:
        print("Actionable alerts:")
        for a in alerts:
            print(f"  - {a}")


if __name__ == "__main__":
    main()
