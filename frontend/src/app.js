import { ApiError, cloneRepository, reproduceBug } from "./api.js";
import { createSubmissionForm } from "./components/submission-form.js";
import { createRetrySession } from "./components/retry-session.mjs";
import { beginClone, beginWorkflow, resetStages, showCloneFailure, showReportStages, showWorkflowFailure } from "./components/workflow-stages.js";
import { installResultControls, renderResults } from "./components/results-dashboard.js";

let currentExecution = {}; let lastCloneId = null;
const errorBanner = document.querySelector("#error-banner");
const formApi = createSubmissionForm({ onSubmit: (input) => runSession.submit(input) });
installResultControls(() => currentExecution);
document.querySelector("#dismiss-error").addEventListener("click", () => { errorBanner.hidden = true; });
document.querySelector("#retry-button").addEventListener("click", () => { const state = runSession.getState(); if (!state.running && state.input) { formApi.setValues(state.input); runSession.retry(); } });
document.querySelector("#new-run-button").addEventListener("click", () => { errorBanner.hidden = true; resetStages(); formApi.clear(); formApi.focus(); window.scrollTo({ top: 0, behavior: "smooth" }); });

const retryButton = document.querySelector("#retry-button");
const runSession = createRetrySession(executeRun, (state) => {
  formApi.setLoading(state.running);
  retryButton.hidden = state.running || !state.error?.retryable;
  if (state.running) { errorBanner.hidden = true; return; }
  if (state.error) {
    showWorkflowFailure();
    const title = state.error.code === "provider_unavailable" || state.error.code === "provider_rate_limited"
      ? "Gemini is temporarily unavailable"
      : state.error.code === "provider_auth_error" ? "Gemini authentication failed"
        : state.error.code === "provider_configuration_error" ? "Gemini configuration needs attention"
          : state.error instanceof ApiError && state.error.status ? `Workflow request failed (HTTP ${state.error.status})` : "Workflow could not return a report";
    showError(state.error, title);
    return;
  }
  errorBanner.hidden = true;
});

async function executeRun({ repositoryUrl, bugDescription }, { retry }) {
  if (!retry) lastCloneId = null;
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (!lastCloneId) {
    beginClone();
    const cloned = await cloneRepository(repositoryUrl);
    if (!cloned?.success || !cloned.clone_id) {
      showCloneFailure();
      throw new ApiError("The clone endpoint did not return a successful clone ID.");
    }
    lastCloneId = cloned.clone_id;
  }
  beginWorkflow();
  const payload = await reproduceBug(lastCloneId, bugDescription);
  if (!payload?.report || typeof payload.report !== "object") throw new ApiError("The reproduce endpoint returned no report object.");
  const report = payload.report;
  currentExecution = report.execution || {};
  showReportStages(report);
  renderResults(report, repositoryUrl);
  document.querySelector("#results-section").scrollIntoView({ behavior: "smooth", block: "start" });
  lastCloneId = null;
  return report;
}

function showError(error, title) { document.querySelector("#error-title").textContent = title; document.querySelector("#error-message").textContent = error?.message || "An unexpected error interrupted the run."; errorBanner.hidden = false; errorBanner.scrollIntoView({ behavior: "smooth", block: "center" }); }
