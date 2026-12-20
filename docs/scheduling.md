# Scheduling

The monitor is a single command, `monitor run`, that is safe to run on any schedule. Each run
checks every endpoint `samples_per_run` times, fetches each status feed once, appends to the
SQLite history and rewrites the report for the current UTC day.

## GitHub Actions (default)

[`.github/workflows/nightly.yml`](../.github/workflows/nightly.yml) runs at 03:17 UTC every
night and on demand (`workflow_dispatch`).

- History (`data/history.db`) is carried between runs with the Actions cache, and also uploaded
  with the report as a run artifact (kept 30 days).
- The report is added to the run's job summary page.
- **Provider:** set the repository variable `RELMON_PROVIDER` (`openai`, `mistral`,
  `anthropic` or `stub`) and the matching secret (`OPENAI_API_KEY`, `MISTRAL_API_KEY`,
  `ANTHROPIC_API_KEY`). With no secret, the run uses the offline stub provider.
- **Slack:** add the secret `RELMON_SLACK_WEBHOOK_URL`. Without it, nothing is posted.
- **GitHub Pages (optional):** enable Pages with "Source: GitHub Actions" and set the
  repository variable `PUBLISH_PAGES=true`. The latest report becomes the site's index page.

```bash
gh workflow run nightly.yml
gh run list --workflow nightly.yml
```

## Local cron (Linux or macOS)

Hourly runs give the flake detector enough samples to see "fails at the same hour".

```cron
# m h dom mon dow  command
7 * * * *  cd /path/to/reliability-monitor-agent && .venv/bin/monitor run --config config/default.yaml >> data/monitor.log 2>&1
```

Put API keys in the environment of the cron job (for example in a file sourced by a wrapper
script), never in the crontab line.

## macOS launchd

Save as `~/Library/LaunchAgents/io.github.reliability-monitor-agent.plist`, adjust the paths,
then load it with `launchctl load ~/Library/LaunchAgents/io.github.reliability-monitor-agent.plist`.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>io.github.reliability-monitor-agent</string>
  <key>WorkingDirectory</key><string>/path/to/reliability-monitor-agent</string>
  <key>ProgramArguments</key>
  <array>
    <string>/path/to/reliability-monitor-agent/.venv/bin/monitor</string>
    <string>run</string>
    <string>--config</string><string>config/default.yaml</string>
  </array>
  <!-- every hour at minute 7 -->
  <key>StartCalendarInterval</key>
  <dict><key>Minute</key><integer>7</integer></dict>
  <key>StandardOutPath</key><string>/tmp/reliability-monitor-agent.log</string>
  <key>StandardErrorPath</key><string>/tmp/reliability-monitor-agent.log</string>
</dict>
</plist>
```

launchd does not read your shell profile: set `EnvironmentVariables` in the plist, or point
`ProgramArguments` at a wrapper script that loads `.env`.
