# Phase 2 – P0 Safety & Reliability Hardening

## Status

**Implemented and offline-tested; live integration remains NOT RUN.** The
offline acceptance checks passed. This report does not claim that Vagrant,
Docker workloads, Telegram delivery, or AWS were verified live.

## 1. Initial risks and causes

| Area | Finding |
|---|---|
| Disk scenario | Cleanup used fixed resources without a durable per-run ownership record, so a pre-existing image, mountpoint, or metric path could be modified or removed. |
| Telegram relay | The relay had no request authentication and its service port was published on the host. Delivery state could be confused with recipient visibility. |
| Experiment runner | Compose service cleanup was not tied to container identities created by the current run; broad project cleanup could affect services that existed beforehand. Result manifest/log names were also reused between runs. |

## 2. Changes and safety design

### Disk scenario

`02_disk_full_vm.sh` now claims an exclusive lock before setup and delegates
resource operations to `vagrant/provision/disk_scenario_safety.py`. The
ownership record stores the run ID and device/inode identity for each created
resource. Existing paths, mismatched identities, an unexpected mount source,
or unverifiable loop-device state cause a fail-closed error. Cleanup unmounts
only when the source is verified as the current run's image, removes only
recorded resources, and tolerates repeated cleanup after the ownership record
has been removed. EXIT, INT, and TERM traps invoke ownership-checked cleanup;
uncertain resources are left for inspection.

### Telegram relay

The relay requires a Bearer shared secret from
`TELEGRAM_RELAY_SHARED_SECRET`, compared with `hmac.compare_digest`. Requests
are bounded to 1 MiB and 100 alerts, validated as Alertmanager JSON, and read
with a timeout. Telegram API calls have a timeout; HTTP, connection, timeout,
and rejected API responses are recorded without logging tokens or secrets.
The host port mapping was removed; the relay is reachable only on the Compose
network and the webhook example uses Alertmanager's `credentials_file`.

The event distinguishes `relay_accepted` from `telegram_api_confirmed`.
Confirmation requires Telegram HTTP 200 and JSON `ok: true`; recipient
visibility remains `unconfirmed`. The recorded `notification_latency_ms` is
relay-receipt-to-Telegram-API-response time, not Alertmanager queue/group-wait
time.

### Experiment runner

`compose_service_lifecycle.py` snapshots full Compose container IDs, project
and service labels, and states. The runner refuses to start when it finds a
pre-existing stopped container, uses `docker compose up -d --no-recreate`, and
stops only newly created, still-running container IDs during success, failure,
timeout, or signal cleanup. It does not remove containers or volumes. Docker
command failures are reported explicitly. Manifest, log, comparison, and
CloudWatch output names now include the run ID to avoid overwriting prior
runner outputs.

Stopped containers are intentionally retained. Because the runner fails
closed on any pre-existing stopped Compose container, a later run may require
manual review of those retained container IDs before it can proceed.

## 3. Changed files

- `.env.example`, `docker-compose.yml`
- `config/alertmanager.relay.example.yml`
- `scenarios/vm/02_disk_full_vm.sh`
- `scenarios/vm/disk_scenario_lifecycle.sh`
- `vagrant/provision/disk_scenario_safety.py`
- `tools/telegram_relay.py`, `tools/compose_service_lifecycle.py`
- `scripts/run_all_experiments.sh`
- `tests/test_disk_scenario_safety.py`
- `tests/test_telegram_delivery.py`
- `tests/test_compose_service_lifecycle.py`
- `tests/test_experiment_runner_safety.py`
- `docs/benchmark_engine.md`, `docs/demo-script.md`, `docs/runbook.md`
- `docs/telegram-notification.md`, `docs/vm-environment.md`
- `docs/baocaokiemthu.md`
- `docs/phase-2-hardening-report.md`

## 4. Validation results

| Check | Result |
|---|---|
| `python -m unittest discover -s tests -p test_disk_scenario_safety.py` | **PASS** — 7 tests |
| `python -m unittest discover -s tests -p test_telegram_delivery.py` | **PASS** — 17 tests, including mocked Telegram API behavior and Compose configuration/profile checks |
| `python -m unittest discover -s tests -p test_compose_service_lifecycle.py` | **PASS** — 5 tests with a fake Docker command runner |
| `python -m unittest discover -s tests -p test_experiment_runner_safety.py` | **PASS** — 12 tests, including timeout, child termination, and a runner preflight failure using a fake Docker CLI |
| `bash -n scripts/run_all_experiments.sh scenarios/vm/02_disk_full_vm.sh scenarios/vm/disk_scenario_lifecycle.sh` | **PASS** |
| `git diff --check` | **PASS** |
| Secret-pattern scan of relay/Compose/example configuration | **PASS** — no live-token/shared-secret pattern found |

**Total:** 41 focused offline unit tests passed (7 + 17 + 5 + 12).

## 5. NOT RUN / limits

- **NOT RUN:** Vagrant VM setup, real loop-device mount, disk filling, or failure
  injection. Disk tests use temporary paths and mocked mount/loop commands.
- **NOT RUN:** Docker service startup, the complete experiment runner,
  benchmarks, CPU/disk workloads, or cleanup against a Docker daemon. Lifecycle
  tests use a fake Docker command runner; the runner integration test exits at
  the preflight failure before `compose up`.
- **NOT RUN:** Telegram API requests or delivery to a real chat. API responses
  are mocked; no credentials or real token were used.
- **NOT RUN:** AWS or CloudWatch.
- The disk helper's `/vagrant/provision/disk_scenario_safety.py` path and
  behavior on the actual Vagrant guest still need a lab verification.
- Relay binding is `0.0.0.0` inside its container so Alertmanager can connect;
  no host port is published. Other containers on the Compose network can reach
  the port, so the shared secret remains required. Users with Docker-host access
  can inspect container environment variables.
- There is no live proof that the recipient saw Telegram messages; the event
  schema intentionally does not claim that.

## 6. Follow-up validation

After explicit approval for live lab activity, validate the disk helper on a
disposable Vagrant VM, then test Compose lifecycle behavior in an isolated
project while preserving existing containers and volumes. Telegram delivery
requires separately supplied test credentials and confirmation in the test
chat. Do not run these live checks against AWS or production resources.
