https://github.com/user-attachments/assets/ba48b532-29f6-4925-8d14-da71f64e4324
# Vantage

Vantage is a self-hosted news and research dashboard that searches local
collections and builds cited briefs on a spare NVIDIA laptop.

**React JSX · Vite · FastAPI · PostgreSQL 17 / pgvector · Redis · DuckDB · PyTorch · Docker Compose**

The pixel typography is intentional. Signal Press and Lab Terminal distinguish
the two corpora, and Inter keeps digits readable. Demo stills belong in
[`docs/assets/`](docs/assets/).

**Reference hardware:** GTX 1060 with 6 GB VRAM. CUDA enrichment and reranking
use FP16. Enrichment defaults to batches of 64 and scales down to 32 or 16.

## How a question moves through the stack

```mermaid
flowchart LR
    Feeds["RSS, Atom, academic APIs"]
    Browser["Browser on LAN or Tailscale"]
    subgraph Compose["Docker Compose"]
        Scraper["scraper"]
        Postgres[("postgres:5432<br/>articles, vector index, threads")]
        Redis[("redis:6379<br/>refresh jobs, cache, telemetry")]
        Worker["gpu-worker:8001<br/>enrichment and inference"]
        API["api:8000<br/>FastAPI, built React SPA, DuckDB trends"]
    end
    Browser -->|"host port 8000"| API
    Feeds --> Scraper
    Scraper --> Postgres
    Scraper <--> Redis
    Postgres -->|"pending rows / SKIP LOCKED"| Worker
    Worker --> Postgres
    Worker --> Redis
    API <--> Redis
    API <--> Postgres
    API -->|"plan, embed, rerank, review, summarize"| Worker
    Feeds -->|"sparse Research results"| API
```

Qwen resolves the query and follow-up context. BGE embeds it for a dense
pgvector search, then a cross-encoder reranks the candidates. Research can
augment sparse results through public academic APIs. Instant Brief formats
retrieved evidence. AI Brief uses a second Qwen pass and checks claims against
retrieved passages before emitting citations.

## Start from a clean clone

Run these three commands from the cloned repository on an NVIDIA host with
Docker Compose and NVIDIA Container Toolkit. Change the example credentials
for a private deployment. See the [setup guide](SETUP.md) for prerequisites
and persistent volumes.

```sh
cp .env.example .env && for volume in pgdata redisdata models api_models; do docker volume create "market-pulse-engine_$volume"; done
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
curl --retry 30 --retry-connrefused --retry-delay 5 -fsS http://localhost:8000/health
```

Open [localhost:8000](http://localhost:8000) and try **What is new in GPU
inference?** The first collection and enrichment pass takes time.

## Collection and operations

News polls every 300 seconds by default and Research polls hourly. Manual
refresh enqueues a Redis job and reports progress through `/api/status`.
The [feed registry](infra/feeds.yaml) lists the sources and per-host delays. RSS polling uses request
timeouts and up to four attempts with exponential backoff and jitter. Redis
keeps normalized URL hashes for 14 days, and PostgreSQL rejects duplicate
external IDs. Research providers also share DOI identities where available.
`/health` reports queue state and scraper and worker telemetry. Feed failures
appear in service logs.

- [Feed catalog and interface](docs/feeds-and-ui.md)
- [Architecture and models](docs/architecture-and-rag.md)
- [Local development, API, and troubleshooting](docs/operations-and-api.md)

## Design tradeoffs and what failed

The composer moved above the dossier after the floating chat box obscured the
source ledger. The command border went from WebGL to canvas to a single SVG
orbit. History now opens directly under its header button.

A Research query for triceps once surfaced a traffic paper called TRICEPS.
Neural review checks the subject when the vector matches are weak. A Google
typo once surfaced a Portuguese report for an English query. News now runs
language detection before reranking. It can still return no evidence when
the remaining candidates are weak.

## Limitations

Feeds can rate-limit, disappear, or expose only a headline or excerpt. Some
source templates and markup change without notice. Language detection is
probabilistic and short News queries default to English. The worker has a
5.2 GiB VRAM guard and a 6,144-token prompt budget for synthesis. Qwen may still
fail to produce a grounded brief. Model downloads and GPU warmup affect cold
starts, and uncached queries need the GPU planner. The dashboard has no
multi-user authentication. Keep it on a trusted network.

## Evaluation

See [evaluation notes](docs/evals.md) for the reproducible CPU regression run
and the separate live GPU commands. The regression suite exercises both
corpora with fixtures.

[Apache License 2.0](LICENSE)
