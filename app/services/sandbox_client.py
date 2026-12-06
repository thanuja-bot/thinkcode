"""HTTP client for communicating with the isolated runner service."""

from __future__ import annotations

from typing import Any

import httpx

from app.config import get_settings


class SandboxClient:
    """Talks to the internal runner service; API never runs untrusted code or Docker."""

    def __init__(self, base_url: str | None = None, token: str | None = None) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.runner_url).rstrip("/")
        self.token = token if token is not None else settings.runner_internal_token

    def health(self) -> bool:
        """Return True if runner /health responds 200 OK."""
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.get(f"{self.base_url}/health")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def run_code(
        self,
        *,
        code: str,
        stdin: str = "",
        timeout_seconds: float = 3.0,
        trace_mode: bool = False,
    ) -> dict[str, Any]:
        """Submit code to the isolated runner service (/run or /trace)."""
        headers: dict[str, str] = {}
        if self.token:
            headers["X-Runner-Token"] = self.token
        payload = {
            "code": code,
            "stdin": stdin,
            "timeout_seconds": timeout_seconds,
            "trace_mode": trace_mode,
        }
        endpoint = "/trace" if trace_mode else "/run"
        try:
            timeout_cfg = httpx.Timeout(timeout_seconds + 5.0, connect=1.5)
            with httpx.Client(timeout=timeout_cfg) as client:
                resp = client.post(f"{self.base_url}{endpoint}", json=payload, headers=headers)
                resp.raise_for_status()
                data = resp.json()
                if not isinstance(data, dict):
                    raise ValueError("Runner returned non-dict JSON")
                return data
        except httpx.HTTPError as exc:
            return {
                "status": "infra_error",
                "exit_code": None,
                "stdout": "",
                "stderr": "",
                "error_type": "RunnerUnavailable",
                "error_line": None,
                "error_message": f"Sandbox runner unreachable: {exc}",
                "timed_out": False,
                "oom_killed": False,
                "duration_ms": 0,
                "truncated": False,
                "trace_steps": [],
            }
