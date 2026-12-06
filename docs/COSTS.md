# Estimated Operating Costs (48-Hour Hackathon & Classroom Pilot)

| Component | Configuration | Estimated Monthly Cost (USD) | Notes |
| --- | --- | --- | --- |
| **Linux VPS (API + Runner + Postgres + Caddy)** | 2 vCPU, 4 GB RAM, 80 GB SSD | \$12 – \$24 / mo | Runs `docker compose -f infra/docker-compose.yml -f infra/docker-compose.vps.yml up` |
| **PostgreSQL Storage & Backups** | Self-hosted container on VPS | \$0 extra | Included in VPS disk; managed DB optional (~\$15/mo) |
| **TLS / HTTPS** | Caddy automatic Let's Encrypt | \$0 | Built into `infra/Caddyfile` |
| **LLM API (Live Mode)** | Gemini 2.5 Flash / GPT-4o-mini / Claude Haiku (~1,500 tokens/turn) | ~\$0.50 – \$3.00 / 1,000 turns | Low temperature (`0.2`), concise JSON schema outputs |
| **Offline Demo Mode** | `LLM_PROVIDER=demo`, `DEMO_MODE=true` | \$0 | Replays cached validated responses with zero external calls |
| **Theme Art & Effects** | Procedural WebP + Lottie JSON | \$0 | Generated in-repo with Pillow; no paid stock or API fees |
