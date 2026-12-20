# Architecture and retrieval

[Project overview](../README.md) · [Setup](../SETUP.md) · [Operations](operations-and-api.md)

Vantage runs on a headless Ubuntu node called `gpu-node`. Its i7-8750H,
16 GB of DDR4, and GTX 1060 with 6 GB of VRAM serve a Fedora workstation over
LAN or Tailscale. Docker Compose keeps the five services on one host. FastAPI
serves the React build and JSON endpoints on port 8000.

## From source to searchable document

The async scraper reads RSS for News and Europe PMC, PubMed, OpenAlex, and arXiv
for Research. PostgreSQL stores documents and their enrichment in separate
tables. The `domain` column scopes both retrieval paths. Research metadata
includes authors, year, publication type, journal, and DOI where available.
Existing rows were assigned to News by the additive migration.

Redis URL keys suppress repeated feed work. PostgreSQL enforces unique IDs,
including DOI based research IDs. Results also deduplicate canonical URLs.
Cross-publisher wire copies can remain when they have distinct URLs. Keeping
publisher links is useful, but their presence does not establish independent
confirmation.

Workers atomically claim pending rows with `FOR UPDATE SKIP LOCKED`. Stale
claims return to the queue. Manual refresh requests give new documents priority
for embedding. DuckDB reads PostgreSQL for News trends without a separate
warehouse.

## Retrieval and latency

The worker runs Qwen at `/plan` with the question and up to two recent turns
from the same workspace. Redis reuses plans for an hour when the domain,
question and context match. If the planner is unavailable the API returns a retryable
error. Out of scope requests stop before retrieval.

The API embeds the planned phrase with `BAAI/bge-base-en-v1.5` and searches
only the selected corpus using HNSW cosine distance. The worker scores all
30 candidates with `BAAI/bge-reranker-base`. For sparse results and scientific
studies, Qwen reviews the shortlist for topical relevance before perspective
filtering. No entity or literal word match can bypass scoring.

With fewer than three qualifying studies, Vantage sends the planned phrase
to Europe PMC and OpenAlex concurrently. New abstracts are indexed before
another semantic search. Only a manual switch opens another workspace.

Query embeddings and reranking share the worker's private `/embed` and
`/rerank` endpoints. Warm models avoid per-request loading. Redis stores
query embeddings and versioned results. Ingestion, enrichment, and manual
refresh change the relevant corpus version. The worker also caches recent
reranker computations in process.

## Models and trade-offs

Instant Brief organizes retrieved passages deterministically. AI Summary adds
local Qwen generation. The model receives the original question alongside the
resolved search topic and writes an executive lead with question-specific
sections of cited facts. The worker checks that the lead answers the question
and drops repeated or unsupported facts before streaming. Citations resolve
to retrieved URLs. Saved briefings using the older format still open
in History. The API cleans display text on read without rewriting stored turns. An abstract often omits study design details or participant demographics.
Generated claims still need checking against the papers or reporting.

BGE, FinBERT, BERT NER, and BGE reranking use FP16 on CUDA. The worker loads
`Qwen/Qwen2.5-3B-Instruct` in 4-bit mode with `device_map="auto"` and a host memory
budget for offloading. GPU memory has a 5.2 GiB guard and the worker pauses hot
batches at the 95 C ceiling. Inference shares one older GPU, so a long summary
raises latency for interactive search and batch processing. The worker pauses
batches briefly for interactive requests and can fall back to Instant Brief
when synthesis is unavailable. On CPU, ingestion remains available. New chat queries
require a GPU worker with Qwen loaded.

One Compose project, one PostgreSQL database, and a private Redis instance fit
the hardware and make backups straightforward. The React application ships
with the API image. There is no separate frontend runtime or search cluster.


## Cases that tested the limits

A paper on traffic control called TRICEPS once showed up in a muscle query.
Semantic similarity found the acronym, so the worker's relevance review had to
distinguish the subject. A misspelling of Google pulled in Portuguese coverage
even though the query was in English. News now checks language before reranking.
It can still return no evidence when the remaining candidates are weak.

Qwen2.5-3B-Instruct fits our 6 GB GTX 1060 with quantization and CPU offload.
That budget keeps the stack on this laptop, but synthesis can take a minute
or more and a repaired draft can still fail grounding. A bare term such as
`study` has also exposed how sensitive the planner is to its examples.
A cited brief is a reading aid. Open the source when exact details matter.
