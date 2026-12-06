"""Docker-isolated Python sandbox runner with sys.settrace trace mode (A2/A3/A6/A8).

Executes untrusted student Python code exclusively inside throwaway Docker
containers with no network, read-only root filesystem, noexec /tmp tmpfs,
dropped Linux capabilities, non-root user, memory/CPU/PID/wall-clock limits,
and strict input/output size caps.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any

import docker
from docker.errors import APIError, DockerException, ImageNotFound
from pydantic import BaseModel, Field

CODE_MAX_BYTES = 16 * 1024
STDIN_MAX_BYTES = 8 * 1024
OUTPUT_MAX_CHARS = 16 * 1024
DEFAULT_TIMEOUT_SECONDS = 3.0
MAX_TIMEOUT_SECONDS = 5.0
DEFAULT_MEM_LIMIT = "128m"
DEFAULT_NANO_CPUS = 500_000_000
DEFAULT_PIDS_LIMIT = 32
MAX_TRACE_STEPS = 200

_ERR_PREFIX = "__TC_ERR__:"
_TRACE_PREFIX = "__TC_TRACE__:"
_DONE_PREFIX = "__TC_DONE__:"

# The harness runs as `python -I -c`, so its module globals are `__main__`'s globals and any
# student code can `import __main__`. Everything secret therefore lives in the function-local
# scope of `_tc_main` (main thread), and the only module-level name is deleted before student
# code runs. Student code runs in a separate thread, so tracebacks and f_back walks never
# reach the main thread's frame, and an audit hook (which student code cannot remove) blocks
# sys._getframe / sys._current_frames / gc / ctypes / signal / faulthandler / /proc access.
# Residual risk (docs/LIMITATIONS.md): this is hardening, not a proof. The sandbox boundary
# is the container; markers only stop a student from faking a successful run for themselves.
_HARNESS_SCRIPT = r"""
def _tc_main():
    import base64, io, json, os, sys, threading, traceback
    import linecache  # noqa: F401  (pre-import so the audit hook never sees these)
    orig_stderr = sys.stderr
    nonce = os.environ.pop('THINKCODE_MARKER_NONCE', '')
    if not nonce:
        os._exit(70)
    err_pfx = '__TC_ERR_' + nonce + '__:'
    trace_pfx = '__TC_TRACE_' + nonce + '__:'
    done_pfx = '__TC_DONE_' + nonce + '__:'
    del nonce
    src = base64.b64decode(os.environ.pop('THINKCODE_SOURCE_B64', '')).decode('utf-8')
    src = src.replace('\r\n', '\n').replace('\r', '\n')
    stdin_raw = base64.b64decode(os.environ.pop('THINKCODE_STDIN_B64', '')).decode('utf-8')
    trace_on = os.environ.pop('THINKCODE_TRACE_MODE', '0') == '1'
    max_steps = int(os.environ.pop('THINKCODE_MAX_TRACE_STEPS', '200'))
    sys.stdin = io.StringIO(stdin_raw)

    # Audit hooks cannot be removed by student code. They close the routes that reach this
    # (main-thread) frame: frame/gc/ctypes introspection, signal handlers (which receive the
    # main thread's frame) and raw memory reads through /proc.
    blocked = frozenset((
        'sys._getframe', 'sys._current_frames', 'sys._current_exceptions',
        'gc.get_objects', 'gc.get_referrers', 'gc.get_referents',
    ))
    blocked_imports = frozenset(('ctypes', '_ctypes', 'signal', '_signal', 'faulthandler'))

    def _audit(event, args):
        if event in blocked or event.startswith('ctypes.'):
            raise RuntimeError('blocked by sandbox: ' + event)
        if event == 'import' and args and args[0] in blocked_imports:
            raise ImportError('module is not available in the sandbox: ' + str(args[0]))
        if event == 'open' and args and '/proc/' in str(args[0]):
            raise PermissionError('blocked by sandbox: /proc access')

    sys.addaudithook(_audit)

    ns = {'__name__': '__main__'}
    steps = []
    outcome = {}

    def _run_student():
        # Runs in its own thread: this frame's callers hold no secrets, so tracebacks and
        # f_back walks from student code never reach the main thread's locals.
        def _safe_val(v):
            try:
                r = repr(v)
            except Exception:
                r = '<unprintable>'
            return r if len(r) <= 60 else r[:57] + '...'

        def _snapshot(frame):
            snap = {}
            for k, v in list(frame.f_locals.items()):
                if k.startswith('__') or callable(v):
                    continue
                snap[k] = _safe_val(v)
                if len(snap) >= 8:
                    break
            return snap

        def _tracer(frame, event, arg):
            if frame.f_code.co_filename != '<student_code>':
                return _tracer
            if len(steps) >= max_steps:
                return None
            if event == 'line':
                steps.append({'event': 'line', 'line': frame.f_lineno, 'vars': _snapshot(frame)})
            elif event == 'exception':
                exc_t, exc_v, _ = arg
                steps.append({'event': 'exception', 'line': frame.f_lineno,
                              'type': exc_t.__name__, 'message': str(exc_v)[:120],
                              'vars': _snapshot(frame)})
            return _tracer

        try:
            code = compile(src, '<student_code>', 'exec')
            if trace_on:
                sys.settrace(_tracer)
            exec(code, ns, ns)
        except BaseException as exc:
            sys.settrace(None)
            tb = traceback.extract_tb(exc.__traceback__)
            frames = [f for f in tb if f.filename == '<student_code>']
            line = frames[-1].lineno if frames else getattr(exc, 'lineno', None)
            outcome['error'] = {
                'type': type(exc).__name__,
                'line': line,
                'message': (
                    f'Exited early with sys.exit({exc.code})'
                    if isinstance(exc, SystemExit)
                    else str(exc)
                ),
            }
            outcome['frames'] = frames
            outcome['exc'] = exc
        finally:
            sys.settrace(None)

    def _emit(prefix, payload):
        # Leading newline keeps the marker on its own line even if the student's last
        # stderr write had no trailing newline.
        orig_stderr.write('\n' + prefix + json.dumps(payload) + '\n')
        orig_stderr.flush()

    worker = threading.Thread(target=_run_student, name='student', daemon=True)
    worker.start()
    worker.join()

    failed = 'error' in outcome
    if failed:
        exc = outcome['exc']
        _emit(err_pfx, outcome['error'])
        if trace_on:
            _emit(trace_pfx, steps[:max_steps])
        if outcome['frames']:
            orig_stderr.write('Traceback (most recent call last):\n')
            orig_stderr.writelines(traceback.format_list(outcome['frames']))
        orig_stderr.writelines(traceback.format_exception_only(type(exc), exc))
    elif trace_on:
        _emit(trace_pfx, steps[:max_steps])
    # The completion marker is the LAST thing the harness writes, from the main thread.
    # A process that exits 0 without it (os._exit, killed harness, forged output) is
    # suspicious, never success.
    _emit(done_pfx, {'failed': failed})
    if failed:
        sys.exit(1)


_tc_main()
del _tc_main
"""


class SandboxRequest(BaseModel):
    """Input payload for sandbox code execution."""

    code: str = Field(..., min_length=1, max_length=CODE_MAX_BYTES)
    stdin: str = Field(default="", max_length=STDIN_MAX_BYTES)
    timeout_seconds: float = Field(
        default=DEFAULT_TIMEOUT_SECONDS,
        gt=0.1,
        le=MAX_TIMEOUT_SECONDS,
    )
    trace_mode: bool = False
    max_trace_steps: int = Field(default=MAX_TRACE_STEPS, ge=1, le=MAX_TRACE_STEPS)


class SandboxResult(BaseModel):
    """Structured result returned by the sandbox runner."""

    status: str
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    error_type: str | None = None
    error_line: int | None = None
    error_message: str | None = None
    timed_out: bool = False
    oom_killed: bool = False
    duration_ms: int = 0
    truncated: bool = False
    trace_steps: list[dict[str, Any]] = Field(default_factory=list)


def _truncate_output(text: str, limit: int = OUTPUT_MAX_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit] + "\n...[output truncated]", True


@dataclass
class ParsedMarkers:
    """Authenticated markers extracted from sandbox stderr."""

    clean_stderr: str
    error: dict[str, Any] | None
    trace_steps: list[dict[str, Any]]
    completed: bool


def _load_json(raw: str, kind: type) -> Any | None:
    try:
        parsed = json.loads(raw.strip())
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, kind) else None


def parse_harness_output(stderr: str, *, nonce: str | None = None) -> ParsedMarkers:
    """Strip authenticated markers from stderr; the LAST valid marker of each kind wins.

    The harness writes its markers after student code has finished, so taking the last one
    means anything a student printed earlier (even a correctly shaped line) is overridden.
    Lines carrying a wrong or missing nonce are never treated as markers and stay in stderr.
    """
    err_prefix = f"__TC_ERR_{nonce}__:" if nonce else _ERR_PREFIX
    trace_prefix = f"__TC_TRACE_{nonce}__:" if nonce else _TRACE_PREFIX
    done_prefix = f"__TC_DONE_{nonce}__:" if nonce else _DONE_PREFIX
    clean_lines: list[str] = []
    error: dict[str, Any] | None = None
    trace_steps: list[dict[str, Any]] = []
    completed = False
    for line in stderr.splitlines():
        if line.startswith(err_prefix):
            parsed = _load_json(line[len(err_prefix) :], dict)
            if parsed is not None:
                error = parsed
                _drop_blank_before_marker(clean_lines)
                continue
        elif line.startswith(trace_prefix):
            parsed_trace = _load_json(line[len(trace_prefix) :], list)
            if parsed_trace is not None:
                trace_steps = [s for s in parsed_trace if isinstance(s, dict)][:MAX_TRACE_STEPS]
                _drop_blank_before_marker(clean_lines)
                continue
        elif line.startswith(done_prefix):
            parsed_done = _load_json(line[len(done_prefix) :], dict)
            if parsed_done is not None:
                completed = True
                _drop_blank_before_marker(clean_lines)
                continue
        clean_lines.append(line)

    clean_stderr = "\n".join(clean_lines)
    if stderr.endswith("\n") and clean_stderr:
        clean_stderr += "\n"
    return ParsedMarkers(clean_stderr, error, trace_steps, completed)


def _drop_blank_before_marker(clean_lines: list[str]) -> None:
    """Remove the separator newline the harness writes in front of each marker."""
    if clean_lines and clean_lines[-1] == "":
        clean_lines.pop()


def parse_harness_markers(
    stderr: str,
    *,
    nonce: str | None = None,
) -> tuple[str, dict[str, Any] | None, list[dict[str, Any]]]:
    """Backward-compatible 3-tuple wrapper around :func:`parse_harness_output`."""
    parsed = parse_harness_output(stderr, nonce=nonce)
    return parsed.clean_stderr, parsed.error, parsed.trace_steps


class DockerSandbox:
    """Executes Python snippets in hardened throwaway Docker containers."""

    def __init__(
        self,
        image: str | None = None,
        mem_limit: str | None = None,
        nano_cpus: int = DEFAULT_NANO_CPUS,
        pids_limit: int = DEFAULT_PIDS_LIMIT,
        runtime: str | None = None,
    ) -> None:
        self.image: str = image or os.environ.get("SANDBOX_IMAGE") or "thinkcode-sandbox:latest"
        self.mem_limit: str = (
            mem_limit or os.environ.get("SANDBOX_MEMORY_LIMIT") or DEFAULT_MEM_LIMIT
        )
        self.nano_cpus = nano_cpus
        self.pids_limit = pids_limit
        configured_runtime = runtime if runtime is not None else os.getenv("SANDBOX_RUNTIME", "")
        self.runtime = configured_runtime.strip() or None

    def run(self, request: SandboxRequest) -> SandboxResult:
        """Run code in an isolated throwaway container and return structured results."""
        normalized_code = request.code.replace("\r\n", "\n").replace("\r", "\n")
        encoded_size = len(normalized_code.encode("utf-8"))
        if encoded_size > CODE_MAX_BYTES:
            return SandboxResult(
                status="rejected",
                error_type="PayloadTooLarge",
                error_message=f"Code exceeds {CODE_MAX_BYTES} byte limit",
            )

        start = time.monotonic()
        try:
            client = docker.from_env()
        except DockerException as exc:
            return SandboxResult(
                status="infra_error",
                error_type="DockerUnavailable",
                error_message=f"Cannot connect to Docker daemon: {exc}",
                duration_ms=int((time.monotonic() - start) * 1000),
            )

        nonce = secrets.token_hex(16)
        container = None
        try:
            env_vars = {
                "THINKCODE_MARKER_NONCE": nonce,
                "THINKCODE_SOURCE_B64": base64.b64encode(normalized_code.encode("utf-8")).decode(
                    "ascii"
                ),
                "THINKCODE_STDIN_B64": base64.b64encode(request.stdin.encode("utf-8")).decode(
                    "ascii"
                ),
                "THINKCODE_TRACE_MODE": "1" if request.trace_mode else "0",
                "THINKCODE_MAX_TRACE_STEPS": str(request.max_trace_steps),
                "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONNOUSERSITE": "1",
            }
            create_kwargs: dict[str, Any] = {
                "image": self.image,
                "command": ["python", "-I", "-c", _HARNESS_SCRIPT],
                "environment": env_vars,
                "network_disabled": True,
                "read_only": True,
                "tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=16m"},  # noqa: S108
                "user": "65534:65534",
                "cap_drop": ["ALL"],
                "security_opt": ["no-new-privileges:true"],
                "mem_limit": self.mem_limit,
                "memswap_limit": self.mem_limit,
                "nano_cpus": self.nano_cpus,
                "pids_limit": self.pids_limit,
                "working_dir": "/workspace",
                "stdin_open": False,
                "tty": False,
                "detach": True,
            }
            if self.runtime:
                create_kwargs["runtime"] = self.runtime

            container = client.containers.create(**create_kwargs)
            container.start()

            timed_out = False
            exit_code: int | None = None
            try:
                wait_result = container.wait(timeout=request.timeout_seconds)
                exit_code = int(wait_result.get("StatusCode", 1))
            except Exception:
                timed_out = True
                try:
                    container.kill()
                except APIError:
                    pass

            container.reload()
            state = container.attrs.get("State", {})
            oom_killed = bool(state.get("OOMKilled", False))
            if exit_code is None and not timed_out:
                exit_code = state.get("ExitCode")

            raw_stdout = container.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")
            raw_stderr = container.logs(stdout=False, stderr=True).decode("utf-8", errors="replace")
            parsed = parse_harness_output(raw_stderr, nonce=nonce)
            clean_stderr, marker, trace_steps = (
                parsed.clean_stderr,
                parsed.error,
                parsed.trace_steps,
            )

            stdout, out_trunc = _truncate_output(raw_stdout)
            stderr, err_trunc = _truncate_output(clean_stderr)
            duration_ms = int((time.monotonic() - start) * 1000)

            if timed_out:
                return SandboxResult(
                    status="timeout",
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    error_type="TimeoutError",
                    error_message=f"Execution timed out after {request.timeout_seconds:.1f}s",
                    timed_out=True,
                    oom_killed=oom_killed,
                    duration_ms=duration_ms,
                    truncated=out_trunc or err_trunc,
                    trace_steps=trace_steps,
                )

            if oom_killed or exit_code == 137:
                return SandboxResult(
                    status="oom_killed",
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    error_type="MemoryError",
                    error_message=f"Process exceeded memory limit ({self.mem_limit})",
                    timed_out=False,
                    oom_killed=True,
                    duration_ms=duration_ms,
                    truncated=out_trunc or err_trunc,
                    trace_steps=trace_steps,
                )

            if exit_code == 0 and parsed.completed and marker is None:
                return SandboxResult(
                    status="ok",
                    exit_code=0,
                    stdout=stdout,
                    stderr=stderr,
                    duration_ms=duration_ms,
                    truncated=out_trunc or err_trunc,
                    trace_steps=trace_steps,
                )

            if exit_code == 0:
                # Exit code 0 without the harness completion marker (os._exit(0), killed
                # harness, forged output) or with a contradictory error marker is never success.
                return SandboxResult(
                    status="suspicious",
                    exit_code=0,
                    stdout=stdout,
                    stderr=stderr,
                    error_type="HarnessIncomplete",
                    error_message=(
                        "Your program stopped in an unusual way (for example by calling "
                        "os._exit or sys.exit in a special way), so the run could not be "
                        "verified. Remove any code that forces the program to exit early "
                        "and run it again."
                    ),
                    duration_ms=duration_ms,
                    truncated=out_trunc or err_trunc,
                    trace_steps=trace_steps,
                )

            err_type = str(marker["type"]) if marker and marker.get("type") else "RuntimeError"
            err_line = int(marker["line"]) if marker and marker.get("line") is not None else None
            err_msg = str(marker["message"]) if marker and marker.get("message") is not None else ""
            status = (
                "syntax_error"
                if err_type in {"SyntaxError", "IndentationError"}
                else "runtime_error"
            )

            return SandboxResult(
                status=status,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                error_type=err_type,
                error_line=err_line,
                error_message=err_msg,
                duration_ms=duration_ms,
                truncated=out_trunc or err_trunc,
                trace_steps=trace_steps,
            )
        except ImageNotFound as exc:
            return SandboxResult(
                status="infra_error",
                error_type="ImageNotFound",
                error_message=f"Sandbox image '{self.image}' not found: {exc}",
                duration_ms=int((time.monotonic() - start) * 1000),
            )
        except DockerException as exc:
            return SandboxResult(
                status="infra_error",
                error_type="DockerError",
                error_message=str(exc),
                duration_ms=int((time.monotonic() - start) * 1000),
            )
        finally:
            if container is not None:
                try:
                    container.remove(force=True)
                except DockerException:
                    pass
