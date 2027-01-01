
const API = "http://localhost:8000/api";
const scenarioNames = {
    cpu: "CPU Stress",
    disk: "Disk Full",
    service: "Service Down"
};

let polling = false;

function addEvent(message, timestamp = null) {
    const list = document.getElementById("event-list");
    if (!list) return;

    if (list.querySelector(".empty-state")) list.innerHTML = "";

    const item = document.createElement("div");
    item.className = "event-item";

    const time = document.createElement("span");
    time.className = "event-time";
    time.textContent = timestamp
        ? new Date(timestamp).toLocaleTimeString()
        : new Date().toLocaleTimeString();

    const content = document.createElement("span");
    content.className = "event-message";
    content.textContent = message;

    item.append(time, content);
    list.append(item);
}

async function request(path, options = {}) {
    const response = await fetch(`${API}${path}`, {
        ...options,
        headers: {
            "Content-Type": "application/json",
            ...(options.headers || {})
        }
    });

    const data = await response.json();

    if (!response.ok) {
        throw new Error(data.error || `HTTP ${response.status}`);
    }

    return data;
}

function setStatus(state, description, pill) {
    document.getElementById("experiment-status").textContent = state;
    document.getElementById("experiment-description").textContent = description;
    document.getElementById("status-pill").textContent = pill;

    const indicator = document.getElementById("status-indicator");
    if (indicator) {
        indicator.classList.toggle("active", pill === "RUNNING");
    }
}

// ========================================
// EXECUTION MONITOR
// ========================================

let currentExperiment = null;

function renderExecutionMonitor(experiment) {
    const panel = document.getElementById("live-experiment-monitor");
    if (!panel) return;

    const active = experiment.active;
    const last = experiment.last;

    if (!active && !last) {
        panel.hidden = true;
        return;
    }

    panel.hidden = false;

    const item = active || last;
    const running = Boolean(experiment.running && active);

    document.getElementById("live-scenario").textContent =
        item.scenario_name || "--";

    document.getElementById("live-target").textContent =
        item.target || "--";

    document.getElementById("live-duration").textContent =
        `${item.duration || "--"}s`;

    const state = running
        ? "RUNNING"
        : (item.status || "COMPLETED").toUpperCase();

    document.getElementById("execution-state").textContent = state;

    const startedAt = new Date(item.started_at).getTime();
    const elapsed = Number.isFinite(startedAt)
        ? Math.max(0, Math.floor((Date.now() - startedAt) / 1000))
        : 0;

    const duration = Number(item.duration) || 1;
    const progress = running
        ? Math.min(100, Math.round((elapsed / duration) * 100))
        : (item.status === "completed" ? 100 : 0);

    const minutes = Math.floor(elapsed / 60);
    const seconds = elapsed % 60;

    document.getElementById("live-elapsed").textContent =
        `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;

    document.getElementById("live-progress-text").textContent =
        `${progress}%`;

    document.getElementById("live-progress-bar").style.width =
        `${progress}%`;
}

function renderExecutionTimeline(events, experiment) {
    const container = document.getElementById("execution-timeline");
    if (!container) return;

    const item = experiment?.active || experiment?.last;

    if (!item) {
        container.innerHTML =
            '<div class="execution-empty">Waiting for experiment events...</div>';
        return;
    }

    const startedAt = new Date(item.started_at).getTime();

    const relevantEvents = (events || [])
        .filter(event => {
            const time = new Date(event.timestamp).getTime();
            return !Number.isFinite(startedAt) ||
                !Number.isFinite(time) ||
                time >= startedAt;
        })
        .sort((a, b) =>
            new Date(a.timestamp).getTime() -
            new Date(b.timestamp).getTime()
        );

    const findEvent = pattern =>
        relevantEvents.find(event => pattern.test(String(event.message || "")));

    const definitions = [
        {
            title: "Fault Injection",
            description: "Scenario begins generating the controlled failure.",
            pattern: /INJECT/i
        },
        {
            title: "Alert Detection",
            description: "Monitoring system records the corresponding alert.",
            pattern: /DETECTED alert=/i
        },
        {
            title: "Recovery",
            description: "Scenario cleanup and service recovery are initiated.",
            pattern: /RECOVER scenario=/i
        },
        {
            title: "Experiment Finished",
            description: "Final experiment state is recorded.",
            pattern: /RESOLVED alert=|DONE scenario=/i
        }
    ];

    const matched = definitions.map(step => findEvent(step.pattern));

    const finished = Boolean(matched[3]) ||
        ["completed", "failed", "stopped"].includes(
            String(item.status || "").toLowerCase()
        );

    const firstMissing = matched.findIndex(event => !event);

    container.innerHTML = "";

    definitions.forEach((step, index) => {
        const event = matched[index];

        let state = "WAITING";

        if (event) {
            state = "RECORDED";
        } else if (index === firstMissing && experiment.running) {
            state = "IN PROGRESS";
        } else if (finished && index === 1) {
            state = "NOT DETECTED";
        } else if (finished && index === 2) {
            state = "NOT RECORDED";
        } else if (finished && index === 3) {
            state = String(item.status || "FINISHED").toUpperCase();
        }

        const row = document.createElement("div");
        row.className = "execution-step";

        const marker = document.createElement("span");
        marker.className = "execution-step-marker";
        marker.textContent = event ? "✓" :
            state === "IN PROGRESS" ? "●" : "·";

        if (event) row.classList.add("is-complete");
        else if (state === "IN PROGRESS") row.classList.add("is-current");

        const body = document.createElement("div");
        body.className = "execution-step-body";

        const heading = document.createElement("strong");
        heading.textContent = step.title;

        const description = document.createElement("p");
        description.textContent = event
            ? event.message
            : step.description;

        const timestamp = document.createElement("small");
        timestamp.className = "execution-step-time";

        if (event?.timestamp) {
            const date = new Date(event.timestamp);
            timestamp.textContent = Number.isNaN(date.getTime())
                ? "--"
                : date.toLocaleString();
        } else {
            timestamp.textContent = "Time not recorded";
        }

        const status = document.createElement("span");
        status.className = "execution-step-status";
        status.textContent = state;

        body.append(heading, description, timestamp);
        row.append(marker, body, status);
        container.append(row);
    });
}

// ========================================
// STATUS + PER-SCENARIO STOP BUTTONS
// ========================================

async function refreshStatus() {
    const data = await request("/status");
    const experiment = data.experiment;
    currentExperiment = experiment;

    renderExecutionMonitor(experiment);

    if (experiment.running && experiment.active) {
        setStatus(
            `${experiment.active.scenario_name} is running`,
            `Target: ${experiment.active.target} · ${experiment.active.duration}s`,
            "RUNNING"
        );
    } else if (experiment.last) {
        setStatus(
            `Last experiment: ${experiment.last.scenario_name}`,
            `Finished with exit code ${experiment.last.exit_code}`,
            experiment.last.status.toUpperCase()
        );
    } else {
        setStatus(
            "No experiments running — system nominal",
            "Awaiting fault injection...",
            "ALL CLEAR"
        );
    }

    // Use the exact scenario identifier returned by the backend.
    const activeScenarioKey = experiment.active?.scenario_id || null;

    // Hide Activate on the active card and disable other scenarios.
    document.querySelectorAll("[data-scenario]").forEach(button => {
        const isActive = experiment.running &&
            activeScenarioKey === button.dataset.scenario;

        button.disabled = experiment.running;
        button.hidden = Boolean(isActive);
    });

    // Show Stop only on the active scenario card.
    document.querySelectorAll("[data-stop-scenario]").forEach(button => {
        const isActive = experiment.running &&
            activeScenarioKey === button.dataset.stopScenario;

        button.hidden = !isActive;
        button.disabled = !isActive;
        button.textContent = isActive ? "Stop" : "Stop";
    });
}

// ========================================
// EVENT LOG + RESULTS
// ========================================

async function refreshEvents() {
    const data = await request("/experiments/events");
    const list = document.getElementById("event-list");

    if (!list) return;

    renderExecutionTimeline(data.events, currentExperiment);

    const wasAtTop = list.scrollTop <= 20;
    const previousScrollTop = list.scrollTop;

    list.innerHTML = "";

    if (!data.events.length) {
        list.innerHTML =
            '<div class="empty-state">No experiment events recorded yet.</div>';
        return;
    }

    data.events.slice(0, 40).forEach(event => {
        addEvent(event.message, event.timestamp);
    });

    list.scrollTop = wasAtTop ? 0 : previousScrollTop;
}

async function refreshResults() {
    const data = await request("/experiments/results");

    document.getElementById("detection-latency").textContent =
        data.available && data.detection_latency_seconds !== null
            ? `${data.detection_latency_seconds}s`
            : "--";

    document.getElementById("recovery-latency").textContent =
        data.available && data.recovery_latency_seconds !== null
            ? `${data.recovery_latency_seconds}s`
            : "--";

    document.getElementById("alert-status").textContent =
        !data.available
            ? "--"
            : data.resolved
                ? "RESOLVED"
                : data.detected
                    ? "DETECTED"
                    : "NOT DETECTED";
}

async function refreshAll() {
    if (polling) return;

    polling = true;

    try {
        await Promise.all([
            refreshStatus(),
            refreshEvents(),
            refreshResults()
        ]);
    } catch (error) {
        setStatus(
            "Controller unavailable",
            error.message,
            "OFFLINE"
        );
    } finally {
        polling = false;
    }
}

// ========================================
// ACTIVATE SCENARIOS
// ========================================

document.querySelectorAll("[data-scenario]").forEach(button => {
    button.addEventListener("click", async () => {
        const scenario = button.dataset.scenario;

        if (!scenarioNames[scenario]) return;

        const defaults = {
            cpu: 300,
            disk: 420,
            service: 120
        };

        const durationInput = window.prompt(
            `Duration for ${scenarioNames[scenario]} (seconds):`,
            String(defaults[scenario])
        );

        if (durationInput === null) return;

        const duration = Number(durationInput);

        if (!Number.isInteger(duration) || duration <= 0) {
            alert("Duration must be a positive whole number of seconds.");
            return;
        }

        button.disabled = true;

        try {
            await request("/experiments/start", {
                method: "POST",
                body: JSON.stringify({ scenario, duration })
            });

            await refreshAll();
        } catch (error) {
            alert(`Could not start experiment: ${error.message}`);
        } finally {
            button.disabled = false;
            await refreshAll();
        }
    });
});

// ========================================
// STOP INDIVIDUAL SCENARIO
// ========================================

document.querySelectorAll("[data-stop-scenario]").forEach(button => {
    button.addEventListener("click", async () => {
        const scenario = button.dataset.stopScenario;

        if (!scenarioNames[scenario]) return;

        const confirmed = confirm(
            `Stop ${scenarioNames[scenario]} and run its recovery cleanup?`
        );

        if (!confirmed) return;

        button.disabled = true;
        button.textContent = "Stopping...";

        try {
            const result = await request("/experiments/stop", {
                method: "POST",
                body: "{}"
            });

            alert(
                result.message ||
                `${scenarioNames[scenario]} stop requested.`
            );
        } catch (error) {
            alert(
                `Could not stop ${scenarioNames[scenario]}: ${error.message}`
            );
        } finally {
            await refreshAll();
        }
    });
});

// ========================================
// CLEAR ALL
// ========================================

document.getElementById("clear-button")?.addEventListener(
    "click",
    async () => {
        if (!confirm(
            "Stop the active experiment? Its scenario cleanup will run through the existing script."
        )) return;

        try {
            const result = await request("/experiments/stop", {
                method: "POST",
                body: "{}"
            });

            alert(result.message);
        } catch (error) {
            alert(`Stop failed: ${error.message}`);
        }

        await refreshAll();
    }
);

// ========================================
// VIEW RESULTS
// ========================================

document.getElementById("results-button")?.addEventListener(
    "click",
    () => {
        document.getElementById("results")
            ?.scrollIntoView({ behavior: "smooth" });
    }
);

// Initial load + polling every 3 seconds.
refreshAll();
setInterval(refreshAll, 3000);
