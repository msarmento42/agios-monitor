# AGIOS Public Monitor

Read-only public GitHub Actions monitor for the AGIOS queue.

This repo exists so scheduled AGIOS health checks can run on public GitHub
Actions without requiring paid private-repo Actions minutes for
`msarmento42/agios-control`.

## Security Model

- No repository secrets.
- No personal access token.
- `GITHUB_TOKEN` permissions are read-only.
- The workflow only reads public GitHub issues, PRs, checks, and public file
  contents.
- Reports are written to the Actions job summary and uploaded as artifacts.
- Mutating AGIOS operations stay private/manual in `msarmento42/agios-control`.

## Scope

The monitor inspects these public repos:

- `msarmento42/strongpasswordgenerator.dev`
- `msarmento42/everydayaiworkflows`
- `msarmento42/motivational-quote-site-v2`
- `msarmento42/life-os` (paused; status-only)
- `msarmento42/dynasty` (archived; status-only)

It never inspects `msarmento42/trading-bot`.

## Local Run

```shell
python3 scripts/agios_public_monitor.py
```

