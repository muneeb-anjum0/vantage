import logging
import os
import time
from functools import lru_cache

import httpx


@lru_cache(maxsize=1)
def client():
    return httpx.Client(timeout=httpx.Timeout(45.0, connect=2.0))


def headers():
    return {'x-worker-token': os.environ.get('SYNTHESIS_TOKEN', '')}


def post_worker(post, endpoint, *, payload, **options):
    url = os.getenv('WORKER_URL', 'http://gpu-worker:8001') + endpoint
    response = post(url, headers=headers(), json=payload, **options)
    if getattr(response, 'status_code', None) in (503, 504):
        logging.getLogger(__name__).info('Retrying worker %s after HTTP %s', endpoint, response.status_code)
        time.sleep(0.35)
        response = post(url, headers=headers(), json=payload, **options)
    return response


def embed_document(text):
    response = post_worker(client().post, '/embed', payload={'text': text[:12000]})
    response.raise_for_status()
    return response.json()['embedding']


def embed_query(text):
    return embed_document('Represent this sentence for searching relevant passages: ' + text)
