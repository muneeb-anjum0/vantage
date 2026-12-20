import asyncio
import logging
import json
import os
import signal
import socket
import time
from datetime import datetime, timezone

import httpx
from psycopg_pool import AsyncConnectionPool
from redis.asyncio import Redis

from services.scraper.fetcher import fetch_feed, isolated_poll
from services.scraper.research import (
    INSERT_STUDY, LIFE_SCIENCES, TECH, crossref, europe_pmc, harvest, openalex, plos, pubmed, unique_studies,
)
from services.shared.corpus import DOMAINS, REFRESH_PRIORITY, REFRESH_QUEUE, revisions
from services.scraper.registry import INTERVAL, registry

log = logging.getLogger(__name__)


def worker_id():
    return os.getenv('WORKER_ID') or f'{socket.gethostname()}-{os.getpid()}'


async def main():
    logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO'))
    identifier = worker_id()
    redis = Redis.from_url(os.environ['REDIS_URL'], decode_responses=True)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    pool = AsyncConnectionPool(os.environ['DATABASE_URL'], min_size=1, max_size=4, open=False)
    await pool.open()
    next_request = {}
    semaphores = {}
    active = {}

    async def heartbeat():
        while not stop.is_set():
            try:
                metrics = {
                    'worker_id': identifier,
                    'role': 'scraper',
                    'timestamp': time.time(),
                    **active,
                }
                await redis.hset('workers:' + identifier, mapping=metrics)
                await redis.expire('workers:' + identifier, 30)
                await redis.hset('telemetry:scraper', mapping={key: value for key, value in metrics.items() if key != 'worker_id'})
            except Exception:
                log.exception('Scraper heartbeat failed')
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

    async def research_poll():
        jobs = [(provider, topic) for provider, topics in (
            (europe_pmc, LIFE_SCIENCES), (pubmed, LIFE_SCIENCES),
            (openalex, LIFE_SCIENCES + TECH),
            (crossref, ('exercise physiology', 'biomechanics', 'sports nutrition', 'machine learning')),
            (plos, ('exercise physiology', 'nutrition', 'psychology', 'medicine')),
        ) for topic in topics]
        results = await asyncio.to_thread(harvest, jobs)
        inserted = 0
        async with pool.connection() as conn:
            for row in unique_studies(results):
                inserted += (await conn.execute(INSERT_STUDY, row)).rowcount
        if inserted:
            await redis.mset(revisions(('research',)))
        return inserted, sum(batch is not None for batch in results), sum(batch is None for batch in results)

    heartbeat_task = asyncio.create_task(heartbeat())
    timeout = httpx.Timeout(15.0, connect=5.0)
    try:
        async with httpx.AsyncClient(http2=True, timeout=timeout, follow_redirects=True) as client:
            next_poll = 0
            next_research = 0
            while not stop.is_set():
                job = await redis.lpop(REFRESH_QUEUE)
                job_key = 'refresh:job:' + job if job else None
                target = await redis.hget(job_key, 'domain') if job else None
                now = time.monotonic()
                if not target and now < next_poll:
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=min(1, next_poll - now))
                    except asyncio.TimeoutError:
                        pass
                    continue
                started_at = datetime.now(timezone.utc).isoformat()
                if job_key and target:
                    async with redis.pipeline() as pipe:
                        pipe.hset(job_key, mapping={'state': 'ingesting', 'started_at': started_at})
                        for domain in DOMAINS if target == 'all' else (target,):
                            pipe.set(REFRESH_PRIORITY + domain, started_at, ex=900)
                        await pipe.execute()
                poll_research = target in ('research', 'all') or (not target and now >= next_research)
                if poll_research:
                    next_research = now + 3600
                if not target:
                    next_poll = now + INTERVAL
                started = time.monotonic()
                feeds = [feed for feed in registry().values()
                         if (feed.get('domain', 'news') == 'news' and target != 'research')
                         or (feed.get('domain') == 'research' and poll_research)]
                tasks = []
                targets = []
                for feed in feeds:
                    for url in feed['urls']:
                        poll = lambda source, target, current=feed: fetch_feed(
                            client, pool, redis, current, target, semaphores, next_request
                        )
                        targets.append({'source': feed['id'], 'url': url})
                        tasks.append(asyncio.create_task(isolated_poll(poll, feed['id'], url)))
                science = asyncio.create_task(research_poll()) if poll_research else None
                results = await asyncio.gather(*tasks, return_exceptions=True)
                inserted = sum(value for value in results if isinstance(value, int))
                failed = sum(value is None or isinstance(value, Exception) for value in results)
                succeeded = len(results) - failed
                if science:
                    try:
                        added, ok, errors = await science
                        inserted += added
                        succeeded += ok
                        failed += errors
                    except Exception:
                        log.exception('Research ingestion failed')
                        failed += 1
                refreshed = datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')
                active = {
                    'last_refreshed_at': refreshed,
                    'inserted': inserted,
                    'sources_ok': succeeded,
                    'sources_failed': failed,
                    'feed_failures': json.dumps([target for target, result in zip(targets, results)
                                                 if result is None or isinstance(result, Exception)]),
                    'batch_latency_ms': (time.monotonic() - started) * 1000,
                    'docs_per_sec': inserted / max(time.monotonic() - started, 0.001),
                }
                await redis.hset('telemetry:scraper', mapping={**active, 'timestamp': time.time()})
                log.info('Scrape completed: %s new articles across %s feed URLs', inserted, len(results))
                if job_key and target:
                    async with pool.connection() as conn:
                        cursor = await conn.execute('SELECT coalesce(max(id),0) FROM raw_articles')
                        last_id = (await cursor.fetchone())[0]
                    await redis.hset(job_key, mapping={'state': 'ingested', 'inserted': inserted,
                        'failed_sources': failed, 'last_id': last_id, 'last_refreshed_at': refreshed})
    finally:
        stop.set()
        heartbeat_task.cancel()
        await asyncio.gather(heartbeat_task, return_exceptions=True)
        await pool.close()
        await redis.aclose()


if __name__ == '__main__':
    asyncio.run(main())
