# Vantage

I had an older Razer gaming laptop sitting around gathering dust. It still had a
Core i7-8750H, 16 GB of memory and a GTX 1060 with 6 GB of VRAM. It seemed a
shame to leave a useful little machine in a drawer, so I gave it a second job.

Vantage runs it as a quiet, always-on news and market intelligence server on
headless Ubuntu Server. I reach it from my Fedora laptop over the home network
or Tailscale. Stories, models and the database stay on hardware I already own,
so there is no cloud bill to keep an eye on.

Open Vantage to switch between News in Signal Press and Research in Lab Terminal. News covers regional reporting, technology, markets, world events, and
sports across 45+ configured channels. Research searches published studies and
preprints. Both modes offer an Instant Brief or an optional cited AI Summary.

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
        Research["Europe PMC, PubMed, OpenAlex, arXiv"]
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
