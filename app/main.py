
import logging
import os
import re
import traceback
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from urllib.parse import urlsplit
from uuid import UUID

from app.git_service import WORKSPACE, clone_repository
from app.repository_analyzer import analyze_repository
from app.context_builder import build_code_context
from app.ai_service import AIConfigurationError, AIServiceError
from app.bug_analysis_agent import analyze_bug
from app.test_generator import generate_reproduction_test
from app.docker_execution import DockerExecutionError, execute_sandboxed_test
from app.result_verifier import verify_test_execution
from app.report_builder import build_final_report


app = FastAPI(
    title="BugRepro AI",
    description="Automated Bug Reproduction Engine",
    version="0.1.0"
)
logger = logging.getLogger(__name__)


def _provider_http_exception(error: AIConfigurationError | AIServiceError) -> HTTPException:
    category = getattr(error, "category", "provider_unavailable")
    status_code = {
        "provider_unavailable": 502,
        "provider_rate_limited": 429,
        "provider_auth_error": 502,
        "provider_configuration_error": 503,
    }.get(category, 503)
    return HTTPException(
        status_code=status_code,
        detail={
            "code": category,
            "message": str(error),
            "retryable": bool(getattr(error, "retryable", False)),
        },
    )


def _sanitized_traceback(error: BaseException) -> str:
    """Keep chained provider diagnostics while removing credential material."""
    rendered = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        rendered = rendered.replace(api_key, "[REDACTED]")
    rendered = re.sub(r"(?i)(bearer\s+)[^\s\"']+", r"\1[REDACTED]", rendered)
    rendered = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED]", rendered)
    return rendered


# Request models

class RepositoryRequest(BaseModel):
    repository_url: str = Field(min_length=1, max_length=2048)


class RepositoryAnalysisRequest(BaseModel):
    clone_id: str


class RepositoryContextRequest(BaseModel):
    clone_id: str
    bug_description: str = Field(min_length=1, max_length=2000)


class RepositoryTestExecutionRequest(BaseModel):
    clone_id: str
    test_code: str = Field(min_length=1, max_length=100_000)


# GitHub URL validation

def validate_github_url(url: str):
    if not isinstance(url, str) or len(url) > 2048 or url != url.strip():
        raise HTTPException(status_code=400, detail="Invalid GitHub repository URL")
    try:
        parsed_url = urlsplit(url)
        parsed_hostname = parsed_url.hostname
        parsed_port = parsed_url.port
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid GitHub repository URL") from error

    if (
        parsed_url.scheme != "https"
        or parsed_hostname not in {"github.com", "www.github.com"}
        or parsed_port is not None
        or parsed_url.username is not None
        or parsed_url.password is not None
        or parsed_url.query
        or parsed_url.fragment
        or "%" in parsed_url.path
        or "\\" in parsed_url.path
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid GitHub repository URL"
        )

    parts = parsed_url.path.strip("/").split("/")

    if len(parts) != 2 or not all(parts):
        raise HTTPException(
            status_code=400,
            detail="Invalid repository URL format"
        )

    owner, repository = parts

    if repository.endswith(".git"):
        repository = repository[:-4]

    if (
        not owner
        or not repository
        or owner in {".", ".."}
        or repository in {".", ".."}
        or re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", owner) is None
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", repository) is None
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid repository details"
        )

    return owner, repository


# Home endpoint

@app.get("/")
def home():
    return {
        "message": "Welcome to BugRepro AI!",
        "status": "running"
    }


# Health check

@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }


# Validate repository

@app.post("/repositories")
def submit_repository(request: RepositoryRequest):

    owner, repository = validate_github_url(
        request.repository_url
    )

    return {
        "message": "Repository URL validated successfully",
        "owner": owner,
        "repository": repository,
        "repository_url": f"https://github.com/{owner}/{repository}"
    }


# Clone repository

@app.post("/repositories/clone")
def clone_repository_endpoint(request: RepositoryRequest):

    owner, repository = validate_github_url(
        request.repository_url
    )

    result = clone_repository(owner, repository)

    if not result["success"]:
        raise HTTPException(
            status_code=(
                504 if result.get("error") == "Repository cloning timed out" else
                503 if result.get("error") in {
                    "Git executable was not found",
                    "Repository cloning could not access the local workspace",
                } else 502
            ),
            detail=result["error"]
        )

    return {
        "message": "Repository cloned successfully",
        "owner": owner,
        "repository": repository,
        **result
    }


# Analyze repository

@app.post("/repositories/analyze")
def analyze_repository_endpoint(
    request: RepositoryAnalysisRequest
):

    try:
        clone_id = str(UUID(request.clone_id))
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid clone ID"
        )

    repository_path = Path(WORKSPACE) / clone_id

    if not repository_path.exists() or not repository_path.is_dir():
        raise HTTPException(
            status_code=404,
            detail="Cloned repository not found"
        )

    analysis = analyze_repository(str(repository_path))

    return {
        "message": "Repository analyzed successfully",
        "clone_id": clone_id,
        "analysis": analysis
    }


# Build structured source context for the next AI stage

@app.post("/repositories/context")
def build_repository_context_endpoint(request: RepositoryContextRequest):
    try:
        clone_id = str(UUID(request.clone_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid clone ID")

    if not request.bug_description.strip():
        raise HTTPException(status_code=400, detail="Bug description must not be empty")

    repository_path = Path(WORKSPACE) / clone_id
    if not repository_path.exists() or not repository_path.is_dir():
        raise HTTPException(status_code=404, detail="Cloned repository not found")

    try:
        context = build_code_context(str(repository_path), request.bug_description)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))

    return {
        "message": "Code context built successfully",
        "clone_id": clone_id,
        "context": context,
    }


# Analyze a bug with the configured AI provider

@app.post("/repositories/ai-analysis")
def analyze_repository_bug_endpoint(request: RepositoryContextRequest):
    try:
        clone_id = str(UUID(request.clone_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid clone ID")

    if not request.bug_description.strip():
        raise HTTPException(status_code=400, detail="Bug description must not be empty")

    repository_path = Path(WORKSPACE) / clone_id
    if not repository_path.exists() or not repository_path.is_dir():
        raise HTTPException(status_code=404, detail="Cloned repository not found")

    try:
        context = build_code_context(str(repository_path), request.bug_description)
        result = analyze_bug(request.bug_description, context)
    except AIConfigurationError as error:
        raise _provider_http_exception(error)
    except AIServiceError as error:
        raise _provider_http_exception(error)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))

    return {
        "message": "AI bug analysis completed",
        "clone_id": clone_id,
        "context": context,
        "ai_analysis": result,
    }


# Generate a pytest reproduction test (generation only; execution is a later stage)

@app.post("/repositories/generate-test")
def generate_repository_test_endpoint(request: RepositoryContextRequest):
    try:
        clone_id = str(UUID(request.clone_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid clone ID")

    if not request.bug_description.strip():
        raise HTTPException(status_code=400, detail="Bug description must not be empty")

    repository_path = Path(WORKSPACE) / clone_id
    if not repository_path.exists() or not repository_path.is_dir():
        raise HTTPException(status_code=404, detail="Cloned repository not found")

    try:
        context = build_code_context(str(repository_path), request.bug_description)
        analysis = analyze_bug(request.bug_description, context)
        generated_test = generate_reproduction_test(
            request.bug_description, context, analysis
        )
    except AIConfigurationError as error:
        raise _provider_http_exception(error)
    except AIServiceError as error:
        raise _provider_http_exception(error)
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))

    return {
        "message": "Reproduction test generated; it has not been executed",
        "clone_id": clone_id,
        "generated_test": generated_test,
    }


# Execute a generated pytest test only inside the Docker sandbox

@app.post("/repositories/execute-test")
def execute_repository_test_endpoint(request: RepositoryTestExecutionRequest):
    try:
        clone_id = str(UUID(request.clone_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid clone ID")

    repository_path = Path(WORKSPACE) / clone_id
    if not repository_path.exists() or not repository_path.is_dir():
        raise HTTPException(status_code=404, detail="Cloned repository not found")

    try:
        execution = execute_sandboxed_test(str(repository_path), request.test_code)
    except DockerExecutionError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))

    return {
        "message": "Sandboxed test execution completed",
        "clone_id": clone_id,
        "execution": execution,
    }


# Execute and verify the test result using captured pytest evidence

@app.post("/repositories/verify-test")
def verify_repository_test_endpoint(request: RepositoryTestExecutionRequest):
    try:
        clone_id = str(UUID(request.clone_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid clone ID")

    repository_path = Path(WORKSPACE) / clone_id
    if not repository_path.exists() or not repository_path.is_dir():
        raise HTTPException(status_code=404, detail="Cloned repository not found")

    try:
        execution = execute_sandboxed_test(str(repository_path), request.test_code)
    except DockerExecutionError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))

    verification = verify_test_execution(execution)
    return {
        "message": "Test execution evidence verified",
        "clone_id": clone_id,
        "execution": execution,
        "verification": verification,
    }


# Run the complete reproduction workflow and return a report

@app.post("/repositories/reproduce")
def reproduce_repository_bug_endpoint(request: RepositoryContextRequest):
    try:
        clone_id = str(UUID(request.clone_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid clone ID")

    if not request.bug_description.strip():
        raise HTTPException(status_code=400, detail="Bug description must not be empty")

    repository_path = Path(WORKSPACE) / clone_id
    if not repository_path.exists() or not repository_path.is_dir():
        raise HTTPException(status_code=404, detail="Cloned repository not found")

    ai_stage = "context_build"
    try:
        logger.info(f"Reproduction workflow started stage={ai_stage}", extra={"ai_stage": ai_stage})
        context = build_code_context(str(repository_path), request.bug_description)
        logger.info(
            "Repository context built "
            f"files={context.get('file_count', len(context.get('files', [])))} "
            f"characters={context.get('total_characters')} truncated={context.get('truncated')}",
            extra={
                "ai_stage": ai_stage,
                "context_file_count": context.get("file_count", len(context.get("files", []))),
                "context_characters": context.get("total_characters"),
                "context_truncated": context.get("truncated"),
            },
        )
        ai_stage = "bug_analysis"
        analysis = analyze_bug(request.bug_description, context)
        logger.info(f"Reproduction workflow stage completed stage={ai_stage}", extra={"ai_stage": ai_stage})
        ai_stage = "test_generation"
        generated_test = generate_reproduction_test(
            request.bug_description, context, analysis
        )
        logger.info(f"Reproduction workflow stage completed stage={ai_stage}", extra={"ai_stage": ai_stage})
        ai_stage = "sandbox_execution"
        if generated_test.get("relevance_status") == "relevant":
            execution = execute_sandboxed_test(
                str(repository_path), generated_test["test_code"]
            )
            verification = verify_test_execution(execution, generated_test=generated_test)
        else:
            execution = {
                "status": "not_run",
                "exit_code": None,
                "stdout": "",
                "stderr": "",
                "duration_seconds": 0,
            }
            verification = {
                "status": "inconclusive",
                "category": "test_relevance",
                "reason": generated_test.get(
                    "relevance_reason",
                    "Generated test relevance needs review; the test was not executed.",
                ),
                "evidence": generated_test.get("relevance_evidence", []),
            }
    except AIConfigurationError as error:
        logger.warning(
            "Reproduction workflow failed at provider configuration stage=%s",
            ai_stage,
            extra={"ai_stage": ai_stage, "error_type": type(error).__name__},
        )
        raise _provider_http_exception(error)
    except AIServiceError as error:
        logger.error(
            "Reproduction workflow failed at AI provider stage=%s category=%s\n%s",
            ai_stage,
            getattr(error, "category", "provider_unavailable"),
            _sanitized_traceback(error),
            extra={
                "ai_stage": ai_stage,
                "error_type": type(error).__name__,
                "provider_category": getattr(error, "category", "provider_unavailable"),
            },
        )
        raise _provider_http_exception(error)
    except DockerExecutionError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=400, detail=str(error))

    report = build_final_report(
        clone_id,
        request.bug_description,
        analysis,
        generated_test,
        execution,
        verification,
    )
    message = (
        "Bug reproduction workflow completed"
        if generated_test.get("relevance_status") == "relevant"
        else "Generated test relevance needs review; test was not executed"
    )
    return {
        "message": message,
        "report": report,
    }
