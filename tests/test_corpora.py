from fastapi.testclient import TestClient
import pytest

from services.api.main import app
from services.api.routes import corpus, search
from services.api.services import research, retrieval, search_cache
from services.scraper.research import abstract_text, crossref, europe_pmc, openalex, plos


def test_new_academic_providers_share_doi_identity():
    import httpx

    doi = '10.1000/study'

    def response(request):
        if request.url.host == 'api.crossref.org':
            return httpx.Response(200, json={'message': {'items': [
                {'DOI': doi.upper(), 'title': ['Trial'], 'abstract': '<p>Abstract.</p>',
                 'issued': {'date-parts': [[2025]]}},
            ]}})
        return httpx.Response(200, json={'response': {'docs': [
            {'id': doi, 'title': 'Trial', 'abstract': ['Abstract.'], 'publication_date': '2025-01-01'},
        ]}})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        first, second = crossref(client, 'training')[0], plos(client, 'training')[0]
    assert first['external_id'] == second['external_id']
    assert first['body'] == second['body'] == 'Abstract.'
    assert first['publication_year'] == second['publication_year'] == 2025
from services.worker.pipeline.prompting import messages


@pytest.mark.parametrize('question', ['what is 2 + 2?', 'calculate 15% of 400', 'write python code', 'hello', 'recipe for soup'])
def test_intent_gate_skips_retrieval(monkeypatch, question):
    from services.shared.planning import Plan
    monkeypatch.setattr(search, 'plan', lambda q: (Plan(intent='out_of_scope', preferred_domain='news',
                         entities=[], semantic_query='out_of_scope'), 'qwen', 1))
    monkeypatch.setattr(search, 'retrieve', lambda *args: pytest.fail('Unexpected retrieval'))
    response = TestClient(app).get('/api/search', params={'q': question}).json()
    assert response['out_of_scope'] and response['articles'] == []


@pytest.mark.parametrize('domain', ['news', 'research'])
def test_both_rankers_are_scoped(domain):
    def query(sql, args):
        assert 'WHERE a.domain=%s' in sql
        assert domain in args
        return []
    assert retrieval.candidates(query, 'triceps training', [0.0] * 768, domain=domain) == []


def test_live_research_retry(monkeypatch):
    attempts = []
    stored = []
    article = {'id': 1, 'domain': 'research', 'title': 'Triceps training', 'url': 'https://doi.org/10.1000/test',
               'source': 'europe_pmc', 'sentiment_label': 'neutral', 'entities': [], 'summary': 'A training trial.'}
    def retrieve(*args):
        attempts.append(args[-1])
        return stored, {}
    def augment(query):
        stored.append(article)
        return {'added': 1, 'providers_available': 2}
    monkeypatch.setattr(search, 'retrieve', retrieve)
    monkeypatch.setattr(search, 'augment', augment)
    monkeypatch.setattr(search_cache, 'version', lambda _: 'a')
    monkeypatch.setattr(search_cache, 'get', lambda *args: None)
    monkeypatch.setattr(search_cache, 'put', lambda *args: None)
    response = TestClient(app).get('/search', params={'q': 'triceps hypertrophy', 'domain': 'research'}).json()
    assert attempts == ['research', 'research']
    assert response['articles'] == [article]
    assert response['research_augmentation']['added'] == 1


def test_refresh_enqueues_and_changes_both_versions(monkeypatch):
    class Pipeline:
        commands = []
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def __getattr__(self, name):
            return lambda *args, **kwargs: self.commands.append((name, args, kwargs))
    pipe = Pipeline()
    monkeypatch.setattr(corpus, 'redis_client', lambda: type('Redis', (), {'pipeline': lambda self: pipe})())
    client = TestClient(app)
    response = client.post('/api/refresh')
    assert response.status_code == 202
    assert set(pipe.commands[0][1][0]) == {'rag:version:news', 'rag:version:research'}
    assert ('rpush', ('refresh:jobs', response.json()['job_id']), {}) in pipe.commands
    assert client.post('/api/refresh?domain=bad').status_code == 422


def test_cache_namespaces_and_versions(monkeypatch):
    values = {}
    class Cache:
        def get(self, key): return values.get(key)
        def set(self, key, value, ex): values[key] = value
    monkeypatch.setattr(search_cache, 'client', Cache)
    params = ('topic', None, 10)
    search_cache.put(*params, 'news', 'instant', 'v1', {'articles': [1]})
    assert search_cache.get(*params, 'news', 'instant', 'v1') == {'articles': [1]}
    for scope in [('research', 'instant', 'v1'), ('news', 'instant', 'v2'), ('news', 'summary', 'v1')]:
        assert search_cache.get(*params, *scope) is None


def test_research_provider_dispatch_and_prompt(monkeypatch):
    monkeypatch.setattr(research, 'harvest', lambda jobs, timeout: [None] if jobs[0][0] == europe_pmc else [[]]
                        if jobs[0][0] in (openalex, crossref, plos) else pytest.fail('Wrong providers'))
    assert research.augment('tricep pushdowns vs overhead extension hypertrophy')['providers_available'] == 3
    assert abstract_text({'world': [1], 'hello': [0, 2]}) == 'hello world hello'
    passage = {'domain': 'research', 'source': 'arxiv', 'title': 'Abstract', 'url': 'https://arxiv.org'}
    assert 'Methodology & Sample Context' in messages('What do studies show?', [passage])[0]['content']


def test_refresh_status_reports_searchable_counts(monkeypatch):
    monkeypatch.setattr(corpus, 'health', lambda: {'last_refreshed_at': '2026-12-16T12:00:00Z'})
    def query(sql, args=()):
        if args:
            assert args[-1] == ['research']
            return [{'pending': 1, 'failed': 1}]
        return [{'domain': 'news', 'total': 80, 'searchable': 79},
                {'domain': 'research', 'total': 12, 'searchable': 10}]
    monkeypatch.setattr(corpus, 'query', query)
    class Redis:
        def hgetall(self, name):
            return {'domain': 'research', 'state': 'ingested', 'started_at': '2026-12-16T11:00:00Z',
                    'last_id': '92'}
    monkeypatch.setattr(corpus, 'redis_client', Redis)
    response = TestClient(app).get('/api/telemetry', params={'job_id': '1' * 32}).json()
    assert response['news_count'] == 80
    assert response['research_searchable'] == 10
    assert response['refresh']['state'] == 'completed'
    assert response['refresh']['embedding_failed'] == 1


@pytest.mark.parametrize('question', ['triceps grow when?', 'how do triceps grow'])
def test_casual_research_queries_link_the_relevant_study(monkeypatch, question):
    article = {'id': 8, 'domain': 'research', 'source': 'pubmed', 'publication_year': 2023,
               'journal': 'Training Journal', 'title': 'Triceps brachii hypertrophy after elbow extension',
               'url': 'https://doi.org/10.1000/sample', 'body': 'Overhead elbow extension increased triceps muscle growth.',
               'entities': [], 'sentiment_label': 'neutral', 'similarity': .75, 'rrf_score': .03}
    distractor = {**article, 'id': 9, 'title': 'Triceps surae hypertrophy after calf raises',
                  'body': 'This compares with triceps brachii muscle growth.', 'rrf_score': .02}

    def candidates(query, topic, embedding, **kwargs):
        assert kwargs['domain'] == 'research'
        return [article.copy(), distractor.copy()]

    monkeypatch.setattr(retrieval, 'candidates', candidates)
    monkeypatch.setattr(retrieval, 'scores', lambda query, pairs: ([4, -9], False))
    monkeypatch.setattr(search, 'encode_query', lambda query: [0] * 768)
    monkeypatch.setattr(search, 'augment', lambda query: {'added': 0, 'providers_available': 2})
    monkeypatch.setattr(search_cache, 'get', lambda *args: None)
    monkeypatch.setattr(search_cache, 'put', lambda *args: None)
    monkeypatch.setattr(search, 'admission', lambda query, rows: ('/summary?ticket=sample', None))
    response = TestClient(app).get('/api/search', params={'q': question, 'domain': 'research', 'mode': 'summary'}).json()
    assert [row['id'] for row in response['articles']] == [8]
    assert response['mode_used'] == 'summary'
    assert response['briefing']['overview'][0]['citations'][0]['url'] == article['url']


def test_creatine_question_returns_grounded_studies_and_summary(monkeypatch):
    article = {'id': 22, 'domain': 'research', 'source': 'pubmed', 'publication_year': 2024,
               'journal': 'Sports Nutrition Review', 'title': 'Creatine supplementation and strength gains',
               'url': 'https://doi.org/10.1000/creatine', 'body': 'Creatine supplementation improved strength and muscle growth in a training study.',
               'entities': [], 'sentiment_label': 'neutral', 'similarity': .8, 'rrf_score': .03,
               'summary': 'Creatine improved strength and muscle growth during resistance training.'}
    def candidates(query, topic, embedding, **kwargs):
        assert kwargs['domain'] == 'research'
        return [article.copy()]
    monkeypatch.setattr(retrieval, 'candidates', candidates)
    monkeypatch.setattr(retrieval, 'scores', lambda query, pairs: ([4], False))
    monkeypatch.setattr(search, 'encode_query', lambda query: [0] * 768)
    monkeypatch.setattr(search, 'augment', lambda query: {'added': 0, 'providers_available': 2})
    monkeypatch.setattr(search_cache, 'get', lambda *args: None)
    monkeypatch.setattr(search_cache, 'put', lambda *args: None)
    monkeypatch.setattr(search, 'admission', lambda query, rows: ('/summary?ticket=creatine', None))
    result = TestClient(app).get('/api/search', params={
        'q': 'How much daily creatine supports strength and muscle growth?',
        'domain': 'research', 'mode': 'summary',
    }).json()
    assert result['articles'][0]['title'] == article['title']
    assert result['mode_used'] == 'summary'
    assert 'No matching studies found yet.' not in str(result)


def test_research_instant_brief_uses_study_headings_and_deduplicates_journal_tail():
    from services.api.services.briefing import editorial_sections
    row = {'id': 4, 'domain': 'research', 'source': 'openalex', 'journal': 'Stirling Online Research Repository',
           'publication_year': 2020, 'title': 'Creatine and strength training outcomes',
           'summary': 'Participants gained strength during training. Stirling Online Research Repository (University of Stirling) (2020).',
           'url': 'https://example.com/study', 'sentiment_label': 'neutral', 'entities': []}
    result = editorial_sections([row])
    assert result['in_depth'][0]['title'] == 'Key Findings'
    claim = result['in_depth'][0]['paragraphs'][0]['claim']
    assert claim.count('Stirling Online Research Repository') == 1
    assert 'What Happened' not in str(result)


def test_research_summary_context_caps_studies_and_abstract_size(monkeypatch):
    from services.api.services import synthesis
    class Response:
        def raise_for_status(self): return self
        def json(self): return {'loaded': True, 'busy': False, 'batch_ready': True}
    class Client:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, *args, **kwargs): return Response()
    monkeypatch.setattr(synthesis, 'prioritize', lambda: None)
    monkeypatch.setattr(synthesis.httpx, 'Client', Client)
    monkeypatch.setattr(synthesis, 'TICKETS', {})
    rows = [{'id': index, 'domain': 'research', 'title': f'Study {index}', 'summary': 'Abstract ' * 1200,
             'excerpt': 'Abstract ' * 2000, 'url': f'https://example.com/{index}', 'sentiment_label': 'neutral',
             'source': 'openalex', 'entities': [], 'journal': 'Stirling Online Research Repository',
             'publication_year': 2020} for index in range(1, 7)]
    stream, note = synthesis.admission('creatine strength muscle growth', rows)
    assert note is None
    ticket = stream.split('ticket=')[1]
    context = synthesis.consume(ticket)
    assert len(context['articles']) == 5
    assert all(len(row['excerpt']) <= 1200 for row in context['articles'])
    assert context['articles'][0]['source_name'] == 'Stirling Online Research Repository (2020)'


@pytest.fixture(autouse=True)
def offline_planner(monkeypatch):
    from services.shared.planning import Plan
    monkeypatch.setattr(retrieval, 'review', lambda text, rows: rows)
    def stub(q):
        return Plan(intent='search', preferred_domain=q.active_domain, entities=[],
                    semantic_query=q.query), 'test', 0
    monkeypatch.setattr(search, 'plan', stub)


def test_live_providers_use_identical_semantic_query(monkeypatch):
    import threading
    barrier = threading.Barrier(2)
    seen = []

    def harvest(jobs, timeout):
        seen.append((*jobs[0], timeout))
        barrier.wait(timeout=2)
        return [[]]

    monkeypatch.setattr(research, 'harvest', harvest)
    topic = 'triceps brachii resistance training'
    research.augment(topic)
    assert set(seen) == {(provider, topic, 4) for provider in (europe_pmc, openalex, crossref, plos)}


def test_research_candidates_below_extra_similarity_floor_get_reviewed(monkeypatch):
    study = dict(id=1, source='europe_pmc', title='Effects of creatine supplementation',
                 body='The trial compared three doses.', similarity=0.46, entities=[])
    monkeypatch.setattr(retrieval, 'candidates', lambda *args, **kwargs: [study])
    monkeypatch.setattr(retrieval, 'scores', lambda *args: ((-1.0,), False))

    def review(topic, papers):
        assert topic == 'creatine dosage'
        assert papers == [study]
        return papers

    monkeypatch.setattr(retrieval, 'review', review)
    articles, stats = retrieval.retrieve(None, lambda _: [], 'creatine dosage', domain='research')
    assert [article['id'] for article in articles] == [1]
    assert stats['eligible_count'] == 1
