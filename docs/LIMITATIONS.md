# Known Limitations & Environment Notes

1. **Animation format (Lottie + SVG/Canvas instead of `.riv`):**
   - No binary Rive (`.riv`) state-machine assets are included because `.riv` binaries require authoring in the external Rive editor.
   - Per project direction, ThinkCode uses Lottie JSON effects plus layered WebP parallax scenes and HTML5 Canvas concept renderers controlled by `app/static/js/animation-player.js`.

2. **gVisor (`runsc`) on Windows:**
   - Local development on Windows uses Docker Desktop with Linux containers (`runc` default runtime) because gVisor (`runsc`) is Linux-only.
   - `infra/docker-compose.vps.yml` enables `SANDBOX_RUNTIME=runsc` for the Linux VPS deployment.

3. **Rebuilt A3 Baseline Files:**
   - The 13 baseline files listed in A3 were not attached in the workspace, so all 13 were rebuilt from the brief into the Stack-decision layout (`app/`, `runner/`, `db/`, `tests/`, `docs/`).

4. **Language & Local Offline Scope:**
   - Python 3.12 is the supported execution language in the MVP sandbox.
   - When `DEMO_MODE=true` and the Docker runner service is offline, only pre-validated golden demo snippets replay from `app/services/demo_cache.py` (labelled `Demo Replay`); arbitrary user code requires the Docker runner service (never executed on the API server).
   - Live VPS HTTPS deployment and screen-recorded backup video require external VPS host/DNS and desktop screen recording outside this workspace session.


## Sandbox marker spoofing: what is and is not protected
- Markers are authenticated by a per-run nonce, the **last** valid marker wins, and a process that exits 0 without the harness completion marker is reported as `suspicious`, never `ok`.
- The nonce lives only in the main thread's function-local scope. Student code runs in a **separate thread**, so `import __main__`, traceback `f_back` walks and `sys.settrace` frames never reach it.
- An **audit hook** (student code cannot remove it) blocks `sys._getframe`, `sys._current_frames`, `gc.get_objects/get_referrers/get_referents`, `ctypes`, `signal`, `faulthandler` and `/proc/*` opens. Tests: `tests/test_sandbox_markers.py` (subprocess and real Docker).
- Side effect: student programs that `import signal`, `ctypes` or `faulthandler` (and `asyncio` on Unix, which imports `signal`) fail inside the sandbox.
- **Residual risk:** this is hardening, not a proof. A bypass of the audit hook (a CPython bug or an unlisted introspection route) could still forge a completion marker. The security boundary is the container (no network, read-only filesystem, dropped capabilities); a forged marker only changes the student's own run result.
- A hardcoded-output program looks like a clean run to the harness. It is only caught by test cases with varied inputs.

## Hint level after a correct answer
- The hint is generated before the verdict ("correct" or not) is known, so one extra escalated hint can still be produced on the turn a student gets it right. The saved hint level does not advance in that case, so later hints are not affected. Not fixed; documented.
