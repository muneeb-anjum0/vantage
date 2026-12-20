"""Short-lived single-use synthesis tickets and a private-worker SSE proxy."""
import json
import logging
import os
import secrets
import threading
import time
import httpx
from functools import lru_cache
from redis import Redis
from services.shared.feeds import get_feeds

TICKETS = {}
LOCK = threading.Lock()


@lru_cache(maxsize=1)
def redis_client():
    return Redis.from_url(os.environ['REDIS_URL'])


def prioritize():
    try:
        redis_client().set('gpu:interactive_priority', os.getenv('WORKER_ID', 'api'), px=3000)
    except Exception:
        pass


def report(reason, detail):
    logging.getLogger(__name__).warning(json.dumps(dict(event='summary_fallback', reason=reason, detail=detail)))


def admission(text, articles):
    def unavailable(reason, detail):
        report(reason, detail)
        return None, 'Showing the retrieved evidence.'

    prioritize()
    base=os.getenv('WORKER_URL','http://gpu-worker:8001')
    deadline = time.monotonic() + 45
    try:
        with httpx.Client(timeout=3) as client:
            state = client.get(base + '/status').raise_for_status().json()
            if not state.get('loaded') and state.get('state') in {'cold', 'deferred'} and state.get('startup_complete', True):
                client.post(base + '/prepare', headers={'x-worker-token': os.environ['SYNTHESIS_TOKEN']}).raise_for_status()
            while not state.get('loaded'):
                if state.get('state') in {'unavailable', 'error'}:
                    return unavailable('worker_error', state.get('error') or state['state'])
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return unavailable('timeout', 'Model readiness deadline expired')
                time.sleep(min(0.25, remaining))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return unavailable('timeout', 'Model readiness deadline expired')
                state = client.get(base + '/status', timeout=min(3, remaining)).raise_for_status().json()
            while state.get('busy') or not state.get('batch_ready'):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return unavailable('timeout', 'GPU admission deadline expired')
                prioritize()
                time.sleep(min(0.5, remaining))
                state = client.get(base + '/status', timeout=min(3, remaining)).raise_for_status().json()
            prioritize()
    except httpx.HTTPError as exc:
        return unavailable('timeout' if isinstance(exc, httpx.TimeoutException) else 'worker_error', repr(exc))
    with LOCK:
        now=time.time()
        for key in list(TICKETS):
            if TICKETS[key]['expires']<now:del TICKETS[key]
        if len(TICKETS)>=16:
            return unavailable('worker_error', 'Ticket queue full')
        token=secrets.token_urlsafe(32)
        catalog={feed['id']:feed for feed in get_feeds()}
        regions={'dawn':'Pakistan','dawn_sport':'Pakistan','geo_news':'Pakistan','express_tribune':'Pakistan','the_news':'Pakistan','business_recorder':'Pakistan','bbc_world':'United Kingdom','bbc_sport':'United Kingdom','npr_world':'United States','nyt_world':'United States','jerusalem_post':'Israel','al_jazeera':'Qatar / international','middle_east_eye':'United Kingdom / Middle East','middle_east_monitor':'United Kingdom / Middle East'}
        contexts=[]
        source_articles = articles[:5]
        for row in source_articles:
            feed=catalog.get(row['source'],{})
            journal = row.get('journal')
            citation = f"{journal} ({row['publication_year']})" if journal and row.get('publication_year') else journal
            excerpt = ' '.join(str(row.get('excerpt') or row['summary']).split())[:1000]
            aliases = {feed.get('name', row['source']), feed.get('short_name', row['source'])}
            if journal:
                aliases.add(journal)
                aliases.add(citation)
            contexts.append({**{key:row[key] for key in ('id','url','sentiment_label','source')},
                             'title':row['title'][:1000], 'summary':row['summary'][:550],
                             'entities':row.get('entities', [])[:4],
                             'excerpt':excerpt,
                             'published_at':row.get('published_at'), 'sentiment_score':row.get('sentiment_score'),
                             'source_name':citation or row.get('source_name') or feed.get('name',row['source']),
                             **{key:row.get(key) for key in ('domain','publication_year','study_type','journal','doi')},
                             'authors':(row.get('authors') or '')[:160], 'aliases':sorted(aliases),
                             'region':regions.get(row['source'],'International / industry')})
        TICKETS[token]={'query':text,'articles':contexts,'expires':now+90}
    return '/summary?ticket='+token,None


def consume(token):
    with LOCK:
        item=TICKETS.pop(token,None)
    return item if item and item['expires']>=time.time() else None


async def proxy(item):
    def fallback(note, reason='worker_error'):
        report(reason, note)
        return 'data: '+json.dumps(dict(event='fallback',reason=reason,note='AI Brief could not finish. Try the question again.'))+'\n\n'
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(45, connect=5, write=45)) as client:
            async with client.stream('POST',os.getenv('WORKER_URL','http://gpu-worker:8001')+'/synthesize',
                headers={'x-worker-token':os.environ['SYNTHESIS_TOKEN']},
                json={key:item[key] for key in ('query','articles')}) as response:
                if response.status_code!=200:
                    yield fallback(f'Worker returned HTTP {response.status_code}');return
                async for line in response.aiter_lines():
                    yield line+'\n'
    except httpx.TimeoutException as exc:
        yield fallback(repr(exc), 'timeout')
    except Exception as exc:
        yield fallback(repr(exc))
