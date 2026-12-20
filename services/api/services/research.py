import asyncio
import logging

import httpx

from services.api import db
from services.api.services.inference import embed_document
from services.scraper.research import INSERT_STUDY, crossref, europe_pmc, harvest, openalex, plos, unique_studies
from services.shared.corpus import revisions
from services.api.services.search_cache import client
from redis import RedisError

log = logging.getLogger(__name__)


def augment(question):
    async def fetch():
        async def run(provider, topic):
            return (await asyncio.to_thread(harvest, [(provider, topic)], timeout=4))[0]
        return await asyncio.gather(*(run(provider, question) for provider in (europe_pmc, openalex, crossref, plos)))
    batches = asyncio.run(fetch())
    inserted = 0
    for row in unique_studies(batches):
        if db.query("SELECT id FROM raw_articles WHERE external_id=%s AND status='done'", (row['external_id'],)):
            continue
        try:
            vector = embed_document(row['title'] + ' ' + row['body'])
        except httpx.HTTPError:
            log.warning('Live research embedding unavailable')
            break
        with db.get_pool().connection() as conn:
            item = conn.execute(INSERT_STUDY, row).fetchone()
            if not item:
                item = conn.execute('SELECT id FROM raw_articles WHERE external_id=%s AND domain=\'research\'',
                                    (row['external_id'],)).fetchone()
            if not item:
                continue
            conn.execute("""INSERT INTO enriched_insights
                (article_id,sentiment_label,sentiment_score,sentiment_probs,embedding,inference_ms)
                VALUES (%s,'neutral',0,'{"neutral":1,"positive":0,"negative":0}',%s::vector,0) ON CONFLICT(article_id) DO NOTHING""",
                         (item['id'], str(vector)))
            conn.execute("UPDATE raw_articles SET status='done' WHERE id=%s", (item['id'],))
        inserted += 1
    if inserted:
        try:
            client().mset(revisions(('research',)))
        except (RedisError, KeyError):
            log.warning('Could not invalidate research cache')
    return {'added': inserted, 'providers_available': sum(batch is not None for batch in batches)}
