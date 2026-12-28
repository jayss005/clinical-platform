"use strict";

const TABLE_DESCRIPTIONS = {
  patients: "Pseudonymised patient records with shifted birth and death dates",
  conditions: "Diagnoses with shifted start/stop dates and age at diagnosis",
  medications: "Prescriptions mapped to generic drug names with age at start",
  observations: "Numeric laboratory results with standardised units and shifted dates",
};

const PROCESSING_OPERATIONS = [
  {
    id: "dates",
    title: "Date Validation",
    operation: "Checks calendar dates, removes impossible or future dates, and drops events dated before birth.",
    reason: "Prevents invalid calendar dates (such as Feb 30) or pre-birth events from distorting age and timeline calculations.",
    reasons: ["impossible date", "impossible birth date", "dated before birth", "impossible death date blanked"],
    actionLabel: "rejected",
  },
  {
    id: "drugs",
    title: "Generic Drug-Name Mapping",
    operation: "Maps prescription codes to standardised generic medication names (such as metformin); unmapped codes fall back to the lowercase description.",
    reason: "Ensures branded or formulation-specific prescriptions resolve to consistent generic names for cohort queries.",
    reasons: ["drug code not in map, description used as name"],
    actionLabel: "fallback",
  },
  {
    id: "labs",
    title: "Laboratory Unit Standardisation",
    operation: "Corrects mislabelled Globulin g/L to g/dL, standardises eGFR and enzyme unit labels, converts HbA1c mmol/mol to %, and rejects mismatched units.",
    reason: "Distinguishes unit-label corrections from true numeric conversions so threshold queries compare like-for-like clinical units.",
    reasons: [
      "wrong g/L label corrected to g/dL",
      "converted g/L to g/dL",
      "converted HbA1c mmol/mol to %",
      "unit mL/min renamed to mL/min/{1.73_m2}",
      "unit [iU]/L renamed to U/L",
      "wrong or missing unit",
      "implausible HbA1c",
    ],
    actionLabel: "corrected",
  },
  {
    id: "duplicates",
    title: "Duplicate Removal",
    operation: "Identifies exact duplicate rows across each source table and removes repeated copies.",
    reason: "Prevents repeated export rows from inflating observation counts or distorting summary totals.",
    reasons: ["exact repeat"],
    actionLabel: "removed",
  },
  {
    id: "blanks",
    title: "Blank & Non-Numeric Value Handling",
    operation: "Trims extra spaces on import and rejects records missing a patient ID, clinical code, result value, or valid number on numeric tests.",
    reason: "Prevents silent matching failures and invalid numeric values in clinical threshold queries.",
    reasons: ["blank patient id", "blank code", "blank value", "numeric result is not a number"],
    actionLabel: "rejected",
  },
  {
    id: "referential",
    title: "Patient Link Validation",
    operation: "Matches every diagnosis, medication, and lab record against the cleaned patient table and excludes orphaned events.",
    reason: "Ensures events for unknown or rejected patients cannot enter the output database.",
    reasons: ["unknown or rejected patient"],
    actionLabel: "rejected",
  },
  {
    id: "stop_dates",
    title: "Invalid Medication Stop-Date Handling",
    operation: "Clears unparseable or out-of-order stop dates while keeping the medication record and its valid start date.",
    reason: "Preserves valid prescription start dates needed for first-metformin analysis instead of discarding the entire record.",
    reasons: ["impossible STOP date blanked"],
    actionLabel: "corrected",
  },
];

const QUERY_GUIDANCE = {
  diagnosis: "Count patients associated with a selected diagnosis.",
  drug: "Count patients with a record of the selected medication.",
  lab: "Count patients with at least one result above your selected threshold.",
  research: "Run the predefined research analysis required for this project.",
};

const FALLBACK_OPTIONS = {
  diagnoses: [{ code: "44054006", label: "Type 2 Diabetes" }],
  medications: [{ value: "metformin", label: "Metformin" }],
  labs: [{ code: "4548-4", label: "HbA1c (Hemoglobin A1c)", unit: "%" }],
};

let explorerOptions = FALLBACK_OPTIONS;

function formatNumber(value) {
  return typeof value === "number" ? value.toLocaleString("en-US") : "Not available";
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setApiStatus(ok, label) {
  const pill = document.getElementById("api-status");
  pill.className = `status-pill ${ok ? "is-ok" : "is-error"}`;
  pill.innerHTML = `<span class="status-dot" aria-hidden="true"></span><span>${escapeHtml(label)}</span>`;
}

function renderSummary(summary) {
  const tables = summary.tables || {};
  const issues = Array.isArray(summary.issues) ? summary.issues : [];

  document.getElementById("kpi-status").textContent = summary.database_ready ? "Ready" : "Unavailable";
  document.getElementById("kpi-status-note").textContent = summary.issues_available
    ? "Database & audit log verified"
    : "Database ready; audit log not found";
  document.getElementById("kpi-patients").textContent = formatNumber(tables.patients);
  document.getElementById("kpi-retained").textContent = formatNumber(summary.total_retained);

  const removedCount = issues
    .filter((item) => item.action === "removed" || item.action === "rejected")
    .reduce((acc, item) => acc + item.count, 0);
  const changedCount = issues
    .filter((item) => item.action === "changed")
    .reduce((acc, item) => acc + item.count, 0);

  if (summary.issues_available) {
    document.getElementById("kpi-removed").textContent = formatNumber(removedCount);
    const removedOnly = issues.filter((i) => i.action === "removed").reduce((a, i) => a + i.count, 0);
    const rejectedOnly = issues.filter((i) => i.action === "rejected").reduce((a, i) => a + i.count, 0);
    document.getElementById("removed-breakdown").textContent =
      `Audit log: ${formatNumber(removedOnly)} removed + ${formatNumber(rejectedOnly)} rejected = ${formatNumber(removedCount)} excluded; ${formatNumber(changedCount)} corrected & retained.`;
  } else {
    document.getElementById("kpi-removed").textContent = "Not available";
    document.getElementById("removed-breakdown").textContent = "Audit log was not found alongside the database.";
  }

  renderTables(tables);
  renderProcessingOperations(issues, summary.issues_available, tables);
  renderIssuesTable(issues, summary.issues_available);
  renderDistributionBar(summary.total_retained || 0, changedCount, removedCount);

  if (summary.privacy) {
    document.getElementById("privacy-min-count").textContent = formatNumber(summary.privacy.min_count);
    document.getElementById("privacy-history-count").textContent = formatNumber(summary.privacy.query_history_count);
  }
}

function renderTables(tables) {
  const tbody = document.getElementById("tables-tbody");
  const rows = Object.entries(tables).map(([name, count]) => `
    <tr>
      <td><code>${escapeHtml(name)}</code></td>
      <td class="text-right num"><strong>${formatNumber(count)}</strong></td>
      <td>${escapeHtml(TABLE_DESCRIPTIONS[name] || "")}</td>
    </tr>
  `);
  tbody.innerHTML = rows.length ? rows.join("") : "<tr><td colspan='3'>No table counts available.</td></tr>";
}

function renderProcessingOperations(issues, issuesAvailable, tables) {
  const container = document.getElementById("ops-grid");
  const byReason = new Map();
  for (const item of issues) {
    byReason.set(item.reason, (byReason.get(item.reason) || 0) + item.count);
  }

  container.innerHTML = PROCESSING_OPERATIONS.map((op) => {
    let total = 0;
    const matched = [];
    for (const reason of op.reasons) {
      const count = byReason.get(reason) || 0;
      total += count;
      if (count > 0) {
        matched.push(`${formatNumber(count)} (${reason})`);
      }
    }

    let badgeText = "N/A";
    let badgeClass = "badge-neutral";
    if (issuesAvailable) {
      if (total > 0) {
        badgeText = `${formatNumber(total)} ${op.actionLabel}`;
        badgeClass = op.actionLabel === "removed" || op.actionLabel === "rejected"
          ? "badge-removed"
          : "badge-changed";
      } else {
        badgeText = "No exceptions";
      }
    }

    let resultText;
    if (!issuesAvailable) {
      resultText = "Audit log not available.";
    } else if (matched.length > 0) {
      resultText = `${formatNumber(total)} ${op.actionLabel}: ${matched.join("; ")}.`;
    } else if (op.id === "drugs" && typeof tables?.medications === "number") {
      resultText = `No exceptions logged in the current dataset. All ${formatNumber(tables.medications)} retained medication records were mapped to generic names.`;
    } else {
      resultText = "No exceptions logged in the current dataset.";
    }

    return `
      <article class="op-card">
        <div class="op-header">
          <h3 class="op-title">${escapeHtml(op.title)}</h3>
          <span class="badge ${badgeClass} num">${escapeHtml(badgeText)}</span>
        </div>
        <p class="op-meta"><strong>Operation:</strong> <span>${escapeHtml(op.operation)}</span></p>
        <p class="op-meta"><strong>Reason:</strong> <span>${escapeHtml(op.reason)}</span></p>
        <p class="op-meta"><strong>Audit outcome:</strong> <span>${escapeHtml(resultText)}</span></p>
      </article>
    `;
  }).join("");
}

function renderIssuesTable(issues, issuesAvailable) {
  const tbody = document.getElementById("issues-tbody");
  if (!issuesAvailable) {
    tbody.innerHTML = "<tr><td colspan='5'>Audit log is not available.</td></tr>";
    return;
  }
  if (!issues.length) {
    tbody.innerHTML = "<tr><td colspan='5'>No exceptions recorded in the audit log.</td></tr>";
    return;
  }
  tbody.innerHTML = issues.map((item) => {
    const badgeClass = `badge-${item.action}`;
    const disposition = item.action === "changed" ? "Corrected & retained" : "Excluded from database";
    return `
      <tr>
        <td><code>${escapeHtml(item.table)}</code></td>
        <td><span class="badge ${badgeClass}">${escapeHtml(item.action)}</span></td>
        <td>${escapeHtml(item.reason)}</td>
        <td class="text-right num"><strong>${formatNumber(item.count)}</strong></td>
        <td>${escapeHtml(disposition)}</td>
      </tr>
    `;
  }).join("");
}

function renderDistributionBar(retained, changed, removed) {
  const totalSeen = retained + removed;
  if (totalSeen <= 0) {
    document.getElementById("bar-summary-text").textContent = "Not available";
    return;
  }
  const cleanRetained = Math.max(retained - changed, 0);
  const pct = (n) => ((n / totalSeen) * 100).toFixed(2);
  document.getElementById("bar-retained").style.width = `${pct(cleanRetained)}%`;
  document.getElementById("bar-changed").style.width = `${pct(changed)}%`;
  document.getElementById("bar-removed").style.width = `${pct(removed)}%`;
  document.getElementById("bar-summary-text").textContent =
    `${formatNumber(cleanRetained)} unchanged · ${formatNumber(changed)} corrected (${pct(changed)}%) · ${formatNumber(removed)} removed/rejected (${pct(removed)}%)`;
}

function populateExplorerOptions(data) {
  explorerOptions = {
    diagnoses: Array.isArray(data?.diagnoses) && data.diagnoses.length ? data.diagnoses : FALLBACK_OPTIONS.diagnoses,
    medications: Array.isArray(data?.medications) && data.medications.length ? data.medications : FALLBACK_OPTIONS.medications,
    labs: Array.isArray(data?.labs) && data.labs.length ? data.labs : FALLBACK_OPTIONS.labs,
  };

  const diagEl = document.getElementById("input-diagnosis");
  diagEl.innerHTML = explorerOptions.diagnoses
    .map((item) => `<option value="${escapeHtml(item.code)}">${escapeHtml(item.label)}</option>`)
    .join("");
  if (explorerOptions.diagnoses.some((item) => item.code === "44054006")) {
    diagEl.value = "44054006";
  }

  const drugEl = document.getElementById("input-drug");
  drugEl.innerHTML = explorerOptions.medications
    .map((item) => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`)
    .join("");
  if (explorerOptions.medications.some((item) => item.value === "metformin")) {
    drugEl.value = "metformin";
  }

  const labEl = document.getElementById("input-lab-code");
  labEl.innerHTML = explorerOptions.labs
    .map((item) => `<option value="${escapeHtml(item.code)}">${escapeHtml(item.label)}</option>`)
    .join("");
  if (explorerOptions.labs.some((item) => item.code === "4548-4")) {
    labEl.value = "4548-4";
  }

  syncSelectedMeta();
}

function getSelectedDiagnosis() {
  const code = document.getElementById("input-diagnosis").value;
  return explorerOptions.diagnoses.find((d) => d.code === code) || { code, label: code };
}

function getSelectedMedication() {
  const value = document.getElementById("input-drug").value;
  return explorerOptions.medications.find((m) => m.value === value) || { value, label: value };
}

function getSelectedLab() {
  const code = document.getElementById("input-lab-code").value;
  return explorerOptions.labs.find((l) => l.code === code) || { code, label: code, unit: "" };
}

function syncSelectedMeta() {
  const diag = getSelectedDiagnosis();
  const diagMeta = document.getElementById("diagnosis-meta");
  const diagLimited = explorerOptions.diagnoses.length === 1 ? " (only supported diagnosis in this dataset)" : "";
  diagMeta.textContent = diag.code ? `Code: ${diag.code}${diagLimited}` : "";

  const drugMeta = document.getElementById("drug-meta");
  drugMeta.textContent = explorerOptions.medications.length === 1
    ? "Generic medication name (only supported medication in this dataset)"
    : "Generic medication name";

  const lab = getSelectedLab();
  const labMeta = document.getElementById("lab-meta");
  const labLimited = explorerOptions.labs.length === 1 ? " · Only supported lab in this dataset" : "";
  labMeta.textContent = lab.code ? `LOINC code: ${lab.code} · Measurement unit: ${lab.unit || "N/A"}${labLimited}` : "";
  document.getElementById("lab-unit-badge").textContent = lab.unit || "unit";
}

async function loadDashboard() {
  try {
    const [summaryRes, researchRes, optionsRes] = await Promise.all([
      fetch("/summary"),
      fetch("/research"),
      fetch("/options"),
    ]);

    if (optionsRes.ok) {
      const optionsData = await optionsRes.json();
      populateExplorerOptions(optionsData);
    } else {
      populateExplorerOptions(FALLBACK_OPTIONS);
    }

    if (summaryRes.ok) {
      const summary = await summaryRes.json();
      renderSummary(summary);
      setApiStatus(true, "API & DuckDB Ready");
    } else {
      setApiStatus(false, `Summary HTTP ${summaryRes.status}`);
      document.getElementById("kpi-status").textContent = "Error";
    }

    if (researchRes.ok) {
      const research = await researchRes.json();
      const countText = formatNumber(research.count);
      document.getElementById("kpi-research").textContent = countText;
      document.getElementById("research-big-num").textContent = countText;
      document.getElementById("research-big-sub").textContent = "qualifying patients (verified)";
    } else {
      const err = await researchRes.json().catch(() => ({}));
      const msg = err.detail || `HTTP ${researchRes.status}`;
      document.getElementById("kpi-research").textContent = "Refused";
      document.getElementById("kpi-research-note").textContent = msg;
      document.getElementById("research-big-num").textContent = "Unavailable";
      document.getElementById("research-big-sub").textContent = msg;
    }
  } catch {
    populateExplorerOptions(FALLBACK_OPTIONS);
    setApiStatus(false, "Server Unreachable");
    document.getElementById("kpi-status").textContent = "Offline";
    document.getElementById("kpi-status-note").textContent = "Could not reach FastAPI server";
  }
}

function syncExplorerFields() {
  const kind = document.getElementById("query-kind").value;
  document.querySelectorAll("#query-form [data-for]").forEach((el) => {
    el.hidden = el.dataset.for !== kind;
  });
  document.getElementById("query-guidance").textContent = QUERY_GUIDANCE[kind] || "";
  document.getElementById("query-submit-btn").textContent =
    kind === "research" ? "Run Research Question" : "Run Query";
  syncSelectedMeta();
}

function formatThresholdWithUnit(threshold, unit) {
  if (!unit) return threshold;
  return unit === "%" ? `${threshold}%` : `${threshold} ${unit}`;
}

function buildQueryRequest() {
  const kind = document.getElementById("query-kind").value;
  if (kind === "research") {
    return {
      url: "/research",
      label: "GET /research",
      kind,
      summary: "Predefined research cohort",
      techParam: "Type 2 Diabetes (44054006), Metformin, age >= 18, HbA1c (4548-4) > 5.7%",
    };
  }
  if (kind === "diagnosis") {
    const diag = getSelectedDiagnosis();
    const qs = new URLSearchParams({ code: diag.code }).toString();
    const url = `/count/diagnosis?${qs}`;
    return {
      url,
      label: `GET ${url}`,
      kind,
      summary: `${diag.label} (Code: ${diag.code})`,
      techParam: `SNOMED code ${diag.code}`,
      diag,
    };
  }
  if (kind === "drug") {
    const drug = getSelectedMedication();
    const qs = new URLSearchParams({ name: drug.value }).toString();
    const url = `/count/drug?${qs}`;
    return {
      url,
      label: `GET ${url}`,
      kind,
      summary: `Medication: ${drug.label}`,
      techParam: `generic_name: ${drug.value}`,
      drug,
    };
  }
  const lab = getSelectedLab();
  const above = document.getElementById("input-lab-above").value.trim();
  const qs = new URLSearchParams({ code: lab.code, above }).toString();
  const url = `/count/lab?${qs}`;
  return {
    url,
    label: `GET ${url}`,
    kind,
    summary: `${lab.label} > ${formatThresholdWithUnit(above || "?", lab.unit)}`,
    techParam: `LOINC ${lab.code}, threshold > ${above || "?"} (${lab.unit})`,
    lab,
    above,
  };
}

function buildSuccessExplanation(req, count) {
  const countText = formatNumber(count);
  if (req.kind === "diagnosis") {
    return `${countText} patients have a recorded diagnosis of ${req.diag.label}.`;
  }
  if (req.kind === "drug") {
    return `${countText} patients have a recorded prescription for ${req.drug.label}.`;
  }
  if (req.kind === "lab") {
    const valUnit = formatThresholdWithUnit(req.above, req.lab.unit);
    return `${countText} patients had at least one ${req.lab.label} result strictly greater than ${valUnit}.`;
  }
  return `${countText} patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c result above 5.7% after their first metformin date.`;
}

async function runExplorerQuery() {
  const req = buildQueryRequest();
  const outputBox = document.getElementById("query-output");
  const resultEl = document.getElementById("query-result-text");
  const metaEl = document.getElementById("query-result-meta");
  const explainEl = document.getElementById("query-explain-text");
  const techDetails = document.getElementById("query-tech-details");
  const statusEl = document.getElementById("query-http-status");
  const endpointEl = document.getElementById("query-endpoint");
  const paramEl = document.getElementById("query-tech-param");
  const privacyEl = document.getElementById("query-tech-privacy");

  outputBox.classList.remove("is-refused");
  resultEl.textContent = "Running query\u2026";
  metaEl.textContent = req.summary;
  metaEl.hidden = false;
  explainEl.textContent = "";
  techDetails.hidden = false;
  statusEl.textContent = "Running\u2026";
  endpointEl.textContent = req.label;
  paramEl.textContent = req.techParam;
  privacyEl.textContent = "Minimum group size: 10 patients; overlap check via QueryGuard";

  try {
    const response = await fetch(req.url);
    const body = await response.json().catch(() => ({}));
    statusEl.textContent = `HTTP ${response.status}`;

    if (response.ok) {
      resultEl.textContent = `${formatNumber(body.count)} patients`;
      explainEl.textContent = buildSuccessExplanation(req, body.count);
    } else {
      outputBox.classList.add("is-refused");
      if (response.status === 403) {
        resultEl.textContent = "Result hidden to protect patient privacy";
        const detail = typeof body.detail === "string" ? body.detail.toLowerCase() : "";
        explainEl.textContent = detail.includes("fewer than")
          ? "This group contains fewer than 10 patients. The result is hidden to protect patient privacy."
          : "This result is too similar to a previous query. It is hidden to prevent comparing groups to identify individual patients.";
      } else {
        resultEl.textContent = "Please check your input";
        explainEl.textContent = req.kind === "lab"
          ? "Enter a threshold of 0 or greater in steps of 0.5 (for example, 5.5, 6.0, or 7.0)."
          : "The selected query parameters were not accepted.";
        privacyEl.textContent = "Rejected by input parameter validation before querying database";
      }
    }
  } catch {
    outputBox.classList.add("is-refused");
    statusEl.textContent = "Network Error";
    resultEl.textContent = "Unable to reach the server";
    explainEl.textContent = "Please make sure the platform server is running and try again.";
  }
}

function applyPreset(preset) {
  const kindEl = document.getElementById("query-kind");
  if (preset === "research") {
    kindEl.value = "research";
  } else if (preset === "t2d") {
    kindEl.value = "diagnosis";
    document.getElementById("input-diagnosis").value = "44054006";
  } else if (preset === "metformin") {
    kindEl.value = "drug";
    document.getElementById("input-drug").value = "metformin";
  } else if (preset === "hba1c7") {
    kindEl.value = "lab";
    document.getElementById("input-lab-code").value = "4548-4";
    document.getElementById("input-lab-above").value = "7.0";
  }
  syncExplorerFields();
  runExplorerQuery();
}

document.addEventListener("DOMContentLoaded", () => {
  populateExplorerOptions(FALLBACK_OPTIONS);

  const kindEl = document.getElementById("query-kind");
  kindEl.addEventListener("change", syncExplorerFields);
  document.getElementById("input-diagnosis").addEventListener("change", syncSelectedMeta);
  document.getElementById("input-drug").addEventListener("change", syncSelectedMeta);
  document.getElementById("input-lab-code").addEventListener("change", syncSelectedMeta);
  syncExplorerFields();

  document.getElementById("query-form").addEventListener("submit", (event) => {
    event.preventDefault();
    runExplorerQuery();
  });

  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
  });

  loadDashboard();
});
