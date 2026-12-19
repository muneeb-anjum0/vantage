from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
from services.api import main
from services.api.routes import analytics, health, search
from services.api.services import storylines
client=TestClient(main.app)


@pytest.fixture(autouse=True)
def reset_story_cache(monkeypatch):
    monkeypatch.setattr(search, 'encode_query', lambda text: [0.0] * 768)
    monkeypatch.setattr(storylines,'CACHE',{'at':0,'suggestions':[]})
    monkeypatch.setattr(search.search_cache, 'get', lambda *args: None)
    monkeypatch.setattr(search.search_cache, 'put', lambda *args: None)


def test_index():
    assert client.get('/').status_code==200


def test_health(monkeypatch):
    class Redis:
        def get(self,key):return None
        def hgetall(self,key):return {'done':'3'} if key=='telemetry:queue' else {'timestamp':'1'}
    monkeypatch.setattr(health, 'redis_client', lambda: Redis())
    assert client.get('/health').json()['queue']['done']==3


def test_validation():
    assert client.get('/search?q=a&sentiment=wrong').status_code==422
    assert client.get('/search?q=a&mode=wrong').status_code==422
    assert client.get('/search?q=a&limit=11').status_code==422
    assert client.get('/entities?limit=0').status_code==422
    assert client.get('/trends?hours=0').status_code==422


def test_trends(monkeypatch):
    monkeypatch.setattr(analytics, 'trends', lambda hours: {'hours': hours, 'sources': []})
    assert client.get('/trends?hours=12').json()['hours']==12


def test_entities(monkeypatch):
    monkeypatch.setattr(analytics, 'query', lambda *args: [{'entity': 'NVIDIA', 'mentions': 2}])
    assert client.get('/entities').json()[0]['mentions']==2


def test_search_modes(monkeypatch):
    article={'id':1,'title':'GPU news','similarity':.9,'source':'nvidia_developer','sentiment_label':'positive','summary':'GPU infrastructure reporting','url':'https://example.com','entities':[],'rerank_score':2.4}
    monkeypatch.setattr(search, 'retrieve', lambda *args: ([article], {'total_ms': 12}))
    result=client.get('/search?q=GPU').json()
    assert result['articles'][0]['rerank_score']==2.4
    assert result['mode_used']=='instant'
    monkeypatch.setattr(search, 'admission',lambda *args:(None,'GPU busy. Showing Instant Brief.'))
    result=client.get('/search?q=GPU&mode=ai_brief').json()
    assert result['mode_requested']=='ai_brief' and result['mode_used']=='instant'
    assert 'GPU busy' in result['status_note']
    monkeypatch.setattr(search, 'admission',lambda *args:('/synthesize?ticket=example',None))
    assert client.get('/search?q=GPU&mode=ai_brief').json()['mode_used']=='ai_brief'
    assert client.get('/search?q=GPU&mode=summary').json()['mode_used']=='summary'
    assert client.get('/search?q=GPU&mode=synthesis').json()['mode_used']=='summary'


def test_sources_include_zero_count_feeds(monkeypatch):
    monkeypatch.setattr(analytics, 'query', lambda *args: [{'source': 'lobsters', 'articles': 23, 'enriched': 20, 'last_ingested_at': None}])
    payload=client.get('/sources').json()
    assert len(payload['sources'])>=45
    assert next(s for s in payload['sources'] if s['id']=='lobsters')['articles']==23
    assert next(s for s in payload['sources'] if s['id']=='the_news')['articles']==0
    assert payload['poll_interval_seconds']==300


def test_suggestions_cluster_metadata(monkeypatch):
    now=datetime.now(timezone.utc)
    rows=[{'id':i*2+1,'title':'Current'+chr(0x2014)+f'headline {i}','source':'dawn','event_at':now,'sentiment_label':'negative',
           'peer_id':i*2+2,'peer_title':f'Peer reporting {i}','peer_source':'npr_world','peer_event_at':now,'peer_sentiment_label':'neutral','similarity':.85} for i in range(14)]
    monkeypatch.setattr(analytics, 'query', lambda *args: rows)
    payload=client.get('/suggestions').json()
    assert len(payload['suggestions'])==5
    assert all('How are outlets covering' not in row['text'] and row['text'].endswith('?')
               for row in payload['suggestions'])
    assert all(row['source_count']==2 for row in payload['suggestions'])
    assert all(chr(0x2014) not in row['text'] for row in payload['suggestions'])
    assert payload['similarity_threshold']==.8
    assert payload['max_prompts']==5


def test_research_suggestions_are_natural_and_limited_to_five():
    prompts = client.get('/api/suggestions?domain=research').json()['suggestions']
    assert len(prompts) <= 5
    assert prompts[0]['text'] == 'Do overhead extensions grow triceps more than pushdowns?'
    assert all('How are outlets covering' not in row['text'] for row in prompts)


def test_suggestions_empty_database(monkeypatch):
    monkeypatch.setattr(analytics, 'query', lambda *args: [])
    assert client.get('/suggestions').json()['suggestions']==[]


def test_health_preserves_refresh_timestamp(monkeypatch):
    class Redis:
        def get(self,key):return None
        def hgetall(self,key):
            if key=='telemetry:queue':return {'done':'12'}
            if key=='telemetry:scraper':return {'timestamp':'1','last_refreshed_at':'2026-12-14T14:00:00.123456Z','role':'scraper','worker_id':'host-123'}
            return {'timestamp':'1','cpu_util_pct':'15.5','ram_used_mb':'4096'}
    monkeypatch.setattr(health, 'redis_client', lambda: Redis())
    result=client.get('/health').json()
    assert result['last_refreshed_at']=='2026-12-14T14:00:00.123456Z'
    assert result['scraper']['role']=='scraper'
    assert result['scraper']['worker_id']=='host-123'
    assert result['gpu_worker']['cpu_util_pct']==15.5


def test_expired_synthesis_ticket():
    assert client.get('/synthesize?ticket='+'x'*32).status_code==410


def test_both_modes_use_the_same_five_passage_bound(monkeypatch):
    limits=[]
    def retrieve(*args):
        limits.append((args[-2], args[-1]))
        return [], {}
    monkeypatch.setattr(search, 'retrieve', retrieve)
    assert client.get('/search?q=Multi-source&mode=ai_brief&limit=10').status_code==200
    assert client.get('/search?q=Multi-source&mode=instant&limit=10').status_code==200
    assert limits == [(10, 'news'), (10, 'research')] * 2


def test_identical_queries_preserve_the_exact_ranked_article_set_in_both_modes(monkeypatch):
    rows=[{'id':i,'title':f'Cabinet inquiry report {i}','summary':'Related reporting with different phrasing',
           'source':f'outlet_{i}','url':f'https://example.com/{i}','sentiment_label':'neutral',
           'rerank_score':-3.0+i/10,'entities':[]} for i in range(1,11)]
    calls=[];contexts=[]
    def retrieve(*args):
        calls.append(args[2:]);return [dict(row) for row in rows],{}
    monkeypatch.setattr(search, 'retrieve', retrieve)
    monkeypatch.setattr(search, 'admission',lambda q,articles:(contexts.append(articles) or '/synthesize?ticket=example',None))
    params={'q':"How are outlets covering 'Israel's new cabinet approves inquiry into 7 October 2023 attack'?"}
    instant=client.get('/search',params={**params,'mode':'instant'}).json()
    ai=client.get('/search',params={**params,'mode':'ai_brief'}).json()
    assert instant['articles']==ai['articles']==rows[:5]
    assert contexts==[rows[:5]]
    assert len(ai['articles'])==5
    assert calls[0]==calls[1]


def test_redis_result_cache_shares_retrieval_across_response_modes(monkeypatch):
    row={'id':7,'title':'Local AI server update','summary':'GPU inference details','source':'nvidia_developer',
         'url':'https://example.com/story','sentiment_label':'positive','rerank_score':2.2,'entities':[]}
    cache={};retrievals=[];contexts=[]
    def get(*args):return cache.get(args)
    def put(*args):cache[args[:-1]]=args[-1]
    def retrieve(*args):retrievals.append(args);return [dict(row)],{'total_ms':24,'rerank_cached':False}
    monkeypatch.setattr(search.search_cache,'get',get)
    monkeypatch.setattr(search.search_cache,'put',put)
    monkeypatch.setattr(search,'retrieve',retrieve)
    monkeypatch.setattr(search,'admission',lambda query,articles:(contexts.append(articles) or '/synthesize?ticket=cache',None))
    params={'q':'Local AI server update'}
    instant=client.get('/search',params={**params,'mode':'instant'}).json()
    synthesis=client.get('/search',params={**params,'mode':'ai_brief'}).json()
    assert len(retrievals)==1
    assert instant['articles']==synthesis['articles']==contexts[0]
    assert synthesis['timings']['search_cache_hit'] is True


@pytest.mark.parametrize("warming,busy", [(False, False), (True, False), (False, True)])
def test_synthesis_ticket_retains_the_top_five_article_context(monkeypatch, warming, busy):
    from services.api.services import synthesis
    states = iter(([{'state': 'loading', 'loaded': False}] if warming else []) +
                  ([{'loaded': True, 'busy': True, 'batch_ready': True}] if busy else []) +
                  [{'loaded': True, 'busy': False, 'batch_ready': True}])

    class Response:
        def raise_for_status(self):
            return self

        def json(self):
            return next(states)

    class Worker:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, *args, **kwargs):
            return Response()

    monkeypatch.setattr(synthesis.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(synthesis.httpx, 'Client', Worker)
    monkeypatch.setattr(synthesis, 'redis_client', lambda: type('Redis', (), {'set': lambda *args, **kwargs: True})())
    monkeypatch.setattr(synthesis,'TICKETS',{})
    rows=[{'id':i,'title':f'Inquiry report {i}','summary':'Reporting on the inquiry','source':'bbc_world',
           'url':f'https://example.com/{i}','entities':[],'sentiment_label':'neutral'} for i in range(1,11)]
    stream,note=synthesis.admission('Cabinet inquiry',rows)
    assert note is None
    context=synthesis.consume(stream.split('ticket=')[1])
    assert [r['id'] for r in context['articles']]==[r['id'] for r in rows[:5]]
    assert [r['url'] for r in context['articles']]==[r['url'] for r in rows[:5]]


@pytest.fixture(autouse=True)
def offline_planner(monkeypatch):
    from services.shared.planning import Plan
    def stub(q):
        return Plan(intent='search', preferred_domain=q.active_domain, entities=[],
                    semantic_query=q.query), 'test', 0
    monkeypatch.setattr(search, 'plan', stub)
