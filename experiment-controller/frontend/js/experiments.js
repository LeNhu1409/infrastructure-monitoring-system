"use strict";

const API_BASE = "http://localhost:8000/api";
const REFRESH_INTERVAL = 5000;

let experiments = [];
let selectedExperimentId = null;
let activeExperiment = null;

const $ = id => document.getElementById(id);

function formatDate(value) {
    if (!value) return "--";

    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;

    return date.toLocaleString("vi-VN", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit"
    });
}

function getField(message, key) {
    const match = message.match(
        new RegExp("(?:^|\\s)" + key + "=([^\\s]+)")
    );
    return match ? match[1] : null;
}

function getScenarioInfo(message) {
    const scenario = getField(message, "scenario");

    const names = {
        cpu_high: ["cpu", "CPU Stress"],
        disk_full: ["disk", "Disk Full"],
        service_down: ["service", "Service Down"]
    };

    const result = names[scenario];

    return result
        ? { id: result[0], name: result[1] }
        : { id: "unknown", name: scenario || "Unknown" };
}

function classifyEvent(message) {
    if (message.startsWith("INJECT ")) return "inject";
    if (/(^|\s)NOT_DETECTED alert=/.test(message)) return "not_detected";
    if (/(^|\s)DETECTED alert=/.test(message)) return "detected";
    if (message.startsWith("RECOVER ")) return "recover";
    if (message.startsWith("RESOLVED ")) return "resolved";
    if (message.startsWith("RESOLUTION_NOT_APPLICABLE ")) return "resolution_na";
    if (message.startsWith("DONE ")) return "done";
    if (message.startsWith("ERROR ")) return "error";
    return "other";
}

function buildExperiments(events) {
    const ordered = [...events].sort(
        (a, b) => new Date(a.timestamp) - new Date(b.timestamp)
    );

    const records = [];
    let current = null;

    for (const event of ordered) {
        const message = event.message || "";
        const type = classifyEvent(message);

        if (type === "inject") {
            const scenario = getScenarioInfo(message);

            current = {
                id: event.timestamp + "_" + scenario.id,
                scenarioId: scenario.id,
                scenarioName: scenario.name,
                target: getField(message, "vm") || "--",
                injectionTime: event.timestamp,
                duration: getField(message, "duration") || "--",
                alert: null,
                detectionTime: null,
                recoveryTime: null,
                resolveTime: null,
                events: [event],
                status: "incomplete",
                detected: false,
                resolved: false,
                completed: false,
                error: false
            };

            records.push(current);
            continue;
        }

        if (!current) continue;

        current.events.push(event);

        switch (type) {
            case "detected":
                current.detected = true;
                current.detectionTime =
                    getField(message, "detection_time") || "--";
                current.alert = getField(message, "alert");
                break;

            case "not_detected":
                current.detectionTime = "Not detected";
                current.alert = getField(message, "alert");
                break;

            case "recover":
                current.recoveryTime = event.timestamp;
                break;

            case "resolved":
                current.resolved = true;
                current.resolveTime =
                    getField(message, "resolve_time") || "--";
                current.alert = getField(message, "alert");
                break;

            case "done":
                current.completed = true;
                break;

            case "error":
                current.error = true;
                break;
        }
    }

    return records.reverse();
}

function syncActiveExperiment(statusData) {
    activeExperiment = statusData.experiment?.active || null;

    if (!activeExperiment) return;

    const active = activeExperiment;

    const record = experiments.find(item =>
        item.scenarioId === active.scenario_id &&
        Math.abs(
            new Date(item.injectionTime).getTime() -
            new Date(active.started_at).getTime()
        ) < 120000
    );

    if (record) {
        record.status = "running";
        record.target = active.target || record.target;
        record.duration = active.duration
            ? active.duration + "s"
            : record.duration;
        return;
    }

    const names = {
        cpu: "CPU Stress",
        disk: "Disk Full",
        service: "Service Down"
    };

    experiments.unshift({
        id: "active_" + active.started_at,
        scenarioId: active.scenario_id,
        scenarioName: active.scenario_name ||
            names[active.scenario_id] || "Unknown",
        target: active.target || "--",
        injectionTime: active.started_at,
        duration: active.duration ? active.duration + "s" : "--",
        alert: active.alert || null,
        detectionTime: null,
        recoveryTime: null,
        resolveTime: null,
        events: [],
        status: "running",
        detected: false,
        resolved: false,
        completed: false,
        error: false
    });
}

function updateStatuses() {
    for (const record of experiments) {
        if (record.status === "running") continue;

        if (record.error) {
            record.status = "incomplete";
        } else if (record.completed) {
            record.status = "completed";
        } else {
            record.status = "incomplete";
        }
    }
}

function statusLabel(status) {
    return {
        completed: "COMPLETED",
        running: "RUNNING",
        incomplete: "INCOMPLETE"
    }[status] || "UNKNOWN";
}

function renderOverview() {
    $("total-count").textContent = String(experiments.length).padStart(2, "0");

    $("completed-count").textContent = String(
        experiments.filter(item => item.status === "completed").length
    ).padStart(2, "0");

    $("incomplete-count").textContent = String(
        experiments.filter(item => item.status === "incomplete").length
    ).padStart(2, "0");

    $("running-count").textContent = String(
        experiments.filter(item => item.status === "running").length
    ).padStart(2, "0");
}

function renderTable() {
    const container = $("experiment-table");
    const scenarioFilter = $("scenario-filter").value;
    const statusFilter = $("status-filter").value;

    const filtered = experiments.filter(item =>
        (scenarioFilter === "all" || item.scenarioId === scenarioFilter) &&
        (statusFilter === "all" || item.status === statusFilter)
    );

    container.innerHTML = "";

    if (!filtered.length) {
        container.innerHTML =
            '<div class="empty-cell">No experiment records found.</div>';
    }

    for (const record of filtered) {
        const card = document.createElement("div");
        card.className = "experiment-row";

        if (record.id === selectedExperimentId) {
            card.classList.add("selected");
        }

        const main = document.createElement("div");
        main.className = "experiment-main";

        const title = document.createElement("div");
        title.className = "experiment-title";
        title.textContent = record.scenarioName;

        const meta = document.createElement("div");
        meta.className = "experiment-meta";

        const target = document.createElement("span");
        target.textContent = "Target: " + record.target;

        const time = document.createElement("span");
        time.textContent = formatDate(record.injectionTime);

        meta.append(target, time);
        main.append(title, meta);

        const side = document.createElement("div");
        side.className = "experiment-side";

        const badge = document.createElement("span");
        badge.className = "status-tag " + record.status;
        badge.textContent = statusLabel(record.status);

        const view = document.createElement("button");
        view.className = "view-button";
        view.textContent = "View";

        view.addEventListener("click", event => {
            event.stopPropagation();
            selectExperiment(record.id);
        });

        side.append(badge, view);
        card.append(main, side);

        card.addEventListener("click", () => {
            selectExperiment(record.id);
        });

        container.appendChild(card);
    }

    $("record-count").textContent =
        `Showing ${filtered.length} of ${experiments.length} records`;
}

function selectExperiment(id) {
    selectedExperimentId = id;
    renderTable();
    renderDetails();
}

function renderDetails() {
    const record = experiments.find(
        item => item.id === selectedExperimentId
    );

    if (!record) {
        $("detail-subtitle").textContent =
            "Select a record to inspect its execution.";

        $("detail-status").textContent = "NO SELECTION";
        $("detail-status").className = "status-tag neutral";

        $("detail-scenario").textContent = "--";
        $("detail-target").textContent = "--";
        $("detail-injection").textContent = "--";
        $("detail-duration").textContent = "--";
        $("detail-detection").textContent = "--";
        $("detail-recovery").textContent = "--";

        $("detail-note").textContent =
            "Select an experiment from the history list.";

        $("event-timeline").innerHTML =
            '<div class="empty-cell">Select an experiment to view events.</div>';
        return;
    }

    $("detail-subtitle").textContent =
        "Execution information and recorded events.";

    $("detail-status").textContent = statusLabel(record.status);
    $("detail-status").className = "status-tag " + record.status;

    $("detail-scenario").textContent = record.scenarioName;
    $("detail-target").textContent = record.target;
    $("detail-injection").textContent = formatDate(record.injectionTime);
    $("detail-duration").textContent = record.duration;

    $("detail-detection").textContent =
        record.detected ? record.detectionTime : "Not detected";

    $("detail-recovery").textContent =
        !record.detected
            ? "Not applicable"
            : (record.resolveTime !== null
                ? record.resolveTime
                : (record.recoveryTime
                    ? "Recovery initiated"
                    : "--"));

    let note;

    if (record.status === "running") {
        note = "Experiment is currently running.";
    } else if (record.error) {
        note = "An execution error was recorded.";
    } else if (record.completed && !record.detected) {
        note = "Scenario finished, but the expected alert was not detected.";
    } else if (record.completed && record.resolved) {
        note = "Scenario finished and the alert was resolved.";
    } else if (record.completed) {
        note = "Scenario execution finished.";
    } else {
        note = "No DONE event was recorded. This experiment may have been interrupted.";
    }

    $("detail-note").textContent = note;

    renderTimeline(record);
}

function renderTimeline(record) {
    const container = $("event-timeline");
    container.innerHTML = "";
    container.scrollTop = 0;

    const labels = {
        inject: "Fault Injection",
        detected: "Alert Detected",
        not_detected: "Alert Not Detected",
        recover: "Recovery Initiated",
        resolved: "Alert Resolved",
        resolution_na: "Resolution Not Applicable",
        done: "Experiment Finished",
        error: "Execution Error"
    };

    const descriptions = {
        inject: "Failure scenario was injected into the target.",
        detected: "Monitoring system detected the expected alert.",
        not_detected: "Expected alert was not detected within the scenario window.",
        recover: "Recovery procedure was initiated.",
        resolved: "Alert resolution was recorded.",
        resolution_na: "Alert did not fire; resolution timing is not applicable.",
        done: "Scenario execution finished.",
        error: "An execution error was recorded."
    };

    if (!record.events.length) {
        container.innerHTML =
            '<div class="empty-cell">No events recorded for this experiment.</div>';
        return;
    }

    const eventPriority = {
        inject: 1,
        detected: 2,
        not_detected: 2,
        recover: 3,
        resolved: 4,
        resolution_na: 4,
        done: 5,
        error: 6
    };

    const orderedEvents = [...record.events].sort((a, b) => {
        const timeDiff =
            new Date(a.timestamp) - new Date(b.timestamp);

        if (timeDiff !== 0) return timeDiff;

        return (eventPriority[classifyEvent(a.message || "")] || 99)
            - (eventPriority[classifyEvent(b.message || "")] || 99);
    });

    for (const event of orderedEvents) {
        const type = classifyEvent(event.message || "");

        if (!labels[type]) continue;

        const item = document.createElement("div");
        item.className = "timeline-item " + type;

        const marker = document.createElement("div");
        marker.className = "timeline-marker";

        const content = document.createElement("div");
        content.className = "timeline-content";

        const title = document.createElement("strong");
        title.textContent = labels[type];

        const description = document.createElement("p");
        description.textContent = descriptions[type];

        const time = document.createElement("small");
        time.textContent = formatDate(event.timestamp);

        content.append(title, description, time);
        item.append(marker, content);
        container.appendChild(item);
    }
}

function renderAll() {
    renderOverview();
    renderTable();
    renderDetails();
}

async function fetchJSON(url) {
    const response = await fetch(url, { cache: "no-store" });

    if (!response.ok) {
        throw new Error("HTTP " + response.status);
    }

    return response.json();
}

async function refresh() {
    const button = $("refresh-button");
    button.disabled = true;

    try {
        const [statusData, eventsData] = await Promise.all([
            fetchJSON(API_BASE + "/status"),
            fetchJSON(API_BASE + "/experiments/events")
        ]);

        experiments = buildExperiments(
            Array.isArray(eventsData.events) ? eventsData.events : []
        );

        activeExperiment = null;
        syncActiveExperiment(statusData);
        updateStatuses();

        if (!experiments.some(item => item.id === selectedExperimentId)) {
            selectedExperimentId = experiments.length
                ? experiments[0].id
                : null;
        }

        renderAll();

    } catch (error) {
        console.error("Experiment Manager refresh failed:", error);

        $("record-count").textContent =
            "Unable to load experiment data. Check Backend API and Console.";

        $("experiment-table").innerHTML =
            '<div class="empty-cell">Failed to load experiment records.</div>';
    } finally {
        button.disabled = false;
    }
}

$("refresh-button").addEventListener("click", refresh);
$("scenario-filter").addEventListener("change", renderTable);
$("status-filter").addEventListener("change", renderTable);

refresh();
setInterval(refresh, REFRESH_INTERVAL);
