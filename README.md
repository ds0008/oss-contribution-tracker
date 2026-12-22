# oss-contribution-tracker

Automated 30-minute GitHub Actions monitor for [`ds0008`](https://github.com/ds0008)'s external open-source pull requests.

## What it does

Every 30 minutes (and on manual `workflow_dispatch`), `.github/workflows/monitor.yml` runs `scripts/update_progress.py` to:

- Query paginated public external PRs authored by `ds0008`.
- Update `progress.json` and `PROGRESS.md` when metrics, PR states, CI checks, or reviews change.
- Maintain a `locked_repos` list of repositories with active open PRs to help avoid collisions across multiple agents.
- Flag failing CI checks, requested changes, and merge conflicts in the workflow Job Summary.

See [`PROGRESS.md`](PROGRESS.md) for the latest snapshot.

> **Note:** This workflow performs read-only monitoring and updates this repository's tracking files only. It does not fork external repositories or submit code pull requests.
