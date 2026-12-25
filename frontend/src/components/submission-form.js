export function createSubmissionForm({ onSubmit }) {
  const form = document.querySelector("#reproduction-form");
  const repositoryInput = document.querySelector("#repository-url");
  const descriptionInput = document.querySelector("#bug-description");
  const submitButton = document.querySelector("#submit-button");
  const inlineError = document.querySelector("#form-error");
  const charCount = document.querySelector("#char-count");

  descriptionInput.addEventListener("input", () => { charCount.textContent = `${descriptionInput.value.length.toLocaleString()} / 2,000`; });
  document.querySelector("#example-repo").addEventListener("click", () => { repositoryInput.value = "https://github.com/psf/requests"; repositoryInput.focus(); });
  form.addEventListener("submit", async (event) => {
    event.preventDefault(); clearError();
    const repositoryUrl = repositoryInput.value.trim();
    const bugDescription = descriptionInput.value.trim();
    const message = validateInput(repositoryUrl, bugDescription);
    if (message) { showError(message); return; }
    setLoading(true);
    try { await onSubmit({ repositoryUrl: normalizeRepositoryUrl(repositoryUrl), bugDescription }); }
    catch (error) { showError(error?.message || "The reproduction run failed."); }
    finally { setLoading(false); }
  });

  function validateInput(url, description) {
    let parsed;
    try { parsed = new URL(url); } catch { return "Enter a valid public GitHub repository URL."; }
    const parts = parsed.pathname.replace(/^\/+|\/+$/g, "").split("/");
    if (parsed.protocol !== "https:" || !["github.com", "www.github.com"].includes(parsed.hostname.toLowerCase()) || parsed.search || parsed.hash || parts.length !== 2 || parts.some((part) => !part)) return "Use a repository URL in the form https://github.com/owner/repository.";
    if (!description) return "Describe the bug before starting the reproduction.";
    if (description.length > 2000) return "Bug descriptions must be 2,000 characters or fewer.";
    return "";
  }
  function normalizeRepositoryUrl(value) {
    const url = new URL(value); const parts = url.pathname.replace(/^\/+|\/+$/g, "").split("/");
    parts[1] = parts[1].replace(/\.git$/i, ""); return `https://github.com/${parts.join("/")}`;
  }
  function setLoading(loading) {
    submitButton.disabled = loading; submitButton.classList.toggle("is-loading", loading);
    submitButton.querySelector(".button-label").textContent = loading ? "Working on your report…" : "Run reproduction";
    submitButton.setAttribute("aria-busy", String(loading));
  }
  function setValues({ repositoryUrl = "", bugDescription = "" } = {}) {
    repositoryInput.value = repositoryUrl;
    descriptionInput.value = bugDescription;
    charCount.textContent = `${descriptionInput.value.length.toLocaleString()} / 2,000`;
    clearError();
  }
  function showError(message) { inlineError.textContent = message; inlineError.hidden = false; }
  function clearError() { inlineError.textContent = ""; inlineError.hidden = true; }
  return { clear: () => { form.reset(); charCount.textContent = "0 / 2,000"; clearError(); }, focus: () => repositoryInput.focus(), setLoading, setValues };
}
