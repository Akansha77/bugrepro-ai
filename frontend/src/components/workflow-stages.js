const STAGES = ["clone", "analysis", "ai", "generation", "execution", "verification"];
const stageNodes = new Map(STAGES.map((name) => [name, document.querySelector(`[data-stage="${name}"]`)]));
function setState(stage, state, label) {
  const node = stageNodes.get(stage); if (!node) return;
  node.classList.remove("is-running", "is-complete", "is-failed", "is-skipped");
  if (state) node.classList.add(`is-${state}`);
  node.querySelector(".stage-state").textContent = label;
}
function setMessage(message) { document.querySelector("#progress-message").textContent = message; }

export function resetStages() { for (const stage of STAGES) setState(stage, "", "Queued"); setMessage("Stage-by-stage updates appear when the backend returns its report."); }
export function beginClone() { resetStages(); setState("clone", "running", "Running"); setMessage("Connecting to GitHub and cloning the public repository…"); }
export function beginWorkflow() {
  setState("clone", "complete", "Complete");
  for (const stage of STAGES.slice(1)) setState(stage, "", "Waiting for report");
  setMessage("The backend is running the full workflow. The API does not provide individual stage progress updates.");
}
export function showCloneFailure() {
  setState("clone", "failed", "Failed");
  for (const stage of STAGES.slice(1)) setState(stage, "", "Not started");
  setMessage("Repository cloning failed; the reproduction workflow did not start.");
}
export function showReportStages(report) {
  setState("clone", "complete", "Complete");
  setState("analysis", report.analysis ? "complete" : "skipped", report.analysis ? "Complete" : "Unavailable");
  setState("ai", report.analysis ? "complete" : "skipped", report.analysis ? "Complete" : "Unavailable");
  const generated = report.generated_test;
  setState("generation", generated ? "complete" : "skipped", generated ? "Complete" : "Unavailable");
  const execution = report.execution || {};
  const executionStatus = execution.status;
  if (!executionStatus || executionStatus === "not_run") setState("execution", "skipped", "Not run");
  else if (["infrastructure_error", "dependency_error"].includes(executionStatus)) setState("execution", "failed", executionStatus === "dependency_error" ? "Dependency error" : "Infrastructure error");
  else setState("execution", "complete", executionStatus === "timed_out" ? "Timed out" : "Complete");
  const verification = report.verification;
  if (!verification) setState("verification", "skipped", "Unavailable");
  else setState("verification", verification.status === "inconclusive" ? "skipped" : "complete", String(verification.status).replaceAll("_", " "));
  setMessage("Stages reflect fields returned in the completed API report; the backend does not stream live stage events.");
}
export function showWorkflowFailure() {
  for (const stage of STAGES.slice(1)) setState(stage, "skipped", "No report");
  setMessage("The workflow request failed before a final report was returned.");
}
