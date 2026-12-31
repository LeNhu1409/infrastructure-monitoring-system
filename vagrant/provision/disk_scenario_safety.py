#!/usr/bin/env python3
"""Own and safely clean up the disk-full scenario's VM resources."""

import argparse
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class SafetyError(RuntimeError):
    pass


@dataclass(frozen=True)
class ResourcePaths:
    lock: Path
    mountpoint: Path
    image: Path
    metric: Path

    @property
    def fill_file(self):
        return self.mountpoint / "fill.bin"

    @property
    def state_file(self):
        return self.lock / "state.json"


DEFAULT_PATHS = ResourcePaths(
    lock=Path("/run/lock/hkdn-disk-scenario"),
    mountpoint=Path("/mnt/hkdn-small-disk"),
    image=Path("/tmp/hkdn-small-disk.img"),
    metric=Path("/var/lib/prometheus/node-exporter/hkdn_disk.prom"),
)
IMAGE_SIZE_BYTES = 200 * 1024 * 1024
_requested_signal = None


def _exists(path):
    return os.path.lexists(path)


def _identity(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise SafetyError(f"refusing symlink resource: {path}")
    if stat.S_ISREG(info.st_mode):
        kind = "file"
    elif stat.S_ISDIR(info.st_mode):
        kind = "directory"
    else:
        raise SafetyError(f"refusing non-file resource: {path}")
    return {"device": info.st_dev, "inode": info.st_ino, "kind": kind}


def _matches_identity(path, expected, label):
    if not _exists(path):
        return False
    if expected is None or _identity(path) != expected:
        raise SafetyError(f"{label} ownership cannot be verified; leaving it untouched")
    return True


def _save_state(paths, state):
    temporary = paths.lock / f".state-{state['run_id']}.tmp"
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(state, output, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, paths.state_file)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise


def _load_state(paths, run_id):
    if not _exists(paths.lock):
        return None
    lock_identity = _identity(paths.lock)
    if lock_identity["kind"] != "directory":
        raise SafetyError("scenario lock is not a directory; refusing cleanup")
    try:
        state = json.loads(paths.state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SafetyError("scenario ownership record is unreadable; refusing cleanup") from exc
    if state.get("run_id") != run_id or state.get("lock_identity") != lock_identity:
        raise SafetyError("scenario ownership record does not match this run")
    return state


def _release_empty_claim(paths, state):
    if state["resources"]:
        raise SafetyError("cannot release a claim that owns resources")
    current = _load_state(paths, state["run_id"])
    if current != state:
        raise SafetyError("scenario claim changed; refusing to release it")
    paths.state_file.unlink()
    paths.lock.rmdir()


def claim_resources(run_id, paths=DEFAULT_PATHS):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,80}", run_id):
        raise SafetyError("invalid scenario run ID")
    try:
        paths.lock.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise SafetyError("another or incomplete disk scenario owns the lock") from exc

    state = {
        "run_id": run_id,
        "lock_identity": _identity(paths.lock),
        "resources": {},
        "loop_device": None,
    }
    try:
        _save_state(paths, state)
        conflicts = [str(path) for path in (paths.image, paths.mountpoint, paths.metric)
                     if _exists(path)]
        if conflicts:
            _release_empty_claim(paths, state)
            raise SafetyError(
                "pre-existing scenario path(s); refusing to alter them: "
                + ", ".join(conflicts)
            )
    except BaseException:
        if _exists(paths.lock):
            try:
                current = _load_state(paths, run_id)
                if current is not None and not current["resources"]:
                    _release_empty_claim(paths, current)
            except SafetyError:
                pass
        raise
    return state


def _run(command, runner):
    try:
        result = runner(command, check=False, capture_output=True, text=True)
    except OSError as exc:
        raise SafetyError(f"could not run {command[0]}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        raise SafetyError(
            f"{command[0]} failed with status {result.returncode}"
            + (f": {detail}" if detail else "")
        )
    return result.stdout.strip()


def _find_mount_source(path, runner):
    result = runner(
        ["findmnt", "--noheadings", "--raw", "--output", "SOURCE",
         "--mountpoint", str(path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode == 1 and not result.stdout.strip():
        return None
    if result.returncode:
        raise SafetyError("could not verify whether the scenario mountpoint is mounted")
    return result.stdout.strip()


def _loop_backing_file(device, runner):
    return _run(
        ["losetup", "--noheadings", "--output", "BACK-FILE", device],
        runner,
    )


def _associated_loops(image, runner):
    output = _run(
        ["losetup", "--list", "--noheadings", "--output", "NAME,BACK-FILE",
         "--associated", str(image)],
        runner,
    )
    pairs = []
    for line in output.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            raise SafetyError("could not parse loop-device ownership")
        pairs.append((parts[0], parts[1]))
    return pairs


def _verify_mounted_image(paths, state, runner):
    source = _find_mount_source(paths.mountpoint, runner)
    if source is None:
        return None
    image_identity = state["resources"].get("image")
    if not _matches_identity(paths.image, image_identity, "scenario image"):
        raise SafetyError("mounted scenario image is missing or not owned")
    if not state["resources"].get("mountpoint"):
        raise SafetyError("mountpoint ownership is not recorded; refusing to unmount")
    backing = _loop_backing_file(source, runner)
    if os.path.realpath(backing) != os.path.realpath(paths.image):
        raise SafetyError("mount source is not the image created by this scenario")
    return source


def _create_owned_file(paths, state, key, path, mode=0o600):
    resources = state["resources"]
    if key in resources:
        _matches_identity(path, resources[key], key)
        return None
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, mode)
    resources[key] = _identity(path)
    _save_state(paths, state)
    return descriptor


def _create_image(paths, state, runner, image_size_bytes):
    descriptor = _create_owned_file(paths, state, "image", paths.image)
    if descriptor is not None:
        try:
            os.ftruncate(descriptor, image_size_bytes)
        finally:
            os.close(descriptor)
    if not state.get("image_formatted"):
        _run(["mkfs.ext4", "-q", "-F", "-m", "0", str(paths.image)], runner)
        state["image_formatted"] = True
        _save_state(paths, state)


def _create_mountpoint(paths, state):
    resources = state["resources"]
    if "mountpoint" in resources:
        _matches_identity(paths.mountpoint, resources["mountpoint"], "mountpoint")
        return
    paths.mountpoint.mkdir(mode=0o755)
    resources["mountpoint"] = _identity(paths.mountpoint)
    _save_state(paths, state)


def _mount_image(paths, state, runner):
    source = _find_mount_source(paths.mountpoint, runner)
    if source is None:
        _run(["mount", "-o", "loop", str(paths.image), str(paths.mountpoint)], runner)
        source = _find_mount_source(paths.mountpoint, runner)
    if source is None:
        raise SafetyError("mount command returned without a verifiable mount")
    backing = _loop_backing_file(source, runner)
    if os.path.realpath(backing) != os.path.realpath(paths.image):
        raise SafetyError("mountpoint is not backed by this scenario's image")
    state["loop_device"] = source
    _save_state(paths, state)


def _create_fill_file(paths, state, runner):
    _verify_mounted_image(paths, state, runner)
    descriptor = _create_owned_file(paths, state, "fill_file", paths.fill_file)
    if descriptor is not None:
        os.close(descriptor)
    if not state.get("fill_complete"):
        size = int(shutil.disk_usage(paths.mountpoint).total * 0.92)
        if size < 1:
            raise SafetyError("scenario filesystem reports no usable capacity")
        _run(["fallocate", "-l", str(size), str(paths.fill_file)], runner)
        state["fill_complete"] = True
        _save_state(paths, state)


def _create_metric(paths, state, runner):
    _verify_mounted_image(paths, state, runner)
    usage = shutil.disk_usage(paths.mountpoint)
    percent = int(usage.used * 100 / usage.total)
    descriptor = _create_owned_file(paths, state, "metric", paths.metric, mode=0o644)
    if descriptor is None:
        return
    with os.fdopen(descriptor, "w", encoding="ascii") as output:
        output.write(f"hkdn_sim_disk_used_percent {percent}\n")
        output.flush()
        os.fsync(output.fileno())


def _verify_all_resources(paths, state, runner):
    resources = state["resources"]
    source = _verify_mounted_image(paths, state, runner)
    for key, path in (
        ("image", paths.image),
        ("metric", paths.metric),
    ):
        if _exists(path) and not _matches_identity(path, resources.get(key), key):
            raise SafetyError(f"{key} ownership cannot be verified")
    if _exists(paths.mountpoint) and "mountpoint" not in resources:
        raise SafetyError("unowned mountpoint exists; refusing cleanup")
    if source is None and _exists(paths.mountpoint):
        _matches_identity(paths.mountpoint, resources.get("mountpoint"), "mountpoint")
    if source is not None and "fill_file" in resources and _exists(paths.fill_file):
        _matches_identity(paths.fill_file, resources["fill_file"], "fill file")

    loops = _associated_loops(paths.image, runner) if _exists(paths.image) else []
    allowed = {state.get("loop_device"), source} - {None}
    for device, backing in loops:
        if os.path.realpath(backing) != os.path.realpath(paths.image):
            raise SafetyError("loop device points to an unexpected backing file")
        if device not in allowed:
            raise SafetyError("unrecognized loop device uses the scenario image")
        mounted_targets = runner(
            ["findmnt", "--noheadings", "--raw", "--output", "TARGET",
             "--source", device],
            check=False,
            capture_output=True,
            text=True,
        )
        if mounted_targets.returncode == 0:
            targets = {line.strip() for line in mounted_targets.stdout.splitlines()
                       if line.strip()}
            if targets - {str(paths.mountpoint)}:
                raise SafetyError("scenario loop device is mounted elsewhere")
        elif mounted_targets.returncode != 1:
            raise SafetyError("could not verify loop-device mount usage")
    return source, loops


def cleanup_resources(run_id, paths=DEFAULT_PATHS, runner=subprocess.run):
    state = _load_state(paths, run_id)
    if state is None:
        return
    source, loops = _verify_all_resources(paths, state, runner)

    if source is not None:
        _run(["umount", str(paths.mountpoint)], runner)
        if _find_mount_source(paths.mountpoint, runner) is not None:
            raise SafetyError("mountpoint remains mounted; leaving image and lock intact")

    if _exists(paths.fill_file) and "fill_file" in state["resources"]:
        _matches_identity(paths.fill_file, state["resources"]["fill_file"], "fill file")
        paths.fill_file.unlink()

    remaining_loops = _associated_loops(paths.image, runner) if _exists(paths.image) else []
    for device, backing in remaining_loops:
        if (device, backing) not in loops:
            raise SafetyError("an unrecognized loop device appeared during cleanup")
        _run(["losetup", "--detach", device], runner)
    if _exists(paths.image):
        remaining = _associated_loops(paths.image, runner)
        if remaining:
            raise SafetyError("scenario image is still attached to a loop device")

    if _exists(paths.metric):
        _matches_identity(paths.metric, state["resources"].get("metric"), "metric")
        paths.metric.unlink()
    if _exists(paths.mountpoint):
        _matches_identity(paths.mountpoint, state["resources"].get("mountpoint"),
                          "mountpoint")
        paths.mountpoint.rmdir()
    if _exists(paths.image):
        _matches_identity(paths.image, state["resources"].get("image"), "image")
        paths.image.unlink()

    current = _load_state(paths, run_id)
    if current != state:
        raise SafetyError("ownership state changed during cleanup")
    temporary = paths.lock / f".state-{run_id}.tmp"
    if _exists(temporary):
        try:
            temp_state = json.loads(temporary.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SafetyError("incomplete ownership update remains; refusing to remove it") from exc
        if temp_state.get("run_id") != run_id:
            raise SafetyError("temporary ownership record belongs to another run")
        temporary.unlink()
    paths.state_file.unlink()
    paths.lock.rmdir()


def prepare_resources(run_id, paths=DEFAULT_PATHS, runner=subprocess.run,
                      image_size_bytes=IMAGE_SIZE_BYTES):
    state = _load_state(paths, run_id)
    if state is None:
        raise SafetyError("scenario resources have not been claimed")
    try:
        _create_image(paths, state, runner, image_size_bytes)
        _create_mountpoint(paths, state)
        _mount_image(paths, state, runner)
        _create_fill_file(paths, state, runner)
        _create_metric(paths, state, runner)
    except BaseException:
        try:
            cleanup_resources(run_id, paths, runner)
        except Exception as cleanup_error:
            print(f"ownership-checked cleanup failed: {cleanup_error}", file=sys.stderr)
        raise


def _handle_signal(signum, _frame):
    global _requested_signal
    _requested_signal = signum
    raise KeyboardInterrupt(f"signal {signum}")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("claim", "prepare", "cleanup"))
    parser.add_argument("run_id")
    args = parser.parse_args(argv)
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        print("disk scenario safety helper must run as root", file=sys.stderr)
        return 2
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, _handle_signal)
    try:
        if args.action == "claim":
            claim_resources(args.run_id)
        elif args.action == "prepare":
            prepare_resources(args.run_id)
        else:
            cleanup_resources(args.run_id)
    except KeyboardInterrupt:
        if _exists(DEFAULT_PATHS.lock):
            try:
                cleanup_resources(args.run_id)
            except Exception as exc:
                print(f"ownership-checked cleanup failed: {exc}", file=sys.stderr)
        return 128 + (_requested_signal or signal.SIGINT)
    except (OSError, SafetyError, subprocess.SubprocessError) as exc:
        print(f"disk scenario safety error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
