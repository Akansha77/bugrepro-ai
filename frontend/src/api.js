const API_PREFIX = "/api";

export class ApiError extends Error {
  constructor(message, status = null, code = null, retryable = false) { super(message); this.name = "ApiError"; this.status = status; this.code = code; this.retryable = retryable; }
}

async function postJson(path, body) {
  let response;
  try {
    response = await fetch(`${API_PREFIX}${path}`, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new ApiError("Could not reach the local API. Check that FastAPI is running on port 8000.");
  }
  let payload;
  try { payload = await response.json(); }
  catch { throw new ApiError(`The API returned an unreadable response (HTTP ${response.status}).`, response.status); }
  if (!response.ok) {
    const detail = payload?.detail;
    if (detail && typeof detail === "object") {
      throw new ApiError(
        typeof detail.message === "string" ? detail.message : `Request failed (HTTP ${response.status}).`,
        response.status,
        typeof detail.code === "string" ? detail.code : null,
        detail.retryable === true,
      );
    }
    throw new ApiError(typeof detail === "string" ? detail : `Request failed (HTTP ${response.status}).`, response.status);
  }
  return payload;
}

export function cloneRepository(repositoryUrl) { return postJson("/repositories/clone", { repository_url: repositoryUrl }); }
export function reproduceBug(cloneId, bugDescription) { return postJson("/repositories/reproduce", { clone_id: cloneId, bug_description: bugDescription }); }
