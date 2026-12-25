# BugRepro AI

BugRepro AI accepts a cloned public GitHub repository and a bug description, builds relevant source context, asks an AI model for a cautious analysis and pytest reproduction test, runs that test in a restricted Docker container, and reports what the execution evidence supports.

## Requirements

- Python 3.10 or newer
- Git
- Docker Desktop or Docker Engine
- A Gemini API key and model name for AI analysis and test generation

## Setup

Create and activate a virtual environment, then install the API dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Create a private project-root `.env` file from the example, then edit it with
your Gemini settings:

```powershell
Copy-Item .env.example .env
notepad .env
```

Replace both placeholder values. `.env` is ignored by Git; do not commit it.
BugRepro loads it automatically before its first Gemini API call. The startup
script never prints the API key. If `.env` already exists, edit it directly;
the startup script never creates or overwrites it.

BugRepro uses Google's OpenAI-compatible Gemini Developer API endpoint
(`https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`)
with Bearer authentication. Set `GEMINI_MODEL` to a model currently enabled
for your Gemini API project. Create and manage keys in
[Google AI Studio](https://aistudio.google.com/app/apikey).

Optionally set `GEMINI_FALLBACK_MODEL` in `.env` to a second exact model ID
that you have independently verified is enabled for your project and supported
by Google's OpenAI-compatible Chat Completions endpoint. BugRepro does not
select or assume a fallback model. It tries the fallback only after the primary
model exhausts transient availability retries; authentication, rate-limit and
request-configuration errors do not trigger model fallback. Both models share
one bounded retry time budget. Retry waits use jitter, honor `Retry-After` up to
30 seconds, and the overall retry budget is capped at six minutes per AI call.
The primary model has at most three minutes so a configured fallback retains
up to three minutes to respond. Provider
errors return a categorized response; the frontend keeps your inputs so a
retry does not require re-entry. Provider availability still depends on
Google's service and your project's quota and model access.

Build the restricted test image once:

```powershell
docker build -f Dockerfile.sandbox -t bugrepro-sandbox:latest .
```

The image is also used for isolated dependency preparation. Rebuild it after
changing `Dockerfile.sandbox` so its writable dependency-volume directory is
initialized with the sandbox user's ownership.

Start both local services from the project root with one command:

```powershell
.\start.ps1
```

The script checks `.venv`, required imports, and ports 8000 and 5173, then
starts the backend and frontend as independent background processes. It waits
for the backend to be ready before starting the frontend. If startup fails, it
stops any service it already started. The API docs are at
`http://127.0.0.1:8000/docs`.

Stop both services started by this project with:

```powershell
.\start.ps1 -Stop
```

Logs go to `.bugrepro-logs/`. `.bugrepro-services.json` stores only the project
path and process IDs; both are ignored by Git. The backend runs without
Uvicorn `--reload`.

## Frontend

The dependency-free frontend lives in `frontend/` and uses vanilla HTML, CSS,
and JavaScript. For a manual frontend-only start, first make sure the backend is
running, then run this from the repository root:

```powershell
python frontend/dev_server.py
```

Open `http://127.0.0.1:5173`. The local server serves the frontend and proxies
`/api/repositories/clone` and `/api/repositories/reproduce` to FastAPI on port
8000, so no backend CORS or application changes are needed. The reproduction
endpoint is synchronous; the interface shows the clone request state and a
workflow-wide waiting state, then renders individual stage outcomes from the
returned report. It does not fabricate live per-stage progress. The “Use
example” control fills a public repository URL only; it does not insert a bug
report or sample result.

## Main workflow

1. Clone a public repository with `POST /repositories/clone` and JSON body:
   `{"repository_url":"https://github.com/owner/repository"}`.
2. Copy the returned `clone_id`.
3. Run `POST /repositories/reproduce` with JSON body:
   `{"clone_id":"<clone-id>","bug_description":"Describe the observed bug"}`.
4. Read the returned report. The status is `reproduced`, `not_reproduced`, or `inconclusive`.

The separate `/repositories/context`, `/repositories/ai-analysis`, `/repositories/generate-test`, `/repositories/execute-test`, and `/repositories/verify-test` endpoints are available for inspecting individual pipeline stages.

Generated tests and cloned-repository dependencies are never installed on the
host. For public Python repositories, BugRepro reads root-level
`requirements.txt`, PEP 621 `project.dependencies` in `pyproject.toml`, literal
`install_requires` in `setup.py`, and `install_requires` in `setup.cfg`. It
does not install optional or development dependency groups. Requirements must
name packages from the configured Python package index; editable installs,
include files, index directives, and direct URL/VCS references are rejected.
`setup.py` is parsed as syntax and is never executed. Dynamic setup metadata,
Poetry/Pipfile declarations, malformed specifications, and resolver conflicts
produce a `dependency_error` result before pytest is run.

When dependencies are present, the service creates a temporary Docker volume
and runs pip in a separate non-root container with bridge networking, a
read-only repository mount, dropped capabilities, no-new-privileges, 512 MiB
memory, one CPU, 64 PIDs, and a 180-second timeout. Pip is restricted to binary
wheels (`--only-binary=:all:`), so source distributions and their build scripts
are not run. The installed packages are mounted read-only into the test
container; the dependency volume is removed after execution. The test container
adds the repository root and conventional `src/` directory to `PYTHONPATH` so
generated tests can import source without invoking repository installation
hooks. Pytest runs in a
separate container with networking disabled and the same resource and privilege
limits, under the existing 120-second timeout. Dependency installation errors
are reported separately and are not treated as test failures or bug
reproductions.

Pip's unpacking/staging files use a separate `/tmp` tmpfs capped at 512 MiB;
installed packages are written to the per-run Docker volume, then mounted
read-only for pytest. The install tmpfs is larger than the 64 MiB test tmpfs to
support ordinary multi-wheel installs while remaining explicitly capped. A
dependency set that exceeds available install memory or temporary space
returns `dependency_error`; the installer does not retry without limits. The
volume is unique to one execution and is removed afterward. Docker's standard
named-volume interface does not provide a portable per-volume disk quota, so
package output size is still bounded by available Docker storage and the
256-requirement parser limit; this is a remaining resource-control limitation.

This limits exposure but does not guarantee dependency safety: package indexes
and wheels remain external inputs, binary wheels can still contain malicious
runtime code, resolver behavior can change, and Docker/kernel isolation is not
a formal security boundary. Projects that need source builds or unsupported
dependency formats require manual review or a future explicitly designed
support path. AI analysis remains a hypothesis; only execution evidence is used
to assess reproduction.

## Tests

Run the focused offline feature suite (dependency parsing and Docker stages are
mocked; this does not download packages or prove a real Docker run):

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_context_builder tests.test_ai_service tests.test_bug_analysis_agent tests.test_test_generator tests.test_dependency_spec tests.test_docker_sandbox tests.test_docker_execution tests.test_result_verifier tests.test_report_builder tests.test_api_errors tests.test_test_validation tests.test_api_contract -v
```

AI provider calls and Docker execution are mocked in these unit tests; a real run requires the environment and credentials described above.
