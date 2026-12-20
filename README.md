# Vantage

I had an older Razer gaming laptop sitting around gathering dust. It still had a
Core i7-8750H, 16 GB of memory and a GTX 1060 with 6 GB of VRAM. It seemed a
shame to leave a useful little machine in a drawer, so I gave it a second job.

Vantage runs it as a quiet, always-on news and market intelligence server on
headless Ubuntu Server. I reach it from my Fedora laptop over the home network
or Tailscale. Stories, models and the database stay on hardware I already own,
so there is no cloud bill to keep an eye on.

This is my local intelligence broadsheet. News opens in orange Signal Press.
Research uses teal Lab Terminal and searches studies and preprints. The News
catalog has 67 channels from 63 publishers. Research has six providers, with
eight arXiv categories shown as one provider in the interface.

A query goes through Qwen for planning, then through a pgvector HNSW search and
a cross-encoder that sorts the candidate passages. Research can bring in more
papers from public APIs when local evidence is thin. Instant Brief shows the
retrieved evidence. AI Brief asks Qwen for a second pass to assemble the dossier
and checks its claims against the cited passages.

I moved the composer above the dossier because the floating chat box covered
the source ledger. The WebGL glow and canvas border also felt out of place and
cost more to draw than the single SVG orbit. History now opens under its button,
and the pixel type has regular digits so I can read telemetry at a glance.

## The shape of it

~~~mermaid
flowchart LR
    Fedora["Fedora laptop<br/>Browser and SSH"]
    Bridge["LAN and Tailscale"]
    Fedora <--> Bridge

    subgraph Sources["News feeds and research providers"]
        Tech["Tech and AI"]
        Markets["Markets"]
        Pakistan["Pakistan"]
        World["World and Middle East"]
        Sports["Sports"]
        Research["Europe PMC, PubMed, OpenAlex, arXiv, Crossref, PLOS"]
    end

    subgraph Vantage["Vantage on the Razer laptop<br/>Ubuntu Server, i7-8750H, GTX 1060 6 GB"]
        subgraph Services["Five Docker services"]
            Scraper["scraper<br/>Async feeds"]
            PostgreSQL[("postgres<br/>PostgreSQL 17 and pgvector")]
            Redis[("redis<br/>Deduplication and coordination")]
            Worker["gpu-worker<br/>Enrichment and local inference"]
            API["api<br/>FastAPI, React SPA and DuckDB"]
        end
        subgraph Models["Five local Transformer models"]
            BGE["BGE base<br/>query and article embeddings"]
            FinBERT["FinBERT<br/>sentiment"]
            NER["BERT NER<br/>entities"]
            Reranker["BGE reranker<br/>relevance"]
            Qwen["Qwen 2.5 3B<br/>planning, relevance and synthesis"]
        end
        subgraph Infra["infra/"]
            FeedFile["feeds.yaml<br/>hot reload"]
            Schema["SQL and migrations"]
        end
        Scraper --> PostgreSQL
        Scraper <--> Redis
        PostgreSQL -->|"SKIP LOCKED queue"| Worker
        Worker --> PostgreSQL
        Worker <--> Redis
        API <--> PostgreSQL
        API <--> Redis
        API -->|"embed and rerank requests"| Worker
        BGE --> Worker
        FinBERT --> Worker
        NER --> Worker
        Reranker --> Worker
        Qwen --> Worker
        FeedFile --> Scraper
        Schema --> PostgreSQL
    end

    Bridge <-->|"Vantage on port 8000"| API
    Tech --> Scraper
    Markets --> Scraper
    Pakistan --> Scraper
    World --> Scraper
    Sports --> Scraper
    Research --> Scraper
~~~

## Explore the project

- [Setup](SETUP.md) walks through CPU and GPU deployment.
- [Architecture and retrieval](docs/architecture-and-rag.md) covers the local models, semantic search, and engineering trade-offs.
- [Feeds and interface](docs/feeds-and-ui.md) covers both corpora and the React experience.
- [Operations and API](docs/operations-and-api.md) documents the JSON contracts, refresh jobs, and tests.
- [The Razer server](docs/razer-server-setup.md) covers the headless host and Tailscale setup.

The source code lives in `frontend/`, `services/`, `infra/`, and `tests/`.


## Run it

Use [SETUP.md](SETUP.md) for a fresh installation. On gpu-node, build and start
the Compose stack with `docker compose up -d --build` using the GPU configuration
from setup. The React code lives in `frontend/` and builds into the API image.
Five containers do the rest: api, scraper, gpu-worker, redis, and postgres.

Run the Python suite with `pytest` and use the Chromium checks in the
[operations guide](docs/operations-and-api.md) for layout and interaction.
Check `/health` first if something stalls, then read the matching service logs.
To shut the host down cleanly from the workstation, run
`ssh -t muneeb@gpu-node "sudo poweroff"`.
