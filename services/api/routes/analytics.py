import os
from typing import Literal

from fastapi import APIRouter, Query

from services.api.db import query
from services.api.services.analytics import entity_leaderboard, trends
from services.api.services.narrative import plain_text
from services.api.services.storylines import suggestions as story_suggestions
from services.shared.feeds import get_feeds

router = APIRouter()


@router.get('/trends')
def get_trends(hours: int = Query(24, ge=1, le=720)):
    return trends(hours)


@router.get('/entities')
def entities(limit: int = Query(20, ge=1, le=100), hours: int = Query(24, ge=1, le=720)):
    rows = entity_leaderboard(query, limit, hours)
    return [{key: plain_text(value) if isinstance(value, str) else value for key, value in row.items()} for row in rows]


@router.get('/sources')
def sources(domain: Literal['news', 'research'] = 'news'):
    from services.scraper.research import ACADEMIC_PROVIDERS

    counts = {row['source']: row for row in query(
        'SELECT a.source,count(*) AS articles,count(e.article_id) AS enriched,max(a.scraped_at) AS last_ingested_at '
        'FROM raw_articles a LEFT JOIN enriched_insights e ON a.id=e.article_id WHERE a.domain=%s GROUP BY a.source', (domain,)
    )}
    feeds = [feed for feed in get_feeds() if feed.get('domain', 'news') == domain]
    if domain == 'research':
        feeds.extend({'id': key, 'name': name, 'short_name': name, 'domain': domain, 'category': 'Research'}
                     for key, name in ACADEMIC_PROVIDERS.items())
    return {
        'poll_interval_seconds': 3600 if domain == 'research' else int(os.getenv('SCRAPE_INTERVAL_SECONDS', '300')),
        'sources': [
            {**feed, 'articles': counts.get(feed['id'], {}).get('articles', 0),
             'enriched': counts.get(feed['id'], {}).get('enriched', 0),
             'last_ingested_at': counts.get(feed['id'], {}).get('last_ingested_at')}
            for feed in feeds
        ],
    }


@router.get('/api/suggestions')
@router.get('/suggestions')
def suggestions(domain: Literal['news', 'research'] = Query('news')):
    if domain == 'research':
        rows = [
            'Do overhead extensions grow triceps more than pushdowns?',
            'How much daily creatine supports strength and muscle growth?',
            'What does recent research say about sleep loss and muscle recovery?',
            'Does protein timing change muscle growth?',
            'How does resistance training frequency affect strength gains?',
        ]
        return {'suggestions': [{'text': text, 'category': 'Research'} for text in rows]}
    result = story_suggestions(query)
    result['suggestions'] = result.get('suggestions', [])[:5]
    result['max_prompts'] = 5
    return result
