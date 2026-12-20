import json

import httpx
import pytest
from fastapi.testclient import TestClient

from services.api.main import app
from services.api.routes import search
from services.api.services import inference
from services.api.services.thread_display import clean_saved_message
from services.shared.planning import Plan
from services.worker.pipeline.answer import format_fact_dossier, format_with_repair
from services.worker.pipeline.prompting import fact_schema, messages

HEADLINE = 'What led to this development: "Houthis claim strikes on Saudi power stations, urge port evacuations - Al Jazeera"?'
ROW = dict(id=1, title='Council flood inquiry', source='dawn', source_name='Dawn',
           summary='The council opened an inquiry after heavy rain.', url='https://example.org/inquiry',
           sentiment_label='neutral', domain='news', entities=[])


def draft(lead='The council opened an inquiry.', heading='Agencies and Roles'):
    return dict(lead=lead + ' [S1]', sections=[dict(heading=heading, citations=['S1'], bullets=[
        'The river authority filed its report on Tuesday.',
        'The city closed three schools after flooding.',
        'The council opened an inquiry.',
    ])])


@pytest.mark.parametrize(('question', 'heading'), [
    ('Who was involved?', 'Agencies and Roles'), ('What caused the inquiry?', 'Trigger and Response'),
])
def test_adaptive_dossier_cleans_and_deduplicates_facts(question, heading):
    obj = draft('Source S1 reports that the council opened an inquiry.', heading)
    result = format_fact_dossier(json.dumps(obj), [ROW], support=lambda sentence, _: sentence)
    assert question in messages(question, [ROW])[1]['content']
    assert len(result['lead']['prose'].split()) <= 28
    assert result['sections'][0]['heading'] == heading
    assert len(result['sections'][0]['bullets']) == 2
    assert all(citations[0]['url'] == ROW['url'] for citations in result['sections'][0]['bullet_citations'])
    assert 'Source S1' not in result['lead']['prose']
    assert '[S1]' not in result['lead']['prose']

def test_lead_budget_counts_prose_and_preserves_terminal_punctuation():
    lead = 'The council opened a public inquiry into flooding after the river authority received reports that water had entered several homes and businesses across the city on Tuesday morning.'
    assert len(lead.split()) == 28
    result = format_fact_dossier(json.dumps(draft(lead)), [ROW], support=lambda passage, _: passage)
    assert result['lead']['prose'] == lead
    assert result['lead']['citations'][0]['source'] == 'Dawn'

def test_missing_inline_source_uses_section_evidence_for_validation():
    obj = draft(lead='The council opened an inquiry')
    obj['lead'] = 'The council opened an inquiry'
    checked = []
    def ground(passage, rows):
        checked.append(passage)
        return passage
    result = format_fact_dossier(json.dumps(obj), [ROW], support=ground)
    assert checked[0] == 'The council opened an inquiry. [S1]'
    assert result['lead']['prose'] == 'The council opened an inquiry.'


def test_lead_keeps_one_sentence_without_splitting_initials():
    obj = draft('The U.S. council opened an inquiry. The mayor commented later.')
    result = format_fact_dossier(json.dumps(obj), [ROW], support=lambda passage, _: passage)
    assert result['lead']['prose'] == 'The U.S. council opened an inquiry.'


def test_no_matches_have_an_explicit_mode(monkeypatch):
    monkeypatch.setattr(search, 'plan', lambda question: (
        Plan(intent='search', preferred_domain='news', entities=[], semantic_query='Local flood inquiry'), 'qwen', 1))
    monkeypatch.setattr(search, 'retrieve', lambda *args: ([], {'eligible_count': 0}))
    monkeypatch.setattr(search.search_cache, 'get', lambda *args: None)
    result = TestClient(app).get('/api/search', params={'q': 'Local flood inquiry', 'mode': 'summary'}).json()
    assert result['abstained'] and result['mode_used'] == 'no_evidence'
    assert not result['stream_url'] and not result['articles']


def test_slop_or_truncated_json_receives_one_bounded_repair():
    calls = []
    def repair():
        calls.append(True)
        return json.dumps(draft())

    first = json.dumps(draft('Overall, the council appears beneficial.'))
    for invalid in (first, '{"lead":'):
        assert format_with_repair(invalid, [ROW], repair, support=lambda sentence, _: sentence,
                                  formatter=format_fact_dossier)['sections']
    assert calls == [True, True]
    assert 'language' in messages('Who was involved?', [ROW])[0]['content']
    assert fact_schema(1)['$defs']['FactSection']['properties']['citations']['items']['enum'] == ['S1']


def test_saved_thread_sanitization_leaves_original_record_intact():
    original = dict(id='turn', role='assistant', content='Source S1 reports that school closed [S2].',
                    payload=dict(lead=dict(prose='Quoted text. Comments URL: https://news.example/comment Points: 3'),
                                 sources=[dict(title='Headline', source='Headline', url='https://publisher.example/story')],
                                 sections=[dict(bullets=['The school closed [S3]. # Comments: 3'])]))
    clean = clean_saved_message(original)
    assert clean['id'] == original['id']
    assert clean['content'] == 'school closed.'
    assert clean['payload']['lead']['prose'] == 'Quoted text.'
    assert clean['payload']['sections'][0]['bullets'] == ['The school closed.']
    assert clean['payload']['sources'][0]['source'] == 'publisher.example'
    assert 'Source S1' in original['content']


def test_transient_worker_busy_retries_quoted_plan(monkeypatch):
    calls = []
    def post(url, *, headers, json):
        calls.append(json['query'])
        return httpx.Response(503 if len(calls) == 1 else 200)
    monkeypatch.setattr(inference.time, 'sleep', lambda _: None)
    result = inference.post_worker(post, '/plan', payload={'query': HEADLINE})
    assert result.status_code == 200
    assert calls == [HEADLINE, HEADLINE]


def test_quoted_headline_can_admit_summary(monkeypatch):
    def plan(question):
        assert question.query == HEADLINE
        return Plan(intent='search', preferred_domain='news', entities=['Houthis'],
                    semantic_query='Houthis strikes on Saudi power stations'), 'qwen', 20
    monkeypatch.setattr(search, 'plan', plan)
    monkeypatch.setattr(search.search_cache, 'get', lambda *args: None)
    monkeypatch.setattr(search.search_cache, 'put', lambda *args: None)
    monkeypatch.setattr(search, 'retrieve', lambda *args: ([ROW], {'eligible_count': 1}))
    def admit(prompt, articles):
        assert HEADLINE in prompt and articles == [ROW]
        return '/summary?ticket=example', None
    monkeypatch.setattr(search, 'admission', admit)
    response = TestClient(app).get('/api/search', params={'q': HEADLINE, 'mode': 'summary'})
    assert response.status_code == 200 and response.json()['mode_used'] == 'summary'


def test_dosage_followup_keeps_subject_and_augments_sparse_results(monkeypatch):
    first = 'Does creatine help with strength?'
    topic = 'creatine daily dosage'
    calls = []
    monkeypatch.setattr(search.db, 'query', lambda *args: [
        dict(role='assistant', content='Creatine was tested for strength.'),
        dict(role='user', content=first),
    ])
    def plan(question):
        assert question.query == 'What about daily dosage?'
        assert question.history[0].prompt == first
        return Plan(intent='search', preferred_domain='research', entities=['creatine'],
                    semantic_query=topic), 'qwen', 20
    def retrieve(db_query, encode, query, sentiment, limit, domain):
        assert query == topic and domain == 'research'
        calls.append('rerank')
        return ([dict(ROW, domain='research')] if len(calls) > 1 else [], {'eligible_count': int(len(calls) > 1)})
    def augment(query):
        assert query == topic
        calls.append('augment concurrent providers')
        return dict(added=1, providers_available=2)
    monkeypatch.setattr(search, 'plan', plan)
    monkeypatch.setattr(search, 'retrieve', retrieve)
    monkeypatch.setattr(search, 'augment', augment)
    monkeypatch.setattr(search.search_cache, 'get', lambda *args: None)
    response = TestClient(app).get('/api/search', params={
        'q': 'What about daily dosage?', 'domain': 'research',
        'thread_id': '00000000-0000-0000-0000-000000000001',
    })
    assert response.json()['research_augmentation']['providers_available'] == 2
    assert calls == ['rerank', 'augment concurrent providers', 'rerank']


def test_headline_restatement_is_not_a_causal_answer():
    raw = json.dumps(draft())
    with pytest.raises(ValueError, match='does not answer the question'):
        format_fact_dossier(raw, [ROW], support=lambda sentence, _: sentence, answers=lambda _: False)
    repaired = json.dumps({'lead': 'The retrieved evidence does not answer this question.', 'sections': []})
    answer = format_fact_dossier(repaired, [ROW], allow_gap=True)
    assert answer['abstained'] and not answer['sections']


def test_repair_can_promote_grounded_answer_without_echo():
    raw = json.dumps(draft())
    result = format_fact_dossier(raw, [ROW], support=lambda passage, _: passage,
                                 answers=lambda prose: 'three schools' in prose, allow_gap=True)
    assert result['lead']['prose'] == 'The city closed three schools after flooding.'
    assert 'The city closed three schools after flooding.' not in result['sections'][0]['bullets']


def test_legacy_schema_and_truncated_json_are_rejected():
    for raw in ('{"lead":{"body":"A lead","citations":["S1"]},"sections":[]}', json.dumps(draft())[:-2]):
        with pytest.raises(ValueError):
            format_fact_dossier(raw, [ROW])


def test_incomplete_bullets_cannot_reach_the_response():
    obj = draft()
    obj['sections'][0]['bullets'][2] = "The agency investigated the children's'."
    output = format_fact_dossier(json.dumps(obj), [ROW], support=lambda line, _: line)
    assert len(output['sections'][0]['bullets']) == 2


@pytest.mark.parametrize(('question', 'decision', 'intent', 'domain'), [
    ('tricps', 'current', 'search', 'news'),
    ('study', 'abstain', 'out_of_scope', 'news'),
    ('news', 'abstain', 'out_of_scope', 'news'),
    ('Write a Python helper.', 'abstain', 'out_of_scope', 'news'),
    ('Any peer-reviewed studies on creatine?', 'research', 'search', 'research'),
    ('What about the daily dose?', 'current', 'search', 'news'),
])
def test_corpus_check_preserves_topic_or_changes_intent(monkeypatch, question, decision, intent, domain):
    from services.shared.planning import Question
    from services.worker.pipeline import synthesis

    def complete(instructions, body, *, schema):
        assert schema is synthesis.RequestedCorpus
        assert json.loads(body)['query'] == question
        return json.dumps(dict(decision=decision))

    monkeypatch.setattr(synthesis, 'complete', complete)
    original = Plan(entities=['creatine'], semantic_query='creatine dosage', intent='search', preferred_domain='news')
    result = synthesis.preferred_corpus(Question(query=question, active_domain='news'), original)
    assert result.intent == intent and result.preferred_domain == domain
    assert result.semantic_query == ('out_of_scope' if intent == 'out_of_scope' else original.semantic_query)


def test_news_language_filter_runs_before_neural_review(monkeypatch):
    from services.api.services import retrieval

    rows = [dict(ROW, id=1, title='Google lança Gemini', similarity=.6),
            dict(ROW, id=2, title='Google launches Gemini', similarity=.6)]
    monkeypatch.setattr(retrieval, 'candidates', lambda *args, **kwargs: rows)
    monkeypatch.setattr(retrieval, 'language', lambda document: 'pt' if 'lança' in document else 'en')
    monkeypatch.setattr(retrieval, 'scores', lambda *args: ((-3,), False))
    def review(topic, shortlist):
        assert topic == 'Google news'
        assert [row['id'] for row in shortlist] == [2]
        return shortlist
    monkeypatch.setattr(retrieval, 'review', review)
    found, _ = retrieval.retrieve(None, lambda _: [], 'Google news')
    assert [article['id'] for article in found] == [2]


def test_hashtag_headings_and_tags_are_cleaned_without_losing_grounded_facts():
    obj = draft(heading='#Integration')
    obj['sections'][0]['bullets'][0] += ' #Agent'
    result = format_fact_dossier(json.dumps(obj), [ROW], support=lambda sentence, _: sentence)
    assert result['sections'][0]['heading'] == 'Integration Details'
    assert '#Agent' not in result['sections'][0]['bullets'][0]


def test_thin_sections_keep_two_distinct_supported_facts():
    obj = draft(heading='Study Population')
    obj['sections'] = [
        dict(heading='Study Population', bullets=['A trial included 24 adults.', 'Unsupported claim one.'], citations=['S1']),
        dict(heading='Training Outcome', bullets=['Strength increased after six weeks.', 'Unsupported claim two.'], citations=['S1']),
    ]
    result = format_fact_dossier(json.dumps(obj), [ROW],
                                support=lambda line, _: '' if 'Unsupported' in line else line)
    assert result['sections'][0]['heading'] == 'Study Population / Training Outcome'
    assert result['sections'][0]['bullets'] == ['A trial included 24 adults.', 'Strength increased after six weeks.']
