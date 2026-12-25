# BugRepro AI 🐛

**Turn bug reports into executable tests.**

BugRepro AI is an AI-powered bug reproduction tool that analyzes public GitHub repositories, generates pytest reproduction tests, executes them inside an isolated Docker environment, and verifies whether the reported bug can actually be reproduced.

Instead of simply trusting an AI-generated explanation, BugRepro AI uses **execution evidence** to determine the outcome.

> **Evidence first. No reproduction claims without a failing test.**

## ✨ How It Works

Provide a public GitHub repository URL and a description of the bug. BugRepro AI takes care of the reproduction workflow.

1. **Clone** – Fetches the public GitHub repository.
2. **Analyze** – Builds relevant source-code context and uses Gemini to investigate the reported issue.
3. **Generate** – Creates a pytest test case designed to reproduce the suspected bug.
4. **Execute** – Runs the generated test inside a restricted Docker environment.
5. **Verify** – Evaluates execution results and determines whether the bug was reproduced.
6. **Report** – Presents the findings and execution evidence.

## 🚀 Key Features

- **AI-powered analysis:** Uses Google's Gemini API to investigate bug reports and relevant source code.
- **Automated test generation:** Generates pytest reproduction tests based on the analysis.
- **Docker isolation:** Executes generated tests in restricted containers.
- **Dependency handling:** Supports selected Python dependency declarations and installs dependencies separately from the host environment.
- **Evidence-based verification:** Distinguishes reproduced, not reproduced, and inconclusive outcomes.
- **Transparent reporting:** Separates AI hypotheses from actual test execution results.
- **Retry handling:** Handles transient AI provider availability issues with bounded retries and optional fallback model configuration.

## 🛠️ Tech Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| Frontend | HTML, CSS, JavaScript |
| AI Integration | Google Gemini API |
| Test Framework | Pytest |
| Execution Environment | Docker |
| Version Control | Git |

## ⚙️ Getting Started

### Prerequisites

- Python 3.10+
- Git
- Docker Desktop or Docker Engine
- Gemini API key

### 1. Clone the repository

```bash
git clone https://github.com/Akansha77/bugrepro-ai.git
cd bugrepro-ai
```

### 2. Create a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Configure environment variables

Create your local `.env` file:

```powershell
Copy-Item .env.example .env
notepad .env
```

Add your Gemini configuration:

```env
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=your-supported-gemini-model
```

Optionally, configure `GEMINI_FALLBACK_MODEL` with a model supported by your API project.

**Never commit your `.env` file or expose your API key.**

### 4. Build the Docker sandbox

```powershell
docker build -f Dockerfile.sandbox -t bugrepro-sandbox:latest .
```

### 5. Start the application

```powershell
.\start.ps1
```

Open the application:

- Frontend: http://127.0.0.1:5173
- API documentation: http://127.0.0.1:8000/docs

To stop both services:

```powershell
.\start.ps1 -Stop
```

## 🔍 API Workflow

The main reproduction workflow uses two endpoints.

**Step 1: Clone a repository**

`POST /repositories/clone`

```json
{
  "repository_url": "https://github.com/owner/repository"
}
```

**Step 2: Start bug reproduction**

`POST /repositories/reproduce`

```json
{
  "clone_id": "<clone-id>",
  "bug_description": "Describe the observed bug"
}
```

The final report returns one of three outcomes:

- `reproduced`
- `not_reproduced`
- `inconclusive`

Individual pipeline endpoints are also available for inspecting context building, AI analysis, test generation, execution, and verification.

## 🔐 Security & Limitations

Security is an important part of the reproduction workflow.

- Generated tests and cloned-repository dependencies are not installed on the host.
- Dependency installation runs in a separate non-root Docker container.
- Pytest executes with networking disabled.
- Containers use resource limits, restricted privileges, and read-only mounts where applicable.
- Only selected Python dependency formats are supported.
- Unsupported dependency declarations and installation failures are reported separately.

**Important:** Docker isolation reduces risk but is not a formal security boundary. External packages and binary wheels can still contain malicious code. AI-generated analysis is treated as a hypothesis, not proof.

## 🧪 Tests

Run the focused offline feature test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_context_builder tests.test_ai_service tests.test_bug_analysis_agent tests.test_test_generator tests.test_dependency_spec tests.test_docker_sandbox tests.test_docker_execution tests.test_result_verifier tests.test_report_builder tests.test_api_errors tests.test_test_validation tests.test_api_contract -v
```

AI provider calls and Docker execution are mocked in these unit tests. They do not replace testing against a real provider and Docker environment.

---

## 💡 Project Philosophy

An AI model can suggest what might be broken. But a suggestion is not a reproduction.

**BugRepro AI aims to bridge that gap by turning bug reports into executable tests and grounding its conclusions in observable evidence.**

