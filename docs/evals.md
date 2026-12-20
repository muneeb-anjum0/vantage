# Evaluation

The portfolio audit ran the suite in a Python 3.12 container with networking
disabled and no GPU access. The full run returned **344 passed and 1 skipped**.
The skip is the opt-in live reranker benchmark. A focused run covering both
corpora, planning, parsers, evaluation helpers, and brief validation returned
**109 passed**. These are tests of behavior on fixtures. Live accuracy and
performance require a separate run against a populated deployment.

## Reproduce the regression checks

Install Python 3.12 and Node 22. Use the pinned requirements and npm lockfile
to prepare the environment. The build and tests use local dependencies after
installation.

```sh
python -m pip install -r services/api/requirements.txt -r tests/requirements.txt
npm ci --prefix frontend && npm run --prefix frontend build
RUN_LIVE_RERANK_BENCHMARK=0 python -m pytest -q -p no:cacheprovider
```

The focused run uses the same environment:

```sh
python -m pytest -q -p no:cacheprovider tests/test_corpora.py tests/test_planner.py tests/test_parsers.py tests/test_extreme_evaluation.py tests/test_signal_briefs.py
```

## Live checks on the GPU host

The live matrix contains 50 cases in code: 16 standalone News, 11 standalone
Research, 10 conversation turns, 2 domain hints, and 11 guard and noise
cases. It checks cited output, abstention, and follow-up context. It creates
temporary threads and can add studies through live augmentation. Run
it separately from CI after the stack is healthy:

```sh
python scripts/eval_extreme_queries.py --base http://127.0.0.1:8000 --output /tmp/vantage-extreme.json
```

On the GPU host, this command prints uncached rerank timings, snapshots GPU
memory, and reports the worker's last recorded enrichment throughput from
`/health`. The snapshot is a point-in-time reading. The throughput field
measures enrichment rather than response streaming.

```sh
RUN_LIVE_RERANK_BENCHMARK=1 LIVE_API_URL=http://127.0.0.1:8000 python -m pytest -qs tests/test_reranker_latency.py; nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv; curl -fsS http://127.0.0.1:8000/health
```

### 2026-12-20 live readings

- The reranker benchmark ended with `httpx.ReadTimeout: timed out` and
  `1 failed in 51.22s`. It printed no rerank timing sample.
- `nvidia-smi` reported `NVIDIA GeForce GTX 1060 with Max-Q Design, 4643 MiB, 6144 MiB`.
- `/health` reported `docs_per_sec: 4.000699368480481`,
  `batch_latency_ms: 35.00916399934795`, and `batch_size: 1.0` for enrichment.
  The queue reported `pending: 0`, `processing: 0`, `done: 18005`, and `failed: 0`.
