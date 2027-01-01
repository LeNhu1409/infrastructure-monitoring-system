from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIO_DIR = REPO_ROOT / "scenarios" / "vm"

SCENARIOS = {
    "cpu": {
        "name": "CPU Stress",
        "script": "01_cpu_high_vm.sh",
        "default_duration": 300,
        "min_duration": 30,
        "max_duration": 600,
        "target": "vm-web",
        "alert": "HighCpuUsage",
        "for_seconds": 120,
        "min_fault_seconds": 180,
    },
    "disk": {
        "name": "Disk Full",
        "script": "02_disk_full_vm.sh",
        "default_duration": 420,
        "min_duration": 60,
        "max_duration": 600,
        "target": "vm-db",
        "alert": "DiskSpaceLowSimulated",
        "for_seconds": 60,
        "min_fault_seconds": 90,
    },
    "service": {
        "name": "Service Down",
        "script": "03_service_down_vm.sh",
        "default_duration": 120,
        "min_duration": 30,
        "max_duration": 300,
        "target": "vm-web",
        "alert": "ServiceDown",
        "for_seconds": 30,
        "min_fault_seconds": 60,
    },
}


def get_scenario(scenario_id: str) -> dict:
    if scenario_id not in SCENARIOS:
        raise ValueError("Unknown scenario. Allowed: cpu, disk, service.")
    return SCENARIOS[scenario_id].copy()


def build_command(scenario_id: str, duration: int) -> list[str]:
    scenario = get_scenario(scenario_id)
    if isinstance(duration, bool) or not isinstance(duration, int):
        raise ValueError("duration must be an integer number of seconds")
    if not scenario["min_duration"] <= duration <= scenario["max_duration"]:
        raise ValueError(
            f"duration for {scenario_id} must be between "
            f"{scenario['min_duration']} and {scenario['max_duration']} seconds"
        )
    script = SCENARIO_DIR / scenario["script"]
    if not script.is_file():
        raise FileNotFoundError(f"Scenario script not found: {script}")
    # Service script arguments are duration, VM and systemd service. Keep these fixed.
    if scenario_id == "service":
        return ["bash", str(script), str(duration), "vm-web", "nginx"]
    return ["bash", str(script), str(duration)]


def list_scenarios() -> list[dict]:
    return [{"id": key, **value} for key, value in SCENARIOS.items()]
