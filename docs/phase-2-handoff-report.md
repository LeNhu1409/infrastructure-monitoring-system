# Phase 2 – P0 Safety & Reliability Hardening: Handoff

**Prepared:** 2027-01-01
**Scope:** Phase 2 only. Phase 3 was not started.

## Executive summary

Phase 2 hardened three existing paths without rebuilding the monitoring
architecture:

1. The VM disk scenario now uses an exclusive per-run ownership record and
   refuses cleanup when it cannot verify that a resource belongs to that run.
2. The optional Telegram relay now authenticates Alertmanager requests with a
   Bearer shared secret, bounds and validates request bodies, applies timeouts,
   and reports relay/API/recipient states separately.
3. The experiment runner now snapshots Compose container IDs and stops only
   running IDs created after its pre-run snapshot. It uses bounded child-process
   supervision and run-specific manifests/logs.

The reported offline checks passed: 41 focused tests, shell syntax, diff
whitespace validation, and a secret-pattern scan. No VM, disk workload, Compose
workload, complete experiment run, Telegram API, AWS, or CloudWatch operation
was run. The actual lab integrations therefore remain unverified.

## 1. Disk scenario safety

### Initial issue

The prior `scenarios/vm/02_disk_full_vm.sh` cleanup addressed fixed image,
mountpoint, and Node Exporter metric paths without proving that the current
scenario invocation had created them. That made pre-existing paths or mounts
potentially vulnerable to unintended cleanup.

### Implementation

`scenarios/vm/02_disk_full_vm.sh` now creates a per-run ID, claims an exclusive
lock on the VM before preparing the simulated filesystem, and sets cleanup
traps. Resource setup and cleanup are delegated to
`vagrant/provision/disk_scenario_safety.py`.

The helper records the run ID, lock identity, device/inode identity of created
files and directories, and the loop device associated with the image. It
rejects pre-existing image, mountpoint, or metric paths; refuses symlinks and
unrecognized resource state; verifies the mount source is backed by the
scenario image; and checks loop-device backing and mount targets before
detaching. It uses exact paths and non-recursive removal. If ownership cannot
be verified, it stops and leaves resources for inspection.

Cleanup is idempotent after the ownership state is removed. Partial setup
exceptions attempt ownership-checked cleanup. The lifecycle shell helper
handles EXIT, INT, and TERM; cleanup failure is reported and does not replace a
pre-existing nonzero exit status.

### Files and evidence

- `scenarios/vm/02_disk_full_vm.sh`
- `scenarios/vm/disk_scenario_lifecycle.sh`
- `vagrant/provision/disk_scenario_safety.py`
- `tests/test_disk_scenario_safety.py`

The 7 offline tests cover successful setup/cleanup, setup failure, interruption
during fill, pre-existing resources, replaced image identity, repeated cleanup,
and TERM-triggered shell cleanup. All passed. These tests use temporary paths
and mocked commands; they do not prove operation on a real Vagrant guest.

## 2. Telegram relay security

### Implementation

`tools/telegram_relay.py` requires `TELEGRAM_RELAY_SHARED_SECRET` and a
case-insensitive Bearer authorization scheme. It uses
`hmac.compare_digest` for the supplied and configured secret. Missing
configuration fails closed; absent or incorrect request credentials are
rejected.

The relay requires JSON Alertmanager-style input, caps request bodies at
1 MiB, caps the number of alerts at 100, limits generated messages to 4096
characters, and uses a bounded request-body read timeout. It reads the bot
token from `TELEGRAM_BOT_TOKEN_FILE`, not source or Compose literals, and uses a
10-second timeout for Telegram API calls. HTTP errors, network errors, direct
or wrapped timeouts, and Telegram JSON `ok: false` are represented by
non-sensitive event codes. The handler suppresses request logging; delivery
events do not include either secret or bot token.

The three event states are distinct:

- `relay_accepted`: the authenticated, valid request was accepted/recorded by
  the relay; it is not proof of Telegram delivery.
- `telegram_api_confirmed`: Telegram returned HTTP 200 and JSON `ok: true`.
- `recipient_visibility`: remains `unconfirmed`; API confirmation cannot prove
  that a person saw the message.

`notification_latency_ms` measures relay receipt to Telegram API response. It
does not include Alertmanager queueing or `group_wait`.

### Compose and configuration

`docker-compose.yml` keeps the relay behind the optional `telegram` profile,
requires chat ID, shared secret, and a non-empty token file at startup, mounts
the secret directory read-only, and removes the host `ports` mapping. The
service binds inside the container for Alertmanager connectivity. The shared
secret is supplied to the relay through its environment; Alertmanager reads
the matching value through a mounted credentials file.

The normal Alertmanager configuration remains unchanged. The new
`config/alertmanager.relay.example.yml` is an alternative example; selecting it
requires the operator to use it as the local Alertmanager configuration.
`.env.example` contains only commented placeholders, not real credentials.

### Files and evidence

- `tools/telegram_relay.py`
- `docker-compose.yml`
- `.env.example`
- `config/alertmanager.relay.example.yml`
- `tests/test_telegram_delivery.py`
- `docs/telegram-notification.md`
- Related wording updates in `docs/demo-script.md` and
  `docs/baocaokiemthu.md`

The 17 tests cover valid requests, absent/wrong/unconfigured credentials,
malformed and oversized input, API timeout, HTTP error, HTTP 200 with
`ok: false`, missing Telegram configuration, token redaction, event state, and
Compose configuration/profile guards. Telegram API responses are mocked.
The final suite passed; after fixing an intermittent Windows loopback reset on
unauthorized requests by draining bounded bodies, the auth-rejection test also
passed six consecutive isolated runs.

**Not verified:** Alertmanager's own parser was not run against the relay
example, and no live Alertmanager or Telegram endpoint was contacted. The
service has no published host port, but Docker peers—and depending on host
networking, the Docker host via the container IP—may still reach it. The shared
secret remains required; Docker-host administrators can inspect container
environment values.

## 3. Experiment runner safety

### Implementation

`tools/compose_service_lifecycle.py` snapshots the IDs returned by
`docker compose ps --all --quiet`, inspects each ID, and validates its Compose
project/service labels and state. Invalid or inconsistent inspect output fails
closed. The runner captures a pre-run snapshot and refuses to proceed if an
existing Compose container is not running. It starts services with
`docker compose up -d --no-recreate`.

On normal completion, required-module failure, timeout, unexpected exit, or
SIGINT/SIGTERM handling, the runner invokes bounded cleanup. Cleanup compares
the current snapshot with pre-run IDs, re-inspects new IDs, and sends
`docker stop` only to verified, newly created, still-running container IDs. It
does not call `docker compose down`, remove containers, or remove volumes.
Docker command errors are surfaced. Manifest, runner log, comparison, and
CloudWatch outputs carry the run ID to avoid reusing those output paths.

The existing `tools/process_supervisor.py` launches each command in its own
process group on POSIX and uses Windows job/taskkill handling, terminating
child trees on timeout or interruption.

Stopped containers are intentionally retained. Since pre-existing stopped
containers cause the runner to refuse startup, a later invocation can require
manual review before proceeding. No Docker-daemon cleanup was tested.

### Files and evidence

- `scripts/run_all_experiments.sh`
- `tools/compose_service_lifecycle.py`
- `tools/process_supervisor.py` (reviewed; not modified in this Phase 2 diff)
- `tests/test_compose_service_lifecycle.py`
- `tests/test_experiment_runner_safety.py`
- `docs/benchmark_engine.md`

The 5 lifecycle tests use a fake Docker command runner and cover snapshots,
pre-existing stopped containers, stopping only new IDs, idempotency, daemon/CLI
unavailability, stop failure, and malformed inspect output. The 12 runner
tests cover timeout/process-tree behavior, interruption evidence, required
preflight failure with a fake CLI, runner safety source checks, and manifest
records.

**Coverage limitation:** No complete success-path runner integration test was
run; the runner preflight test deliberately exits before `compose up`. The
runner's INT/TERM trap presence is checked statically, while the supervisor's
child cleanup is exercised separately. Runner-level cleanup after a successful
startup and after an error between startup and post-run snapshot remains
unverified.

## 4. Test and validation record

| Group/check | Result |
|---|---|
| `python -m unittest discover -s tests -p test_disk_scenario_safety.py` | **PASS** — 7 tests |
| `python -m unittest discover -s tests -p test_telegram_delivery.py` | **PASS** — 17 tests |
| `python -m unittest discover -s tests -p test_compose_service_lifecycle.py` | **PASS** — 5 tests |
| `python -m unittest discover -s tests -p test_experiment_runner_safety.py` | **PASS** — 12 tests |
| Total focused tests | **PASS** — 41 |
| `bash -n scripts/run_all_experiments.sh scenarios/vm/02_disk_full_vm.sh scenarios/vm/disk_scenario_lifecycle.sh` | **PASS** |
| `git diff --check` | **PASS** |
| Secret-pattern scan of relay/Compose/example configuration | **PASS** — no live-token/shared-secret pattern found |

The test and check outputs above are from the final Phase 2 validation run
before this handoff. No workload or live integration is implied by these
results.

**NOT RUN:** Vagrant provisioning/VM test, loop mount or disk filling, Docker
service startup/full experiment runner/benchmarks, cleanup against a real
Docker daemon, Alertmanager `amtool check-config`, Telegram API/delivery, AWS,
or CloudWatch.

## 5. Documentation changes

- `docs/phase-2-hardening-report.md` — detailed P0 implementation, validation,
  risks, and live-test limitations.
- `docs/telegram-notification.md` — relay secrets/configuration and accurate
  delivery-state/latency meanings.
- `docs/benchmark_engine.md` — exact-ID cleanup and run-scoped result paths.
- `docs/demo-script.md` — current runner lifecycle and Telegram state semantics.
- `docs/runbook.md` — ownership-checked disk recovery guidance.
- `docs/vm-environment.md` — simulated disk ownership and fail-closed behavior.
- `docs/baocaokiemthu.md` — distinction between relay acceptance, API
  confirmation, recipient visibility, and measured latency.
- `docs/phase-2-handoff-report.md` — this handoff.

## 6. Git snapshot

At handoff preparation, the verified repository root was
`C:\Users\Asus\AndroidStudioProjects\copilot-worktrees\infrastructure-monitoring-system\lenhu1409-cautious-memory`,
branch `feature/aws-cloud-demo`, HEAD
`bfd65dd30c8e9427700d01ad80b0e23f3f608994`. The local
`origin/feature/aws-cloud-demo` tracking ref and live remote branch both
resolved to that HEAD. Backup branch
`backup/feature-aws-cloud-demo-before-amend-sync-20270101` remained at
`48b976cae3b38dc243e13d65d2744ef385f7d0ea`.

Immediately before creating this report there were 13 modified tracked files
and 14 untracked files (7 Phase 2 source/doc/test files and 7 Python cache
files). This report adds one more untracked documentation file until staged.
No Phase 2 commit or push had been made at this snapshot. No source runtime
result or real secret was in the changed-file list. `scenarios/results/events.log`
was tracked and unchanged. The Python cache files were not removed and must
not be included in any commit.

The repository pull request/merge state is outside this handoff; Phase 2 did
not merge, rebase, or force-push.

## 7. Architecture impact

- **Docker Compose:** added optional authenticated relay wiring and read-only
  secret mounts; no host port is published for the relay. The other monitoring
  services and volumes were not redesigned.
- **Vagrant VM:** the disk scenario's guest-side helper uses the default
  `/vagrant` synced-folder path. The Vagrantfile has no custom synced-folder
  override, but actual guest path and commands were not live-tested.
- **Prometheus:** scrape configuration, TSDB data, and alert rules were not
  changed.
- **Alertmanager:** its default receiver remains in
  `config/alertmanager.yml`; an alternative relay receiver example was added.
  The example was not loaded or parser-validated.
- **Grafana:** dashboards and provisioning were not changed in Phase 2.
- **Telegram relay:** optional Compose-profile service; authentication,
  request handling, API result semantics, and event logging were hardened.
- **Experiment runner:** now orchestrates safer Compose startup/cleanup and
  run-specific output naming.
- **Intelligence modules:** readiness, benchmark, capacity, SLO, health, and
  CloudWatch module implementations were not changed. The runner still calls
  these existing modules; they remain separate from the Phase 2 safety helpers.

## 8. Phase 3 preparation

Phase 3 has not started. Recommended sequence:

1. Close Phase 2 review gaps with offline tests for runner successful
   orchestration, cleanup after startup failure, and runner-level SIGINT and
   SIGTERM; validate the relay sample with the Alertmanager parser when
   available. Correct the network-boundary wording and add a wrong
   `Content-Type` response test.
2. Define stable input/output contracts for Prometheus readiness,
   run-scoped benchmark results, capacity forecast/actual series, SLO/error
   budget, and evidence-based Health Assessment.
3. Integrate the modules in that order and preserve “insufficient data” versus
   measured results; ensure forecast panels remain visually distinct from
   actual metrics.
4. Build Grafana dashboards for each module, then a Local Lab overview that
   combines host/service health, targets, benchmarks, capacity, SLO, and
   health evidence.
5. Add an AWS Cloud overview only for configured EC2/CloudWatch metrics, with
   explicit region/instance identity and no simulated values represented as
   real.
6. Add Alertmanager operational visibility: firing/resolved state, delivery
   event states, and separately named detection versus relay/API latency.
7. Test dashboards and integrations with offline fixtures first. Any live
   Vagrant, Docker workload, Telegram, or AWS verification requires the
   appropriate explicit authorization and credentials.

**Handoff status:** Phase 2 code and offline checks are present. Live integration
remains unverified, and the runner test-coverage/documentation items above
should be considered during final review. Do not treat this report as evidence
that Phase 3 is complete.
