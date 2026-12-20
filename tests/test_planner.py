import pytest
from fastapi.testclient import TestClient
from services.api.main import app
from services.api.routes import search
from services.api.services import planner, retrieval
from services.shared.planning import Plan, Question, decode_plan
from services.worker.pipeline.grounding import match_reference


@pytest.mark.parametrize('query,name', [('OpenAI','OpenAI'), ('any news on Open AI?', 'OpenAI'),
                                        ('triceps grow when?', 'triceps brachii'), ('creatine','creatine')])
def test_planner_contract(query, name, monkeypatch):
    question = Question(query=query, active_domain='research')
    import json
    result = decode_plan(json.dumps(['research',[name],name]), question)
    assert name in result.entities
    cache = {}
    monkeypatch.setattr(planner.search_cache, 'read', cache.get)
    def write(key, value, ttl):
        assert ttl == 3600
        cache[key] = value
    monkeypatch.setattr(planner.search_cache, 'write', write)
    class Response:
        status_code = 200
        def raise_for_status(self): return self
        def json(self): return result.model_dump()
    monkeypatch.setattr(planner.httpx, 'post', lambda *a, **kw: Response())
    assert planner.plan(question)[0] == result
    assert planner.plan(question)[1:] == ('cache', 0)


def test_bridge(monkeypatch):
    monkeypatch.setattr(search, 'plan', lambda q: (Plan(intent='search', preferred_domain='news', entities=['OpenAI'], semantic_query='OpenAI'), 'qwen', 50))
    monkeypatch.setattr(search.search_cache, 'get', lambda *a: None)
    monkeypatch.setattr(search.search_cache, 'put', lambda *a: None)
    monkeypatch.setattr(search, 'augment', lambda *a: {'added':0, 'providers_available':0})
    monkeypatch.setattr(search, 'retrieve', lambda *a: ([{}], {'eligible_count':7}) if a[-1]=='news' else ([], {}))
    result = TestClient(app).get('/search',params=dict(q='any news on Open AI?',domain='research')).json()
    assert result['suggested_domain']=='news' and result['suggested_count']==7 and not result['articles']


def test_acronym(monkeypatch):
    monkeypatch.setattr(retrieval,'candidates',lambda *a,**kw:[dict(title='TRICEPS traffic control',id=1,similarity=.55)])
    monkeypatch.setattr(retrieval,'scores',lambda *a: ([-10],False))
    assert not retrieval.retrieve(None,lambda _:[],'triceps brachii',domain='research')[0]
    for label,source in [('CNBC','CNBC Tech & Markets'),('Dawn News','Dawn')]:
        assert match_reference(label,[dict(source_name=source,title='Report')]) == [0]


def test_decode_followup_and_abstain():
    from services.shared.planning import decode_plan
    question = Question(query='what happened next?', active_domain='news',
                        history=[dict(prompt='Open AI', answer='A hearing was scheduled.')])
    result = decode_plan('["news",["OpenAI"],"OpenAI hearing decision"]', question)
    assert result.entities == ['OpenAI']
    assert 'hearing' in result.semantic_query
    assert decode_plan('["out_of_scope",[],""]', Question(query='2 + 2', active_domain='news')).intent == 'out_of_scope'


def test_document_counts_and_pixel_border():
    from pathlib import Path
    src = Path('frontend/src')
    labels = (src / 'api.js').read_text()
    for pair in ("'study' : 'studies'", "'article' : 'articles'"):
        assert 'count === 1 ? ' + pair in labels
    assert 'pixel-command-border' in (src / 'broadsheet.css').read_text()
    assert 'position: sticky' in (src / 'broadsheet.css').read_text()


def test_rsa_query_uses_the_plan_for_both_models(monkeypatch):
    question = Question(query='There was an issue on RSA encrpytion.', active_domain='news')
    plan = decode_plan('["news",["RSA"],"RSA encryption"]', question)
    seen = []
    def rank(topic, pairs):
        seen.append(topic)
        return ([4, -10], False)
    rows = [dict(id=i, title=t, similarity=.67, entities=[]) for i,t in enumerate(
            ['RSA encryption security', 'Introducing Issues'])]
    monkeypatch.setattr(retrieval, 'scores', rank)
    monkeypatch.setattr(retrieval, 'review', lambda topic, rows: rows)
    monkeypatch.setattr(retrieval, 'candidates', lambda *a, **kw: rows)
    result,_ = retrieval.retrieve(None, seen.append, plan.semantic_query)
    assert seen == ['RSA encryption'] * 2
    assert [row['id'] for row in result] == [0]


def test_publisher_footnotes_cannot_bind_other_articles():
    from services.api.services.briefing import editorial_sections
    rows = [dict(id=i, source='dawn', title=f'Report {i} [0]', summary=f'Update {i} [S99]',
                 url=f'https://example.org/{i}') for i in (1, 2)]
    result = editorial_sections(rows)
    assert [c['article_id'] for c in result['overview'][0]['citations']] == [1, 2]


def test_summary_failure_records_reason(caplog):
    from services.worker.pipeline.synthesis import event
    import json
    event('fallback', {'reason': 'citation_mismatch', 'note': 'Unknown citation'})
    assert json.loads(caplog.records[-1].message)['reason'] == 'citation_mismatch'


def test_truncated_depth_keeps_only_complete_overview():
    from services.worker.pipeline.schema import normalize_output
    result = normalize_output('{"overview":"The trial ended [S1].","in_depth":[{"heading":"Trial')
    assert result == {'overview': 'The trial ended [S1].', 'in_depth': []}


def test_domain_hint_survives_missing_alternate_documents(monkeypatch):
    monkeypatch.setattr(search, 'plan', lambda q: (
        Plan(intent='search', preferred_domain='news', entities=['Elon Musk'],
             semantic_query='Elon Musk recent news'), 'qwen', 50))
    monkeypatch.setattr(search.search_cache, 'get', lambda *a: None)

    def retrieve(*args):
        assert args[-1] == 'news'
        return [], {'eligible_count': 0}

    monkeypatch.setattr(search, 'retrieve', retrieve)
    result = TestClient(app).get('/search', params={
        'q': 'latest news about Elon Musk', 'domain': 'research',
    }).json()
    assert result['suggested_domain'] == 'news'
    assert result['suggested_count'] == 0
    assert result['articles'] == []


def test_empty_active_corpus_can_suggest_other_domain(monkeypatch):
    monkeypatch.setattr(search, 'plan', lambda q: (
        Plan(intent='search', preferred_domain='news', entities=[],
             semantic_query='exercise recovery'), 'qwen', 50))
    monkeypatch.setattr(search.search_cache, 'get', lambda *a: None)
    monkeypatch.setattr(search.search_cache, 'put', lambda *a: None)
    monkeypatch.setattr(search, 'retrieve', lambda *a: (
        ([{}], {'eligible_count': 1}) if a[-1] == 'research' else ([], {'eligible_count': 0})))
    result = TestClient(app).get('/search', params={'q': 'exercise recovery'}).json()
    assert result['suggested_domain'] == 'research'
    assert result['suggested_count'] == 1
    assert result['articles'] == []
