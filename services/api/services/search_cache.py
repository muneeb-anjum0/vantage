import hashlib
import json
import os
from functools import lru_cache

from redis import Redis, RedisError

from services.shared.corpus import version_key


@lru_cache(maxsize=1)
def client():
    return Redis.from_url(os.environ['REDIS_URL'], decode_responses=True,
                          socket_timeout=0.5, socket_connect_timeout=0.5)


def version(domain):
    try:
        return client().get(version_key(domain)) or 'initial'
    except (RedisError, KeyError):
        return 'offline'


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def key(query, sentiment, limit, domain, mode, revision):
    fingerprint = digest("semantic-v6", query.strip().casefold(), sentiment, limit,
                         os.getenv('SEARCH_MIN_RERANK_SCORE', '0.0'),
                         os.getenv('SEARCH_MIN_SIMILARITY', '0.35'))
    return f'rag:{domain}:{mode}:{revision}:{fingerprint}'


def read(name):
    try:
        value = client().get(name)
        return json.loads(value) if value else None
    except (RedisError, KeyError, ValueError):
        return None


def write(name, payload, ttl):
    try:
        client().set(name, json.dumps(payload, separators=(',', ':')), ex=ttl)
    except (RedisError, KeyError):
        pass


def get(*args):
    return read(key(*args))


def put(*args):
    *parts, payload = args
    write(key(*parts), payload, max(1, int(os.getenv('SEARCH_CACHE_TTL_SECONDS', '30'))))
