# Infrastructure Failure Lab Controller

Local-only controller for the existing N4.7 VM failure scenarios. It does not replace the scenario scripts or Prometheus configuration.

## Requirements

- Run from WSL in the repository worktree.
- Python 3, Bash, `powershell.exe`, `wslpath`.
- Vagrant available to Windows PowerShell.
- Prometheus reachable at `http://localhost:9090`.
- Existing VM scenario scripts and `tools/process_supervisor.py`.

## Start

From WSL:

```bash
cd /mnt/d/vnpt/infrastructure-monitoring-system
python3 experiment-controller/backend/app.py
```

The API binds only to `127.0.0.1:8000`.

In a second WSL terminal, serve the frontend:

```bash
cd /mnt/d/vnpt/infrastructure-monitoring-system
python3 -m http.server 5500 --directory experiment-controller/frontend
```

Open `http://localhost:5500` and hard-refresh with `Ctrl+F5`.

## API

- `GET /api/health`
- `GET /api/status`
- `GET /api/monitoring`
- `GET /api/experiments/events`
- `GET /api/experiments/results`
- `POST /api/experiments/start` with `{"scenario":"cpu","duration":300}`
- `POST /api/experiments/stop` with `{}`
- `GET /api/experiments/evaluation`

POST requests must send `Content-Type: application/json`. Requests from a browser origin other than `http://localhost:5500` are refused.

## How runs are scored

| Kind | CPU | Disk | Service | Scored as |
|---|---|---|---|---|
| fault | >= 180s | >= 90s | >= 60s | detected / not detected |
| spike | < 120s | < 60s | < 30s | false alarm / silent / unverified |
| borderline | in between | in between | in between | not scored |

A spike is `silent` only if it was watched long enough for the rule to have fired; otherwise it is `unverified`. `DiskSpaceLow` (the earlier disk rule) is counted under the disk scenario; each record keeps `observed_alert`.

## Tests

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Allowed scenario IDs are `cpu`, `disk`, and `service`. Durations are validated server-side. Only fixed existing scripts can be started; arbitrary shell commands are never accepted.

## Safety notes

- Only one experiment can run at a time.
- The service binds to localhost, not the LAN.
- Stop sends SIGTERM to the process supervisor. The supervisor terminates its child process tree; the scenario script's own cleanup behavior remains authoritative.
- Disk scenario uses its existing ownership-checked safety helper. Do not manually delete its test files or bypass that helper.
- The service scenario's cleanup trap restarts Nginx. CPU scenario has its own bounded stress-ng timeout.
- `Clear All` means stop the controller-managed active experiment. It is not a general VM cleanup command.

## Important limitation

The status and evaluation endpoints read the existing `scenarios/results/events.log`. The scenario scripts do not currently attach a unique experiment ID to every event, so the result summary is a best-effort view of the latest injection lifecycle, not a durable per-run database. Validate the first run before relying on the displayed latency values in a report.
