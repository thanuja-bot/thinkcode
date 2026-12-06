# ThinkCode Architecture

## System Flow
```mermaid
flowchart LR
    Browser["Browser (Monaco, HTMX, SSE, Lottie, animation-player.js)"] -->|HTTPS / Session Cookie| Caddy["Caddy Reverse Proxy (VPS)"]
    Caddy --> API["FastAPI App (app/)"]
    API -->|SQLAlchemy / psycopg| PG[("PostgreSQL (db_internal)")]
    API -->|LLMProvider Interface| LLM["LLM Adapter (Gemini / OpenAI / Anthropic / Demo)"]
    API -->|HTTP + X-Runner-Token (runner_internal)| Runner["Sandbox Runner Service (runner/)"]
    Runner -->|Docker SDK (runc local / runsc gVisor VPS)| Box["Throwaway Container (No Net, Read-Only, 128MB, 0.5 CPU, 32 PIDs, 3s)"]
```

## Security & Isolation Boundaries
1. **No Docker Socket on API:** Only `runner` mounts `/var/run/docker.sock`; `api` communicates with `runner` over `runner_internal` (`internal: true`).
2. **Throwaway Container Limits:** Every snippet runs in a fresh `65534:65534` container with `network_disabled=True`, `read_only=True`, `noexec` `/tmp`, `cap_drop=["ALL"]`, `no-new-privileges:true`, `mem_limit=128m`, `memswap_limit=128m`, `nano_cpus=500000000`, `pids_limit=32`, and wall-clock timeout termination.
3. **Database Isolation:** `postgres` sits on `db_internal` (`internal: true`) reachable only by `api`.
4. **Prompt Injection & Leak Defense:** Student code and tracebacks are wrapped in explicit `UNTRUSTED_*` delimiters (`app/services/prompts.py`), model outputs are Pydantic-validated (`app/services/llm.py`), hidden `reference_fix` is sandbox-verified before storage, and every tutor draft passes `check_tutor_draft` (`app/services/guard.py`) before reaching the browser.
