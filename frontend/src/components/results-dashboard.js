const byId = (id) => document.getElementById(id);
function has(value) { return value !== null && value !== undefined && value !== ""; }
function text(node, value) { node.textContent = value ?? ""; }
function addListItems(list, values) {
  list.replaceChildren();
  for (const value of values) { const item = document.createElement("li"); item.textContent = typeof value === "string" ? value : JSON.stringify(value); list.append(item); }
}

export function renderResults(report, repositoryUrl) {
  byId("results-section").hidden = false;
  text(byId("result-repository"), repositoryUrl);
  const verification = report.verification || {}; const execution = report.execution || {};
  byId("outcome-card").className = `outcome-card outcome-${report.status || "inconclusive"}`;
  const outcomes = {
    reproduced: ["Bug reproduced", "A relevant failing test was supported by the execution evidence.", "✓"],
    not_reproduced: ["Not reproduced", "The generated test passed; it did not demonstrate the reported failure.", "↗"],
    inconclusive: ["Inconclusive", "The available run evidence is not sufficient to determine whether the bug reproduces.", "!"],
  };
  const outcome = outcomes[report.status] || ["Unknown result", "The API returned an unrecognized result status.", "?"];
  text(byId("outcome-title"), outcome[0]); text(byId("outcome-description"), verification.reason || outcome[1]); text(byId("outcome-icon"), outcome[2]);
  renderLimitation(execution, verification); renderAnalysis(report.analysis || {}); renderTest(report.generated_test || {}); renderExecution(execution); renderVerification(verification);
}

function renderLimitation(execution, verification) {
  const badge = byId("execution-badge"); const banner = byId("limitation-banner"); badge.hidden = true; banner.hidden = true;
  if (execution.status === "infrastructure_error") {
    badge.hidden = false; badge.className = "execution-badge is-error"; text(badge, "Infrastructure issue");
    showLimitation("Sandbox infrastructure error", "Docker or container infrastructure failed before pytest could produce a test result. This is not evidence of a bug.");
  } else if (execution.status === "dependency_error" || verification.category === "dependency_error") {
    badge.hidden = false; badge.className = "execution-badge"; text(badge, "Dependency setup issue");
    showLimitation("Dependencies could not be prepared", "The dependency installation stage failed, so pytest did not run. This is not classified as a reproduced bug.");
  } else if (execution.status === "timed_out" || verification.category === "timeout") {
    badge.hidden = false; badge.className = "execution-badge"; text(badge, "Timed out");
    showLimitation("Execution timed out", "The test exceeded its time limit. A timeout is inconclusive and does not prove the reported bug.");
  }
}
function showLimitation(title, message) { byId("limitation-banner").hidden = false; text(byId("limitation-title"), title); text(byId("limitation-copy"), message); }

function renderAnalysis(analysis) {
  text(byId("analysis-summary"), analysis.summary || "No AI summary was included in this report.");
  const confidence = byId("confidence-pill"); confidence.hidden = !has(analysis.confidence); if (!confidence.hidden) text(confidence, `${analysis.confidence} confidence`);
  byId("root-cause-wrap").hidden = !has(analysis.likely_root_cause); text(byId("root-cause"), analysis.likely_root_cause || "");
  const files = Array.isArray(analysis.affected_files) ? analysis.affected_files : []; const fileWrap = byId("affected-wrap"); fileWrap.hidden = files.length === 0;
  const fileList = byId("affected-files"); fileList.replaceChildren();
  for (const file of files) { if (!file || typeof file !== "object") continue; const li = document.createElement("li"); const path = document.createElement("code"); path.className = "file-path"; text(path, file.path || "Unknown file"); li.append(path); if (has(file.reason)) { const reason = document.createElement("span"); reason.className = "file-reason"; text(reason, file.reason); li.append(reason); } fileList.append(li); }
  const evidence = Array.isArray(analysis.evidence) ? analysis.evidence : []; byId("analysis-evidence-wrap").hidden = evidence.length === 0; addListItems(byId("analysis-evidence"), evidence);
}

function renderTest(test) {
  text(byId("test-heading"), test.name || "Regression candidate"); text(byId("test-rationale"), test.rationale || "No rationale was included in this report.");
  const relevance = byId("relevance-pill"); relevance.hidden = !has(test.relevance_status);
  if (!relevance.hidden) { text(relevance, String(test.relevance_status).replaceAll("_", " ")); relevance.className = `relevance-pill relevance-${test.relevance_status}`; }
  byId("relevance-note").hidden = !has(test.relevance_reason); text(byId("relevance-note"), test.relevance_reason || "");
  byId("code-viewer").hidden = !has(test.code); text(byId("test-code"), test.code || "");
}

function renderExecution(execution) {
  const meta = byId("execution-meta"); meta.replaceChildren();
  const chips = [];
  if (has(execution.status)) chips.push(["Status", String(execution.status).replaceAll("_", " "), `status-${execution.status}`]);
  if (has(execution.exit_code)) chips.push(["Exit", String(execution.exit_code), ""]);
  if (typeof execution.pytest_started === "boolean") chips.push(["pytest", execution.pytest_started ? "started" : "not started", ""]);
  if (has(execution.infrastructure_stage)) chips.push(["Stage", String(execution.infrastructure_stage).replaceAll("_", " "), ""]);
  if (has(execution.dependency_stage)) chips.push(["Stage", String(execution.dependency_stage).replaceAll("_", " "), ""]);
  for (const [label, value, statusClass] of chips) { const span = document.createElement("span"); span.className = `meta-chip ${statusClass}`.trim(); span.textContent = `${label}: ${value}`; meta.append(span); }
  const duration = byId("duration-pill"); duration.hidden = !has(execution.duration_seconds); if (!duration.hidden) text(duration, `${execution.duration_seconds}s`);
  const descriptions = { not_run: "Test execution was skipped because generated-test relevance needs review.", infrastructure_error: "The sandbox could not produce a pytest result.", dependency_error: "Dependency preparation failed before pytest started.", passed: "Pytest completed successfully.", failed: "Pytest returned a failing exit status. Review its output and verification evidence below.", timed_out: "The execution time limit was reached." };
  text(byId("execution-description"), descriptions[execution.status] || "");
  const stdout = typeof execution.stdout === "string" ? execution.stdout : ""; const stderr = typeof execution.stderr === "string" ? execution.stderr : "";
  byId("logs-panel").hidden = !(stdout || stderr);
  document.querySelectorAll(".log-tab").forEach((tab) => { tab.hidden = !(tab.dataset.log === "stdout" ? stdout : stderr); });
  const initialLog = execution.status === "dependency_error" && stderr ? "stderr" : (stderr && !stdout ? "stderr" : "stdout");
  setActiveLog(initialLog, execution);
}
function setActiveLog(name, execution) { document.querySelectorAll(".log-tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.log === name)); const value = execution[name]; text(byId("log-content"), typeof value === "string" && value ? value : "No output."); }
function renderVerification(verification) { text(byId("verification-status"), verification.status ? String(verification.status).replaceAll("_", " ") : "Unavailable"); text(byId("verification-reason"), verification.reason || "No verification explanation was included in this report."); addListItems(byId("verification-evidence"), Array.isArray(verification.evidence) ? verification.evidence : []); }

export function installResultControls(getExecution) {
  document.querySelectorAll(".log-tab").forEach((tab) => tab.addEventListener("click", () => setActiveLog(tab.dataset.log, getExecution())));
  byId("copy-code").addEventListener("click", async (event) => { const button = event.currentTarget; try { await navigator.clipboard.writeText(byId("test-code").textContent); button.textContent = "Copied"; setTimeout(() => { button.textContent = "Copy"; }, 1300); } catch { button.textContent = "Copy unavailable"; setTimeout(() => { button.textContent = "Copy"; }, 1500); } });
}
export function hideResults() { byId("results-section").hidden = true; }
