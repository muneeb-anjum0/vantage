import os
import time
import httpx
from fastapi import HTTPException
from services.api.services import search_cache
from services.api.services.inference import headers
from services.shared.planning import Question, Plan


def plan(question: Question):
    key = 'plan:' + search_cache.digest('semantic-v18', ' '.join(question.query.lower().split()),
                                        question.active_domain, question.model_dump()['history'])
    cached = search_cache.read(key)
    if cached:
        return Plan.model_validate(cached), 'cache', 0
    start = time.monotonic()
    try:
        response = httpx.post(os.getenv('WORKER_URL','http://gpu-worker:8001') + '/plan',
                              json=question.model_dump(), headers=headers(), timeout=75)
        if response.status_code == 504:
            raise httpx.ReadTimeout('Planner busy')
        result = Plan.model_validate(response.raise_for_status().json())
    except (ValueError, httpx.HTTPError) as exc:
        raise HTTPException(503, 'Please retry your question in a moment.') from exc
    search_cache.write(key, result.model_dump(), 3600)
    return result, 'qwen', round((time.monotonic()-start)*1000)
