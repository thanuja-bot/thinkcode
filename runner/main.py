"""Internal HTTP service wrapping the Docker sandbox runner."""

from __future__ import annotations

import hmac
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, status

from runner.sandbox import DockerSandbox, SandboxRequest, SandboxResult

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def validate_runner_config() -> str:
    """Refuse to start runner without an explicit internal auth token."""
    token = os.getenv("RUNNER_INTERNAL_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "RUNNER_INTERNAL_TOKEN must be configured before starting ThinkCode runner"
        )
    return token


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Fail fast on startup if internal runner token is absent."""
    validate_runner_config()
    yield


app = FastAPI(
    title="ThinkCode Sandbox Runner",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)
_sandbox = DockerSandbox()


def verify_internal_token(
    x_runner_token: str | None = Header(default=None, alias="X-Runner-Token"),
) -> None:
    """Require valid shared internal token on all runner execution endpoints."""
    expected = os.getenv("RUNNER_INTERNAL_TOKEN", "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="RUNNER_INTERNAL_TOKEN is not configured",
        )
    if not x_runner_token or not hmac.compare_digest(x_runner_token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid internal runner token",
        )


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check for the runner service."""
    return {"status": "ok", "service": "runner", "image": _sandbox.image}


@app.post("/run", response_model=SandboxResult, dependencies=[Depends(verify_internal_token)])
def run_code(payload: SandboxRequest) -> SandboxResult:
    """Execute code inside a throwaway Docker container."""
    return _sandbox.run(payload)


@app.post("/trace", response_model=SandboxResult, dependencies=[Depends(verify_internal_token)])
def trace_code(payload: SandboxRequest) -> SandboxResult:
    """Execute code in sys.settrace mode inside a throwaway Docker container."""
    traced_req = payload.model_copy(update={"trace_mode": True})
    return _sandbox.run(traced_req)
