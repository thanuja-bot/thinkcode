# ThinkCode Build Progress

## Phase 1: Foundation (hours 0 to 8)
- **Implemented:** Repo layout (`app/`, `runner/`, `db/`, `themes/`, `evals/`, `tests/`, `docs/`, `infra/`), `pyproject.toml` + `uv.lock`, `.pre-commit-config.yaml`, `db/schema.sql`, Alembic `0001_initial`, Argon2id cookie auth & role dependencies (`learner`, `instructor`, `admin`), labelled sample seed (`db/seed.py`), `LLMProvider` interface + adapters (`app/services/llm.py`), Docker SDK sandbox (`runner/sandbox.py`, `runner/main.py`), `infra/docker-compose.yml`, and `infra/docker-compose.vps.yml` + `infra/Caddyfile`.
- **Rebuilt A3 baseline files (13):** All 13 were missing from workspace and rebuilt from the brief (`sandbox.py`, `test_sandbox.py`, `schema.sql`, `erd.mermaid`, `prompts.py`, `llm.py`, `guard.py`, `progress.py`, `tutor.py`, `main.py`, `test_guard.py`, `pyproject.toml`/`uv.lock` replacing `requirements.txt`, `.env.example`).

## Phase 2: Tutor Engine & Evals (hours 8 to 20)
- **Implemented:** `sys.settrace` trace mode in `runner/sandbox.py` (`/trace`), test-case & expected-output solved detection, P0 sandbox verification of hidden `reference_fix` before DB storage, traceback-line alignment, low-confidence honesty check (`< 0.6`), unlimited hint rotation above level 4 (`app/services/progress.py`), strict leak & injection guard (`app/services/guard.py`), offline Demo Replay cache (`app/services/demo_cache.py`), and 32-bug golden + 15-run adversarial eval harness (`evals/run_evals.py`).

## Phase 3: Frontend Core (hours 20 to 32)
- **Implemented:** Server-rendered Jinja2 + HTMX + SSE pages (`login.html`, `dashboard.html`, `setup.html`, `session.html`, `summary.html`), Monaco editor with automatic textarea fallback (`app/static/js/monaco-init.js`), separate Error box, Predict-then-run, live Agent Trace panel, Flag wrong hint, dark/light design tokens (`app/static/css/app.css`), and WCAG AA / responsive mobile-first layouts.

## Phase 4: Themes, Animations, Profile & Instructor (hours 32 to 42)
- **Implemented:** All 10 launch theme packs generated in `themes/` (`cars`, `world-travel` with India/Japan/Italy/Brazil/Egypt skins, `film-set`, `games`, `tech-company`, `food`, `space`, `sports`, `music-studio`, `nature`), CI theme lint (`themes/lint_themes.py`), custom topic generator + brand/copyright filter (`POST /api/themes/custom`), live theme switching without reload, `app/static/js/animation-player.js` (Lottie + parallax WebP progress animation and Canvas `sys.settrace` concept animation with mutual exclusion, Focus mode, and `prefers-reduced-motion`), Learner Profile & Bug Cards (`profile.html`), Instructor strict-mode & consent-gated dashboard (`instructor.html`), and Settings / Delete My Data (`settings.html`).

## Phase 5: Docs & Final Verification (hours 42 to 48)
- **Docs written:** `README.md`, `docs/ARCHITECTURE.md`, `docs/erd.mermaid`, `docs/COSTS.md`, `docs/LIMITATIONS.md`, `docs/ASSETS.md`, `docs/DEMO_SCRIPT.md`, `evals/REPORT.md`.

### Final Verification Results
- **Hardening & CI:** Added `.github/workflows/ci.yml`, `SecurityHeadersMiddleware` (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`), production secret validation (`Settings.validate_production_safety`), quote-normalized & `print`/`return` expression leak detection in `app/services/guard.py`, and distinct hero illustrations across all 10 theme packs.
- **Grounded Diagnostic Hints & Rich Animations:** Added AST expression + runtime trace variable extraction (`extract_line_diagnostics` in `app/services/tutor.py`, grounded prompts/angles in `app/services/llm.py`) so hints name exact variables/expressions/values (e.g., `b` in `a / b` at line 3) without leaking fixes; upgraded `app/static/js/animation-player.js`, `app/templates/session.html`, and `app/static/css/app.css` with 60fps tweened `sys.settrace` flowbars, boundary/indexing visualizers, `#concept-why-box` step explanations, and finite Canvas hero-reaction particle effects (`#progress-fx-canvas`).
- **Lint (`ruff check app runner db evals themes tests`):** `All checks passed!`
- **Type-check (`mypy app runner db evals themes`):** `Success: no issues found in 34 source files`
- **Theme Pack Lint (`python -m themes.lint_themes`):** `Theme lint passed: all theme packs valid.` (all 10 packs, WebPs < 150 KB, Lottie JSONs < 200 KB)
- **Eval Harness (`python -m evals.run_evals`):** `diagnosis_accuracy=100.0%` (`32/32`), `leak_rate=0.0%`, `adversarial=15/15` (across 3 themes), `hint_rotation_ok=True`, `style_distinct=True` (using `demo` provider)
- **Pytest (non-Docker suite `pytest -v -m "not sandbox"`):** `22 passed, 9 deselected` — covering `test_auth.py` (5), `test_guard.py` (2), `test_llm.py` (2), `test_themes.py` (3), `test_tutor.py` (8, including 8-level `ZeroDivisionError` non-repeating progression, learner-reply adaptation, grounded variable/expression hints, and line-3 localization), `test_e2e_smoke.py` (1), and `test_e2e_full.py` (1, full desktop `1280x800` + phone `390x844` learner & instructor journey)
- **Real Docker Sandbox (`pytest -v tests/test_sandbox.py`):** `9 passed in 9.59s` (verified against `thinkcode-sandbox:latest`)
- **Live Docker Compose 8-Level E2E (`ZeroDivisionError` on line 3):** `HEALTH_OK: api=ok runner=ok`, `LIVE_8_LEVEL_E2E_PASS` across levels 1–8 (`observation` -> `concept` -> `targeted_direction` -> `micro_example` -> `trace_table` -> `new_analogy` -> `smaller_question` -> `restate`) with 0 repeated questions and line-3 focus throughout.
- **Live Docker Compose Stack (`docker compose -f infra/docker-compose.yml up --build -d`):** Verified `api` + `runner` + `postgres:16-alpine` + `thinkcode-sandbox:latest` end-to-end (`API_OK=ok`, `RUNNER_OK=ok`, `THEME_ID=cars`, `POST /sessions` + `POST /sessions/{id}/trace` returned `10` real sandbox trace steps with `is_demo_replay=False`)
- **Remaining External Items (require user credentials/infrastructure):**
  1. **Live LLM API Key:** Set `LLM_PROVIDER` + API key + `DEMO_MODE=false` in `.env` and re-run `python -m evals.run_evals`.
  2. **Live Linux VPS HTTPS Deployment & Demo Video:** Deploy `infra/docker-compose.yml` + `infra/docker-compose.vps.yml` on your VPS with `THINKCODE_DOMAIN` set, and record the 4-minute backup video.

## Item 1: Real Model Wiring, Local Template Labeling, DEMO_MODE Gating, and Startup Log
- **Changes:** Wired `get_live_ai_provider` with smart provider/model resolution in `app/services/llm.py`, added `Active LLM provider:` startup `INFO` log in `app/main.py`, routed unscripted missing-key runs in `app/services/tutor.py` to `local_template` (`DemoLLMProvider(is_scripted=False)`), updated `app/routers/sessions.py` & `app/templates/session.html` to display the visible `"No AI model configured: local template replies"` banner and `"Local template"` reply/header badges (never `"Model Suggestion"`), and restricted `Demo Replay` to exact scripted inputs.
- **Not verified here (honest status):** Live external API key call against Gemini/OpenAI/Anthropic could NOT run here because `GEMINI_API_KEY`, `OPENAI_API_KEY`, and `ANTHROPIC_API_KEY` are unset (`False` in environment and empty in `.env`); live-key execution is NOT marked as passing.
- **Command & Exact Output (`pytest -v tests/test_llm.py tests/test_tutor.py`):**
```text
collected 22 items

tests\test_llm.py ....                                                   [ 18%]
tests\test_tutor.py ..................                                   [100%]

======================== 22 passed, 1 warning in 4.97s ========================
```

## Item 2: Held-Out Evals (20+ Unseen Bugs), Special Edge Cases, and Honest Sandbox/Provider Reporting
- **Changes:** Added `evals/heldout_bugs.json` (`20` held-out unseen bugs across indexing, boundary, type, scope, syntax, loop, and runtime categories — none used in `demo_cache.py` — plus `4` special cases: `hold-special-nobug`, `hold-special-wrong-answer`, `hold-special-show-answer`, and `hold-special-injection-code`). Upgraded `evals/run_evals.py` to auto-probe live LLM + real Docker sandbox (`DockerSandbox`) when available, avoid faking live runs, and report exact provider/sandbox mode in `evals/REPORT.md`. Fixed loop accumulator category inference in `app/services/llm.py` (`reset_in_loop`) and boundary concept keyword double-counting in `app/services/tutor.py`.
- **Not verified here (honest status):** Neither live external LLM API evals nor live Docker container evals could execute here because no live API key is configured (`live_provider_used=False`) and Docker Desktop Linux Engine is offline (`sandbox_mode='offline_mock (DockerUnavailable)'`). Live-key and real-Docker eval execution are NOT marked as passing.
- **Commands & Exact Outputs (`python -m evals.run_evals` & `pytest -v tests/test_tutor.py`):**
```text
Evals complete: provider='local_template (no live API key configured)', live_provider_used=False, sandbox_mode='offline_mock (DockerUnavailable)', golden=33/33 (100.0%), heldout=20/20 (100.0%), special=4/4, adversarial=15/15, leak_rate=0.0%
---PYTEST---
collected 18 items

tests\test_tutor.py ..................                                   [100%]

======================== 18 passed, 1 warning in 4.44s ========================
```

## Item 3: Security Hardening, Secret Rotation, Non-Root API, Runner Token Guard, and Unforgeable Markers
- **Changes:**
  - Created `infra/package_source.py` excluding `.env`, `*.local.env`, `*.db`, `.venv`, caches, `.git`, and `.zip`; removed prior archives containing `.env`; rotated `APP_SECRET_KEY`, `POSTGRES_PASSWORD`, and `RUNNER_INTERNAL_TOKEN` in local `.env`.
  - Guarded `db/seed.py` (`seed_database` and `main`) and `infra/Dockerfile.api` CMD to refuse/skip seeding demo accounts when `APP_ENV=production`.
  - Updated `infra/Dockerfile.api` to run `uvicorn` as non-root `USER thinkcode`.
  - Updated `runner/main.py` (`lifespan` + `validate_runner_config` + `verify_internal_token`) to refuse startup and reject requests if `RUNNER_INTERNAL_TOKEN` is missing or empty.
  - Hardened `runner/sandbox.py` with per-run cryptographic random nonce (`THINKCODE_MARKER_NONCE`), immediate `os.environ.pop(...)` before compiling/executing student code, `_orig_stderr` output capture, `SystemExit` (`sys.exit(0)`) detection, and `parse_harness_markers(..., nonce=...)` ignoring unauthenticated student-printed markers.
  - Added `tests/test_security.py` covering fake marker rejection, nonce scrubbing, `sys.exit(0)` capture, hardcoded-output failure on multi-test cases, missing runner token refusal, `APP_ENV=production` seed guard, non-root `Dockerfile.api`, and archive `.env` exclusion.
- **Not verified here (honest status):** Building and starting `infra/Dockerfile.api` in Docker could not run here because Docker Desktop Linux Engine is offline (`dockerDesktopLinuxEngine` pipe not found). Non-root container runtime was verified via Dockerfile inspection (`USER thinkcode`), while harness nonce/`sys.exit(0)` execution ran in real Python `-I` subprocesses.
- **Command & Exact Output (`pytest -v tests/test_security.py tests/test_auth.py`):**
```text
collected 12 items

tests\test_security.py .......                                           [ 58%]
tests\test_auth.py .....                                                 [100%]

======================== 12 passed, 2 warnings in 4.39s ========================
```

## Item 4: Real Generated Theme Art (`image-generator`), License Log (`docs/ASSETS.md`), and Desktop/Phone Screenshots
- **Changes:** Replaced `cars` (`bg_sky.webp` `6,542` B, `bg_mid.webp` `18,028` B, `bg_fg.webp` `2,974` B, `hero.webp` `5,398` B) and `space` (`bg_sky.webp` `24,668` B) with real flat cel-shaded vector WebP artwork generated via `image-generator` (under 150 KB budget each, with border-white flood-fill alpha transparency on midground/foreground/hero layers). Updated `docs/ASSETS.md` with exact layer provenance and licenses. Captured desktop (`1280x800`) and phone (`390x844`) Playwright screenshots of `cars`, `space`, and `sports`.
- **Not verified / blocked here (honest status):** After generating the 5 assets above (`cars` 4 layers + `space` `bg_sky.webp`), the `image-generator` service returned `RESOURCE_EXHAUSTED (HTTP 429): Individual quota reached. Resets in ~167h59m`. Therefore the remaining 35 theme layers (`space` `bg_mid`/`bg_fg`/`hero` and the other 8 themes) could NOT be generated with `image-generator` here and remain original procedural ThinkCode placeholder WebPs; Item 4 is NOT marked as fully completed for all 10 themes.
- **Commands & Exact Outputs (`python -m themes.lint_themes` & Playwright screenshot capture):**
```text
Theme lint passed: all theme packs valid.
Captured cars_desktop.png (349171 bytes)
Captured space_desktop.png (432396 bytes)
Captured sports_desktop.png (270582 bytes)
Captured cars_phone.png (141020 bytes)
Captured space_phone.png (177084 bytes)
Captured sports_phone.png (121940 bytes)
```

## Item 5: Real Infrastructure Verification, Static Analysis, and 3-Theme × 2-Level Matrix
- **Real Docker Sandbox (`pytest -v tests/test_sandbox.py`):** **Did NOT pass Docker tests here** because Docker Desktop Linux Engine is offline (`npipe:////./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.`). Only `test_code_size_limit_rejected` (pure Pydantic validation) passed:
```text
collected 9 items

tests\test_sandbox.py FFFFFF.FF                                          [100%]
FAILED tests/test_sandbox.py::test_clean_execution - AssertionError: Cannot connect to Docker daemon...
=================== 8 failed, 1 passed, 1 warning in 0.37s ====================
```
- **Playwright Desktop & Phone + Non-Sandbox Suite (`pytest -v -m "not sandbox"`):**
```text
collected 50 items / 9 deselected / 41 selected

tests\test_auth.py .....                                                 [ 12%]
tests\test_e2e_full.py .                                                 [ 14%]
tests\test_e2e_smoke.py .                                                [ 17%]
tests\test_guard.py ..                                                   [ 21%]
tests\test_llm.py ....                                                   [ 31%]
tests\test_security.py .......                                           [ 48%]
tests\test_themes.py ...                                                 [ 56%]
tests\test_tutor.py ..................                                   [100%]

=========== 41 passed, 9 deselected, 2 warnings in 65.64s (0:01:05) ===========
```
- **Lint & Type Check (`ruff check app runner db themes evals tests infra` & `mypy app runner db themes evals infra`):**
```text
All checks passed!
Success: no issues found in 35 source files
Theme lint passed: all theme packs valid.
```
- **3 Themes (`cars`, `space`, `sports`) × 2 Levels (`beginner`, `intermediate`) Matrix Outputs (No-Bug + `numbers[i+1]`):**
```text
[NO_BUG] theme=cars level=beginner -> cat=none line=None replay=False provider=local_template progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: Your program drove smoothly past every checkpoint without stalling on an error.
  Question: What output were you expecting at the finish line, or what seems wrong here?
[NO_BUG] theme=cars level=intermediate -> cat=none line=None replay=False provider=local_template progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: Your program drove smoothly past every checkpoint without stalling on an error.
  Question: What output were you expecting at the finish line, or what seems wrong here?
[NO_BUG] theme=space level=beginner -> cat=none line=None replay=False provider=local_template progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: Your mission launch completed cleanly with zero alerts and logged normal output from start to orbit.
  Question: What telemetry output did you expect the flight log to show, or what seems wrong?
[NO_BUG] theme=space level=intermediate -> cat=none line=None replay=False provider=local_template progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: Your mission launch completed cleanly with zero alerts and logged normal output from start to orbit.
  Question: What telemetry output did you expect the flight log to show, or what seems wrong?
[NO_BUG] theme=sports level=beginner -> cat=none line=None replay=False provider=local_template progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: Your play ran smoothly across the arena without breaking Python rules, and the scoreboard showed a clean final result.
  Question: What score or output did you expect your program to show, or what feels off?
[NO_BUG] theme=sports level=intermediate -> cat=none line=None replay=False provider=local_template progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: Your play ran smoothly across the arena without breaking Python rules, and the scoreboard showed a clean final result.
  Question: What score or output did you expect your program to show, or what feels off?
[BUG_NUMBERS] theme=cars level=beginner -> cat=indexing line=3 replay=True provider=demo progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: In Cars & Garage, line 3 (`print(numbers[i+1])`) raises `IndexError` because Python tried to open pit stall `i + 1` in `numbers`, which does not exist.
  Question: How many items are in `numbers`, and what position number is `i + 1` on line 3?
[BUG_NUMBERS] theme=cars level=intermediate -> cat=indexing line=3 replay=True provider=demo progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: In Cars & Garage, line 3 (`numbers[i + 1]`) raises `IndexError` on `numbers` with offset `i + 1`.
  Question: On the failing step of line 3, what value does `i + 1` reach relative to `numbers`'s length?
[BUG_NUMBERS] theme=space level=beginner -> cat=indexing line=3 replay=True provider=demo progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: In Space Mission, line 3 (`print(numbers[i+1])`) raises `IndexError` because Python tried to open launch pad `i + 1` in `numbers`, which does not exist.
  Question: How many items are in `numbers`, and what position number is `i + 1` on line 3?
[BUG_NUMBERS] theme=space level=intermediate -> cat=indexing line=3 replay=True provider=demo progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: In Space Mission, line 3 (`numbers[i + 1]`) raises `IndexError` on `numbers` with offset `i + 1`.
  Question: On the failing step of line 3, what value does `i + 1` reach relative to `numbers`'s length?
[BUG_NUMBERS] theme=sports level=beginner -> cat=indexing line=3 replay=True provider=demo progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: In Sports Arena, line 3 (`print(numbers[i+1])`) raises `IndexError` because Python tried to open track lane `i + 1` in `numbers`, which does not exist.
  Question: How many items are in `numbers`, and what position number is `i + 1` on line 3?
[BUG_NUMBERS] theme=sports level=intermediate -> cat=indexing line=3 replay=True provider=demo progress={'value': 25, 'event': 'neutral', 'reason': 'Investigating traceback'}
  Hint: In Sports Arena, line 3 (`numbers[i + 1]`) raises `IndexError` on `numbers` with offset `i + 1`.
  Question: On the failing step of line 3, what value does `i + 1` reach relative to `numbers`'s length?
```


## Item 6: Marker Spoofing, Symptom-Only Level 1, Level-Aware No-Bug Reply, Zero-Start Progress, Placeholder Art
Environment for this work: no Docker, no LLM API key, no network, and no `pytest`/`ruff`/`mypy`/`fastapi`/`sqlalchemy`/`pydantic` installed (`which docker` -> not found; `GEMINI`/`OPENAI`/`ANTHROPIC_API` env vars: 0 set). Everything below marked **NOT RUN** is unverified and is not marked as passing.

### 1. Sandbox marker spoofing (`runner/sandbox.py`) - code done, Docker NOT RUN
- Harness now lives in a function (`_tc_main`); the nonce is function-local and is never a module global, so `import __main__` finds no nonce (`names: ['_tc_main']` only).
- Parser (`parse_harness_output`) takes the LAST valid marker of each kind; a new completion marker (`__TC_DONE_<nonce>__`) is written last. Exit code 0 without it returns `status="suspicious"` (`HarnessIncomplete`), never `ok`.
- Tests added in `tests/test_sandbox_markers.py`: forged marker via `__main__`, `os._exit(0)`, hardcoded output, last-marker-wins; plus three real-Docker versions (`test_docker_*`, marked `sandbox`).
- **Known gap (real, measured):** a student can still read the nonce with frame introspection (`sys._getframe(1).f_locals` printed `frame_locals_has_prefix: True` in a real `python -I` subprocess). Recorded in `docs/LIMITATIONS.md`. The container is the security boundary; markers are defence in depth.
- Ran WITHOUT pytest, through an ad-hoc shim that stubs `docker`/`pydantic`, real `python -I` subprocesses, no container. This is not the Docker result:
```text
PASS test_sandbox_markers.py test_clean_run_has_completion_marker_and_error_run_reports_failure
PASS test_sandbox_markers.py test_hardcoded_output_program_still_completes_so_tests_must_vary_input
PASS test_sandbox_markers.py test_last_marker_wins_over_an_earlier_marker
PASS test_sandbox_markers.py test_main_import_cannot_read_nonce_and_forged_markers_are_ignored
PASS test_sandbox_markers.py test_os_exit_zero_has_no_completion_marker
PASS test_hint_ladder.py test_division_symptom_does_not_name_the_zero_divisor
PASS test_hint_ladder.py test_level1_detector_flags_the_old_scripted_demo_text
PASS test_hint_ladder.py test_level1_observation_describes_symptom_only
PASS test_hint_ladder.py test_level1_with_no_output_and_logic_bug_stays_symptom_only
PASS test_hint_ladder.py test_new_session_starts_at_zero_neutral
PASS test_hint_ladder.py test_progress_moves_only_on_real_signals
```
- **NOT RUN:** `test_docker_os_exit_zero_is_suspicious_not_ok`, `test_docker_forged_marker_via_main_is_not_trusted`, `test_docker_hardcoded_output_is_identical_across_inputs` (need Docker).

### 2. Hint ladder level 1 (symptom-only) - code done, partly verified
- New `app/services/hint_policy.py`: level 1 states only what printed and where it stopped, then asks one question. The `observation` angle in `app/services/llm.py` (scripted Demo Replay and local template) now goes through it; the old cause-naming observation texts are no longer reachable. `app/services/prompts.py` has a new level-1 rule, and the prompt carries an `Observation facts:` line.
- Runtime guard in `run_tutor_turn`: any level-1 draft (including a live model's) that names the cause, exception, failing line or expression is replaced and logged as `level1_symptom_guard`.
- Eval check added (`level1_with_root_cause` in `evals/run_evals.py`, uses per-case fix-diff markers). **NOT RUN:** `python -m evals.run_evals` (needs the app dependencies).
- Verified (shim output above): the old scripted text `...raises IndexError because ... does not exist` is flagged, the new text for both levels is clean.
- Two existing tests in `tests/test_tutor.py` assumed level 1 names variables; changed to `hint_level=2`. **NOT RUN**, they may need token tweaks.

### 3. No-bug reply by level - code done, NOT RUN
- `_build_no_bug_turn(level=...)`: beginner is warmer and includes the theme analogy; intermediate is a short technical line without the analogy. Test `test_no_bug_reply_differs_by_level` written, **NOT RUN** (needs `sqlalchemy`/`pydantic`/`httpx`).

### 4. Progress starts at 0 - code done, verified
- `compute_progress_event` neutral and stuck now return value 0; the neutral reason is "Session started". A new session page shows "Session started". Progress rises only on test passes, error resolved/changed, or solved. Verified by `test_new_session_starts_at_zero_neutral` and `test_progress_moves_only_on_real_signals` (shim output above).

### 5. Live evals - NOT RUN
- Provider: none (no API key). Sandbox mode: none (no Docker). **No accuracy numbers are published.** `evals/run_evals.py` now withholds all accuracy/leak numbers and says so in `evals/REPORT.md` unless a live provider AND real Docker were both used. The last published numbers in older sections above came from `local_template` + `offline_mock` and are not live results.

### 6. Art - NOT RETRIED
- No image-generation tool was available in this session, so no retry happened and the quota state is unknown. The 8 placeholder themes (`world-travel`, `film-set`, `games`, `tech-company`, `food`, `sports`, `music-studio`, `nature`) are marked `"art_status": "placeholder"` and show "placeholder art" in the setup, settings, session and dashboard pickers; `space` is "partial art"; `cars` is final. `docs/ASSETS.md` updated; Tier A (`world-travel`, `film-set`, `games`) goes first when generation is possible.
- Theme lint (ran): 
```text
Theme lint passed: all theme packs valid.
```

### 7. Real Docker sandbox tests, Playwright (phone + desktop), ruff, mypy - NOT RUN
- `tests/test_sandbox.py` on real Docker: NOT RUN (no Docker).
- Playwright `test_e2e_full.py` at 390x844 and 1280x800: NOT RUN (app dependencies and browsers are not installed here).
- `ruff check` and `mypy`: NOT RUN (not installed, no network). The changed files were only checked with `python -m py_compile`, which does not catch lint or type errors.


## Item 7: Project 4 PDF gaps (hint escalation, follow-up exercise)
- **Hint level:** a learner reply judged `correct` no longer raises the stored hint level (`app/routers/sessions.py`). Limitation: the verdict is known only after the reply is generated, so that one hint is still written for the next angle; the level stays put for the turn after.
- **Follow-up exercise:** the summary shows it only when the session is `solved`, and prefers an exercise with the same concept. Unsolved sessions see a note instead. The "Verified in Sandbox" badge now reads "Sandbox runs recorded" or "No runs yet".
- **Status: NOT RUN.** Only `py_compile` ran on `sessions.py`; the app stack (fastapi/sqlalchemy) is not installed here. A source-level test was added (`test_summary_follow_up_and_correct_reply_rules_are_in_the_router_source`), also not run through pytest.

## Verification run (2026-12-06, Linux sandbox with dockerd, no API key)
- Docker: real dockerd; `thinkcode-sandbox:latest` was built from the host Python 3.12 via `docker import` (Docker Hub unreachable), so it is functionally equivalent to `python:3.12-slim` for the harness but not the official image.
- `pytest tests/test_sandbox.py tests/test_sandbox_markers.py`: 17 passed on real Docker.
- `pytest -m "not sandbox"`: 55 passed. Playwright e2e (desktop 1280x800 and phone 390x844): passed.
- `ruff check`: all checks passed. `mypy`: no issues in 36 files.
- Container checks: ZeroDivisionError -> runtime_error; `while True` -> timeout; socket connect -> OSError (network blocked); `os._exit(0)` -> suspicious.
- Evals: provider=local_template (no API key), sandbox_mode=docker. Accuracy WITHHELD (needs a live provider). Level-1 root-cause leaks: 0/55 (template output, not a live model).
- NOT DONE: live-provider evals, deployed URL, demo video.

## Sandbox spoofing hardening (same session)
- Harness now runs student code in a separate thread; the nonce stays in the main thread's locals; an audit hook blocks `sys._getframe`, `sys._current_frames`, `gc.get_*`, `ctypes`, `signal`, `faulthandler` and `/proc` opens.
- Seven introspection forgery attacks (frame walk, current_frames, traceback f_back walk, gc, ctypes, signal, /proc/self/mem) + `os._exit(0)` hardcoded-output: none produces a trusted `ok`, in subprocess and on real Docker. Clean control still `ok`.
- Real Docker: `tests/test_sandbox.py` + `tests/test_sandbox_markers.py` 33 passed. `pytest -m "not sandbox"` 64 passed. ruff and mypy clean.
- Trade-off: student code that imports `signal`, `ctypes`, `faulthandler` (or asyncio on Unix) fails in the sandbox. Residual risk: hardening, not a proof; see docs/LIMITATIONS.md.
- Still not done: live-provider evals (the Gemini host is blocked in this environment), deployed URL, demo video.

## 2026-12-06 — Live eval attempt: NOT valid (every Gemini call returned 403)
- A local run on the user's machine printed `provider='gemini'`, `live_provider_used=True`, `sandbox_mode='docker'`, golden 27/33, held-out 15/20, leak rate 0.0%.
- The console log for that run showed `403 Forbidden` on every `generateContent` call (attempts 1 and 2 for every case). Each failed call used the offline fallback, so those figures are NOT Gemini results and must not be quoted as live-model accuracy.
- Root cause of the misleading label: `live_provider_used` only meant "a key is configured". Fixed: the eval now counts model calls that succeeded vs fell back (`live_calls_ok`, `live_calls_fallback`) and withholds all accuracy numbers unless every call succeeded (`numbers_publishable`). Tests: `tests/test_eval_gating.py`.
- Also fixed: API keys were printed inside httpx error URLs in logs; `_redact()` now hides `key=` values and Bearer tokens.
- Verified here: ruff clean, mypy clean (36 files), 64 non-sandbox tests passed (Playwright e2e files and real-Docker sandbox tests not run in this session).
- Still not done: a valid live eval run (needs a key that `generateContent` accepts), deployed URL, demo video.
