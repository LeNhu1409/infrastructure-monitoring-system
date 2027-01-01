"use strict";

const API_URL = "http://localhost:8000/api/experiments/evaluation";

let evaluationData = null;

const $ = id => document.getElementById(id);

function number(value, digits = 0) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) {
        return "--";
    }
    return Number(value).toFixed(digits);
}

function formatTime(value) {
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

function escapeHTML(value) {
    return String(value ?? "--").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[char]);
}

function formatSeconds(value) {
    return value === null || value === undefined
        ? "--"
        : `${number(value, 2)}s`;
}

function renderOverview(data) {
    const summary = data.summary;

    $("total-experiments").textContent = summary.total_experiments;
    $("detection-rate").textContent = `${number(summary.detection_rate, 2)}%`;
    $("detection-latency").textContent =
        formatSeconds(summary.average_detection_latency_seconds);
    $("recovery-latency").textContent =
        formatSeconds(summary.average_recovery_latency_seconds);

    $("detection-sample").textContent =
        `${summary.detected}/${summary.evaluated} faults · spikes: ` +
        `${summary.spikes.false_alarms} false alarm, ` +
        `${summary.spikes.verified_silent} silent, ` +
        `${summary.spikes.unverified} unverified`;

    $("quality-completed").textContent = summary.completed;
    $("quality-incomplete").textContent = summary.incomplete;
    $("quality-ambiguous").textContent = summary.ambiguous;

    const unknown = data.scenarios.reduce(
        (sum, item) => sum + (item.unknown || 0), 0
    );
    $("quality-unknown").textContent = unknown;
}

function renderScenarios(scenarios) {
    const container = $("scenario-comparison");

    if (!scenarios.length) {
        container.innerHTML = '<div class="empty-cell">No scenario data available.</div>';
        return;
    }

    container.innerHTML = scenarios.map(item => {
        const hasRate = item.detection_rate !== null;
        const rate = Number(item.detection_rate || 0);
        const color = rate >= 80 ? "var(--green)" :
            rate >= 50 ? "var(--blue)" : "var(--red)";

        return `
            <article class="scenario-card">
                <h3>${escapeHTML(item.name)}</h3>
                <div class="scenario-rate" style="color:${color}">
                    ${hasRate ? `${number(rate, 2)}%` : "--"}
                </div>
                <div class="scenario-meta">
                    Detection rate · ${item.detected}/${item.evaluated} evaluated
                </div>
                <div class="progress-track">
                    <div class="progress-fill"
                         style="width:${Math.max(0, Math.min(100, rate))}%;background:${color}">
                    </div>
                </div>
                <div class="scenario-stats">
                    <div>
                        <span>DETECTION LATENCY</span>
                        <strong>${formatSeconds(item.average_detection_latency_seconds)}</strong>
                    </div>
                    <div>
                        <span>RECOVERY LATENCY</span>
                        <strong>${formatSeconds(item.average_recovery_latency_seconds)}</strong>
                    </div>
                    <div>
                        <span>DETECTED</span>
                        <strong>${item.detected}</strong>
                    </div>
                    <div>
                        <span>NOT DETECTED</span>
                        <strong>${item.not_detected}</strong>
                    </div>
                </div>
            </article>
        `;
    }).join("");
}

function getStatus(item) {
    if (item.ambiguous) return "ambiguous";
    if (item.completed) return "completed";
    return "incomplete";
}

function getDetection(item) {
    if (item.spike_verdict === "false_alarm") return "Spike: false alarm";
    if (item.spike_verdict === "silent") return "Spike: silent";
    if (item.spike_verdict === "unverified") return "Spike: unverified";
    if (item.kind === "borderline") return "Not scored";
    if (item.detected) return "Detected";
    if (item.not_detected) return "Not detected";
    return "Unknown";
}

function getDetectionClass(item) {
    if (item.spike_verdict === "false_alarm") return "detection-no";
    if (item.spike_verdict === "silent") return "detection-yes";
    if (item.kind !== "fault") return "detection-unknown";
    if (item.detected) return "detection-yes";
    if (item.not_detected) return "detection-no";
    return "detection-unknown";
}

function renderResults() {
    if (!evaluationData) return;

    const scenarioFilter = $("result-scenario-filter").value;
    const statusFilter = $("result-status-filter").value;

    const rows = evaluationData.experiments.filter(item => {
        const scenarioMatch =
            scenarioFilter === "all" || item.scenario_id === scenarioFilter;

        const statusMatch =
            statusFilter === "all" || getStatus(item) === statusFilter;

        return scenarioMatch && statusMatch;
    });

    $("result-count").textContent = `Showing ${rows.length} of ${evaluationData.experiments.length} records`;

    if (!rows.length) {
        $("results-body").innerHTML =
            '<tr><td colspan="7" class="empty-cell">No matching experiment records.</td></tr>';
        return;
    }

    $("results-body").innerHTML = rows.map(item => {
        const status = getStatus(item);
        const detection = getDetection(item);

        return `
            <tr>
                <td>${escapeHTML(formatTime(item.injection_time))}</td>
                <td>${escapeHTML(item.scenario)}</td>
                <td>${escapeHTML(item.target)}</td>
                <td class="${getDetectionClass(item)}">${detection}</td>
                <td>${formatSeconds(item.detection_latency_seconds)}</td>
                <td>${formatSeconds(item.recovery_latency_seconds)}</td>
                <td><span class="status-tag status-${status}">${status.toUpperCase()}</span></td>
            </tr>
        `;
    }).join("");
}

async function loadEvaluation() {
    const button = $("refresh-button");
    button.disabled = true;
    button.textContent = "↻ Loading";

    try {
        const response = await fetch(API_URL);

        if (!response.ok) {
            throw new Error(`API returned HTTP ${response.status}`);
        }

        const data = await response.json();

        if (!data.summary || !Array.isArray(data.scenarios) ||
            !Array.isArray(data.experiments)) {
            throw new Error("Invalid evaluation API response");
        }

        evaluationData = data;
        renderOverview(data);
        renderScenarios(data.scenarios);
        renderResults();
    } catch (error) {
        console.error("Evaluation loading failed:", error);

        $("scenario-comparison").innerHTML =
            '<div class="empty-cell">Unable to load evaluation data. Check the backend API.</div>';

        $("results-body").innerHTML =
            '<tr><td colspan="7" class="empty-cell">Unable to load experiment results.</td></tr>';
    } finally {
        button.disabled = false;
        button.textContent = "↻ Refresh";
    }
}

$("refresh-button").addEventListener("click", loadEvaluation);
$("result-scenario-filter").addEventListener("change", renderResults);
$("result-status-filter").addEventListener("change", renderResults);

loadEvaluation();
