import logging
import time
import httpx
from fastapi import HTTPException
from services.api.services import search_cache
from services.api.services.inference import post_worker
from services.shared.planning import Question, Plan


def plan(question: Question):
    key = 'plan:' + search_cache.digest('semantic-v25', ' '.join(question.query.lower().split()),
                                        question.active_domain, question.model_dump()['history'])
    cached = search_cache.read(key)
    if cached:
        return Plan.model_validate(cached), 'cache', 0
    start = time.monotonic()
    try:
        response = post_worker(httpx.post, '/plan', payload=question.model_dump(), timeout=75)
        result = Plan.model_validate(response.raise_for_status().json())
    except (ValueError, httpx.HTTPError) as exc:
        logging.getLogger(__name__).warning('Worker planning failed: %s', exc)
        raise HTTPException(503, {'code': 'planner_unavailable',
                                  'message': 'The worker could not plan this question. Try again shortly.'}) from exc
    search_cache.write(key, result.model_dump(), 3600)
    return result, 'qwen', round((time.monotonic()-start)*1000)
