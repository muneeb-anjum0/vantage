import os
import math
import time
import threading
from functools import lru_cache
from collections import OrderedDict
from services.shared.entities import clean_entities
from services.api.services.narrative import format_article, summary_snippet

STATE = {'ready': True, 'error': None}
SCORE_LOCK = threading.Lock()
SCORE_CACHE = OrderedDict()
SCORING_CONTEXT = threading.local()


@lru_cache(maxsize=1)
def worker_client():
    import httpx
    return httpx.Client(timeout=httpx.Timeout(45.0, connect=2.0))


FIELDS = "a.id,a.domain,a.authors,a.publication_year,a.study_type,a.journal,a.doi,a.title,a.published_at::text AS published_at,e.sentiment_score,left(a.body,3000) AS body,a.url,a.source,e.sentiment_label,e.entities,1-(e.embedding <=> %s::vector) AS similarity"


def candidates(query, text, vector, *, domain='news'):
    return query('SELECT '+FIELDS+""" FROM raw_articles a
        JOIN enriched_insights e ON e.article_id=a.id WHERE a.domain=%s
        ORDER BY e.embedding <=> %s::vector LIMIT 30""", (str(vector), domain, str(vector)))


def scores(text, pairs):
    SCORING_CONTEXT.backend = 'worker'
    SCORING_CONTEXT.inference_ms = None
    key = (text, pairs)
    with SCORE_LOCK:
        cached = SCORE_CACHE.get(key)
        if cached is not None:
            SCORE_CACHE.move_to_end(key)
            SCORING_CONTEXT.backend = 'cache'
            return cached, True
    response = worker_client().post(
        os.getenv('WORKER_URL', 'http://gpu-worker:8001') + '/rerank',
        headers={'x-worker-token': os.getenv('SYNTHESIS_TOKEN', '')},
        json={'query': text, 'passages': [passage for _, passage in pairs]},
    )
    response.raise_for_status()
    result = response.json()
    values = tuple(float(score) for score in result['scores'])
    if len(values) != len(pairs):
        raise ValueError('Incomplete reranking response')
    SCORING_CONTEXT.backend = result.get('backend', 'worker')
    SCORING_CONTEXT.inference_ms = result.get('inference_ms')
    with SCORE_LOCK:
        SCORE_CACHE[key] = values
        if len(SCORE_CACHE) > 64:
            SCORE_CACHE.popitem(last=False)
    return values, False


def review(text, rows):
    response = worker_client().post(
        os.getenv('WORKER_URL', 'http://gpu-worker:8001') + '/review',
        headers={'x-worker-token': os.getenv('SYNTHESIS_TOKEN', '')},
        json={'query': text, 'passages': [row['title'][:240] + ' ' + summary_snippet(row.get('body'), '', 160) for row in rows]},
    )
    response.raise_for_status()
    selected = response.json()
    return [row for index, row in enumerate(rows, 1) if index in selected]


def retrieve(query, encoder, text, sentiment=None, limit=10, domain="news"):
    start = time.perf_counter()
    rows = candidates(query, text, encoder(text), domain=domain)
    candidate_count=len(rows)
    retrieved = time.perf_counter()
    if rows:
        pairs = tuple((row['id'], row['title']+' '+summary_snippet(row.get('body'),'')) for row in rows)
        values,cached = scores(text,pairs)
        for row,score in zip(rows,values):
            row['rerank_score'] = score
        rows.sort(key=lambda row: (-row['rerank_score'], -row['similarity']))
    else:
        cached = False
    score_floor=float(os.getenv('SEARCH_MIN_RERANK_SCORE','0.0'))
    semantic_floor=float(os.getenv('SEARCH_MIN_SIMILARITY','0.35'))
    reranked = time.perf_counter()
    pool = [row for row in rows if math.isfinite(row['rerank_score'])
            and row['similarity'] >= semantic_floor]
    rows = [row for row in pool if row['rerank_score'] >= score_floor]
    if pool and (len(rows) < 3 or domain == 'research'):
        # A title can be more informative than a truncated passage. Require a
        # separate neural relevance decision before accepting weak candidates.
        shortlist = [row for row in pool if row['rerank_score'] >= score_floor - 8]
        if shortlist:
            rows = review(text, shortlist)
    eligible_count=len(rows)
    if sentiment is not None:
        rows=[row for row in rows if row['sentiment_label']==sentiment]
    finished = time.perf_counter()
    for row in rows:
        if domain == 'research':
            journal = row.get('journal') or row['source']
            row['source_name'] = journal + (f" ({row['publication_year']})" if row.get('publication_year') else '')
        row['entities'] = clean_entities(row.get('entities', []))
    return [format_article(row) for row in rows[:limit]], {
        'retrieval_ms':round((retrieved-start)*1000,2),
        'rerank_ms':round((reranked-retrieved)*1000,2),
        'review_ms':round((finished-reranked)*1000,2), 'total_ms':round((finished-start)*1000,2), 'rerank_cached':cached,
        'candidate_count':candidate_count,'eligible_count':eligible_count,'perspective_count':len(rows),
        'min_rerank_score':score_floor,'min_similarity':semantic_floor,
        'rerank_backend':getattr(SCORING_CONTEXT,'backend','unknown') if candidate_count else 'none',
        'rerank_inference_ms':getattr(SCORING_CONTEXT,'inference_ms',None) if candidate_count else None}
