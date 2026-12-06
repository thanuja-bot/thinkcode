# ThinkCode — Socratic Debugging Tutor (Genesis2026 Project 4)

ThinkCode teaches learners to debug Python code through traceback-first diagnosis, progressive Socratic questions, unlimited non-repeating hint angles, isolated container code execution, and theme-driven progress & concept animations — while enforcing **strict no-answer mode**.

## Project Status
| Item | Status |
|---|---|
| Unit tests, ruff, mypy, Playwright (desktop + phone) | Run and passing (see `docs/PROGRESS.md`) |
| Docker sandbox tests | Passed on a locally built Python 3.12 image; re-run on `python:3.12-slim` |
| Live LLM evals (accuracy, leak rate) | **Not valid yet.** A local run got 403 on every Gemini call, so no live-model numbers are published |
| Deployed URL | TODO: add link here |
| Demo video (3-5 min, shows human approval controls) | TODO: add link here |

## Key Features
- **Strict No-Answer Mode & Leak Guard:** Never emits corrected code or fixed lines in strict mode; instructors toggle strict mode per class.
- **Traceback-First & Hidden-Fix Verification:** Runs code in an isolated Docker sandbox first; proposed `reference_fix` drafts are verified against test cases in the sandbox before storage (discarded and confidence lowered if they fail).
- **Unlimited Hint Rotation:** Progresses through observation, concept, targeted direction, and micro-example, then rotates trace table, new analogy, smaller question, and restatement indefinitely.
- **10 Launch Theme Packs + Custom Topics:** `cars`, `world-travel` (India, Japan, Italy, Brazil, Egypt), `film-set`, `games`, `tech-company`, `food`, `space`, `sports`, `music-studio`, `nature`, plus safety-filtered custom topics.
- **Two Separate Animations:** Glanceable parallax + Lottie progress animation and step/scrub `sys.settrace` concept animation (mutually exclusive, with Focus mode and `prefers-reduced-motion`).
- **Predict-then-Run, Bug Cards, & Instructor Dashboard:** Tracks misconception patterns and hint dependency without exposing student code unless consented.
- **Offline Demo Mode (`DEMO_MODE=true`):** Replays cached, pre-validated tutor replies and golden demo sandbox/trace outputs clearly labelled `Demo Replay`.

## Quick Start (Local)
```bash
# 1. Start full stack (API + Runner + Postgres) with Docker
docker compose up --build

# Or run locally with Python 3.12 + uv (SQLite + Demo Mode)
uv sync
uv run alembic -c db/alembic.ini upgrade head
uv run python -m db.seed
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Sample accounts (clearly labelled **Sample Data**):
- Learner (Beginner): `learner@thinkcode.demo` / `ThinkCodeDemo123!`
- Learner (Intermediate): `intermediate@thinkcode.demo` / `ThinkCodeDemo123!`
- Instructor: `instructor@thinkcode.demo` / `ThinkCodeDemo123!`

## Environment Variables
See [.env.example](.env.example) and [infra/.env.example](infra/.env.example):
- `DATABASE_URL`: PostgreSQL (`postgresql+psycopg://...`) or SQLite (`sqlite:///./thinkcode_dev.db`)
- `APP_SECRET_KEY`: Cookie signing key
- `RUNNER_URL` & `RUNNER_INTERNAL_TOKEN`: Internal runner endpoint & shared token
- `LLM_PROVIDER`: `demo` | `gemini` | `openai` | `anthropic`
- `DEMO_MODE`: `true` | `false`
- `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `LLM_MODEL`

## Evaluation Results
**Live accuracy numbers: not yet published.** The checked-in eval run used the offline
template provider and a mock sandbox, so `evals/REPORT.md` reports accuracy and leak rates as
`WITHHELD`. They are only published when `python -m evals.run_evals` runs with a live LLM
provider (`LLM_PROVIDER=gemini|openai|anthropic`, `DEMO_MODE=false`) **and** the real Docker sandbox.

What is measured offline: level-1 hints never contained the root cause (0 of 55 hints; template
output, not a live-model result).

## Quality, Lint & Tests
```bash
uv run ruff check app runner db tests evals themes
uv run mypy app runner db evals themes
uv run python -m themes.lint_themes
uv run python -m evals.run_evals
uv run pytest -m "not sandbox"
uv run pytest tests/test_sandbox.py  # Requires running Docker daemon
```

## Architecture, Costs & Limitations
- [Architecture](docs/ARCHITECTURE.md)
- [ERD](docs/erd.mermaid) and [SQL Schema](db/schema.sql)
- [Estimated Costs](docs/COSTS.md)
- [Known Limitations](docs/LIMITATIONS.md)
- [Assets & Licenses](docs/ASSETS.md)
- [4-Minute Demo Script](docs/DEMO_SCRIPT.md)
- [Build Progress Log](docs/PROGRESS.md)
- ## 🎥 ThinkCode Project Demo

**Watch our 5-minute project demonstration:**

[▶ Click here to watch ThinkCode Demo](https://drive.google.com/file/d/1_b-AZYGdqnF7wldiondQFHgY9VgzxOza/view?usp=drivesdk)
