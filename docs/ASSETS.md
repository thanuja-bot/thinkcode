# Assets & License Provenance

All theme visuals, layered scenes, and Lottie effects are original assets created for ThinkCode (`CC0-1.0` / project-owned), with zero third-party copyrighted characters, brand logos, or film quotes. All `.webp` layer files remain under the 150 KB budget (`153,600` bytes).

## Art status (picker labels)
- **Final art:** `cars` only (4 of 4 layers generated).
- **Partial art:** `space` (1 of 4 layers generated: `bg_sky.webp`).
- **Placeholder art:** `world-travel`, `film-set`, `games`, `tech-company`, `food`, `sports`, `music-studio`, `nature` (8 themes). These use procedural ThinkCode placeholders and are labelled "placeholder art" in every theme picker.
- **Retry status:** image generation could not be retried in the session that made this change (no image-generation tool was available, so quota state is unknown). The earlier recorded failure was HTTP 429 `RESOURCE_EXHAUSTED`. Tier A themes (`world-travel`, `film-set`, `games`; `cars` is already done) are first in line when generation is available again.

## Theme Packs (10 Launch Themes)
| Theme ID | Tier | Layer Provenance | Effects | License |
| --- | --- | --- | --- | --- |
| `cars` | A | `bg_sky.webp`, `bg_mid.webp`, `bg_fg.webp`, `hero.webp`: AI-generated cel-shaded vector art (`image-generator` -> WebP < 20 KB) | `effects/*.json` (original Lottie JSON) | Project-owned ThinkCode asset (`CC0-1.0`) |
| `space` | B | `bg_sky.webp`: AI-generated cel-shaded vector art (`image-generator`, 24.1 KB); `bg_mid.webp`, `bg_fg.webp`, `hero.webp`: original procedural ThinkCode placeholders *(blocked on `image-generator` HTTP 429 `RESOURCE_EXHAUSTED` quota)* | `effects/*.json` | Project-owned ThinkCode asset (`CC0-1.0`) |
| `world-travel` | A | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |
| `film-set` | A | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |
| `games` | A | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |
| `tech-company` | B | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |
| `food` | B | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |
| `sports` | B | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |
| `music-studio` | B | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |
| `nature` | B | `layers/*.webp`: original procedural ThinkCode placeholders *(`image-generator` quota exhausted)* | `effects/*.json` | Original ThinkCode asset (`CC0-1.0`) |

## Frontend Libraries (Browser Layer)
| Library | Purpose | License |
| --- | --- | --- |
| HTMX (`htmx.org`) | Server-driven HTML updates & SSE | BSD-2-Clause |
| Monaco Editor (`monaco-editor`) | Code editor with textarea fallback | MIT |
| Lottie Web (`lottie-web`) | Effect overlays (`closer`, `stuck`, `solved`) | MIT |
