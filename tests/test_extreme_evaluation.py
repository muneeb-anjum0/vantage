import pytest
from scripts.eval_extreme_queries import validate, NEWS, RESEARCH, FOLLOWUPS


def test_matrix_contains_vague_and_contextual_questions():
    assert len(NEWS) == 16 and len(RESEARCH) == 11
    assert sum(len(turns) for _, turns in FOLLOWUPS) == 10


def test_incomplete_summary_fails_evaluation():
    with pytest.raises(AssertionError):
        validate(dict(articles=[{}],mode_used='summary'), [{'event':'fallback'}])


def test_abstention_cannot_contain_articles():
    with pytest.raises(AssertionError):
        validate(dict(out_of_scope=True,articles=[{}],stream_url=None), [], guard=True)


def test_internal_source_labels_are_resolved():
    from services.worker.pipeline.answer import format_summary
    row = dict(id=1,source='Dawn',sentiment_label='neutral',source_name='Dawn',title='Flooding closed schools.',
               summary='Flooding closed schools.',url='https://example.org/news')
    answer = format_summary('Overview\nFlooding closed schools, according to Source S1.', [row])
    assert 'Source S1' not in str(answer)
    assert answer['overview'][0]['citations'][0]['url'] == row['url']


def test_supported_paraphrase_uses_evidence_verifier():
    from services.worker.pipeline.answer import format_summary
    row = dict(id=1, source='Dawn', sentiment_label='neutral', source_name='Dawn',
               title='Cyber-attacks are increasing.', summary='Cyber-attacks are increasing.',
               url='https://example.org/tech')
    seen = []
    def verify(text, rows):
        seen.append((text, rows))
        return text
    answer = format_summary('Overview\nTechnology firms face growing digital threats [S1].',
                            [row], support=verify)
    assert seen[0][1] == [row]
    assert answer['overview'][0]['prose'] == 'Technology firms face growing digital threats.'


def test_evidence_rejection_cannot_pass_as_summary():
    from services.worker.pipeline.answer import format_summary
    row = dict(id=1, source='Dawn', sentiment_label='neutral', title='Cyber-attacks',
               url='https://example.org/tech')
    with pytest.raises(ValueError, match='grounded overview'):
        format_summary('Overview\nAn invented event [S1].', [row], support=lambda text, rows: '')


def test_retry_report_preserves_repeated_queries_in_separate_contexts():
    from scripts.eval_extreme_queries import merge_results
    rows = [dict(domain='news', query='OpenAI', passed=False)] * 2
    updates = [dict(domain='news', query='OpenAI', passed=False),
               dict(domain='news', query='OpenAI', passed=True)]
    assert [row['passed'] for row in merge_results(rows, updates)] == [False, True]


def test_numeric_citations_are_normalized_before_evidence_checks():
    from services.worker.pipeline.answer import format_summary
    row = dict(id=1, source='Dawn', sentiment_label='neutral', title='Schools closed.',
               url='https://example.org/news')
    def verify(text, rows):
        assert '[S1]' in text
        return text
    result = format_summary('Overview\nSchools closed [1].', [row], support=verify)
    assert result['overview'][0]['citations'][0]['article_id'] == 1
    assert '[1]' not in result['overview'][0]['prose']


def test_cited_generated_analysis_can_supply_missing_overview():
    from services.worker.pipeline.answer import format_summary
    row = dict(id=1, source='Dawn', sentiment_label='neutral', title='Schools closed.',
               url='https://example.org/news')
    def verify(text, rows):
        return text if '[S1]' in text else ''
    result = format_summary('Overview\nA vague introduction.\nIn-Depth\n### School closures\n'
                            'Schools closed [S1].', [row], support=verify)
    assert result['overview'][0]['prose'] == 'Schools closed.'
    assert result['overview'][0]['citations'][0]['article_id'] == 1


def test_invalid_later_source_does_not_discard_verified_overview():
    from services.worker.pipeline.answer import format_summary
    row = dict(id=1, source='Dawn', sentiment_label='neutral', title='Schools closed.',
               url='https://example.org/news')
    result = format_summary('Overview\nSchools closed [S1].\nIn-Depth\n### Transport\n'
                            'Invented trains stopped [S99].', [row], support=lambda text, rows: text)
    assert result['overview'][0]['prose'] == 'Schools closed.'
    assert 'Invented trains' not in str(result)


def test_invalid_planner_output_gets_one_ai_retry(monkeypatch):
    from services.worker.pipeline import synthesis
    from services.shared.planning import Question
    attempts = []
    def complete(instructions, text, history=()):
        attempts.append(instructions)
        return '["research","",""]' if len(attempts) == 1 else '["research","protein timing","muscle hypertrophy"]'
    monkeypatch.setattr(synthesis, 'authorize', lambda token: None)
    monkeypatch.setattr(synthesis, 'complete', complete)
    monkeypatch.setattr(synthesis, 'prioritize_interactive', lambda: None)
    result = synthesis.generate_plan(Question(query='protein timing bro', active_domain='research'))
    assert result.semantic_query == 'protein timing muscle hypertrophy'
    assert len(attempts) == 2
    assert 'failed schema' in attempts[1]


def test_named_planner_fields_separate_intent_from_domain():
    import json
    from services.shared.planning import Question, decode_plan
    question = Question(query='OpenAI', active_domain='news')
    result = decode_plan(json.dumps(dict(intent='search', preferred_domain='news',
                                        entities=['OpenAI'], semantic_query='OpenAI')), question)
    assert result.intent == 'search' and result.semantic_query == 'OpenAI'
    rejected = decode_plan(json.dumps(dict(intent='out_of_scope', preferred_domain='news',
                                          entities=[], semantic_query='')), question)
    assert rejected.semantic_query == 'out_of_scope'


def test_planner_grammar_rejects_broken_json_and_invalid_intents():
    import json
    from lmformatenforcer import JsonSchemaParser, CharacterLevelParserConfig
    from services.shared.planning import Plan
    parser = JsonSchemaParser(Plan.model_json_schema(), config=CharacterLevelParserConfig(force_json_field_order=True))
    for character in '{"entities"':
        assert character in parser.get_allowed_characters()
        parser = parser.add_character(character)
    assert '"' not in parser.get_allowed_characters()
    assert ':' in parser.get_allowed_characters()
    parser = JsonSchemaParser(Plan.model_json_schema(), config=CharacterLevelParserConfig(force_json_field_order=True))
    valid = json.dumps(dict(entities=['IBM'],semantic_query='IBM',intent='search',preferred_domain='news'))
    for character in valid:
        assert character in parser.get_allowed_characters()
        parser = parser.add_character(character)
    assert parser.can_end()


def test_detached_citation_lines_bind_to_preceding_generated_paragraph():
    from services.worker.pipeline.answer import format_summary
    rows = [dict(id=i,source=f'Outlet {i}',title='Schools closed after flooding.',
                 sentiment_label='neutral',url=f'https://example.org/{i}') for i in (1,2)]
    def verify(text, sources):
        return text if '[S1]' in text and '[S2]' in text else ''
    result = format_summary('### Overview\nSchools closed after flooding.\n\n[S1]\n[S2]', rows, support=verify)
    assert result['overview'][0]['prose'] == 'Schools closed after flooding.'
    assert {citation['article_id'] for citation in result['overview'][0]['citations']} == {1,2}


def test_planner_forwards_raw_message_and_recent_context(monkeypatch):
    import json
    from services.worker.pipeline import synthesis
    from services.shared.planning import Question
    question = Question(query='any controversy?', active_domain='news',
                        history=[dict(prompt='OpenAI', answer='Operator was mentioned.')])
    seen = []
    def complete(instructions, text):
        seen.append(json.loads(text))
        return json.dumps(dict(intent='search', preferred_domain='news',
                               entities=['OpenAI'], semantic_query='OpenAI controversies'))
    monkeypatch.setattr(synthesis, 'authorize', lambda token: None)
    monkeypatch.setattr(synthesis, 'complete', complete)
    monkeypatch.setattr(synthesis, 'preferred_corpus', lambda question, result: result)
    result = synthesis.plan(question, '')
    assert seen == [question.model_dump()]
    assert result.semantic_query == 'OpenAI controversies'


def test_inconsistent_rejection_cannot_hide_a_search_topic():
    import json
    from services.shared.planning import Question, decode_plan
    with pytest.raises(ValueError, match='contains a search topic'):
        decode_plan(json.dumps(dict(entities=['caffeine'], semantic_query='caffeine exercise recovery',
                                   intent='out_of_scope', preferred_domain='research')),
                    Question(query='caffeine recovery',active_domain='research'))


def test_summary_repair_is_generated_once_and_still_requires_evidence():
    from services.worker.pipeline.answer import format_with_repair
    row = dict(id=1, source='Dawn', sentiment_label='neutral', title='Schools closed.',
               url='https://example.org/news')
    attempts = []
    def repair():
        attempts.append(True)
        return 'Overview\nSchools closed [S1].'
    result = format_with_repair('Overview\nUnsupported introduction.', [row], repair,
                               support=lambda text, rows: text if '[S1]' in text else '')
    assert result['overview'][0]['prose'] == 'Schools closed.'
    assert len(attempts) == 1
    with pytest.raises(ValueError):
        format_with_repair('Overview\nUnsupported.', [row], lambda: 'Overview\nStill unsupported.',
                           support=lambda text, rows: '')


def test_search_plan_cannot_use_abstention_as_its_topic():
    from services.shared.planning import Plan
    with pytest.raises(ValueError, match='needs a semantic topic'):
        Plan(intent='search',preferred_domain='news',entities=[],semantic_query='out_of_scope')
    with pytest.raises(AssertionError, match='Inconsistent search plan'):
        validate(dict(out_of_scope=False,semantic_query='out_of_scope',articles=[{}],mode_used='summary'), [])


@pytest.mark.parametrize(('query', 'topic', 'intent'), [
    ('stuff happening with ai today', 'recent artificial intelligence developments', 'search'),
    ('study', None, 'out_of_scope'),
    ('2 + 2', None, 'out_of_scope'),
])
def test_reconsider_rejection_with_original_topic(monkeypatch, query, topic, intent):
    import json
    from services.shared.planning import Plan, Question
    from services.worker.pipeline import synthesis

    def complete(instructions, text, *, schema=Plan):
        assert json.loads(text)['query'] == query
        if schema is synthesis.SearchTopic:
            return json.dumps(dict(semantic_query=topic, preferred_domain='news'))
        return json.dumps(dict(entities=[], semantic_query='out_of_scope',
                               intent='out_of_scope', preferred_domain='news'))

    monkeypatch.setattr(synthesis, 'authorize', lambda token: None)
    monkeypatch.setattr(synthesis, 'complete', complete)
    monkeypatch.setattr(synthesis, 'preferred_corpus', lambda question, result: result)
    plan = synthesis.plan(Question(query=query, active_domain='news'), '')
    assert plan.intent == intent
    assert plan.semantic_query == (topic or 'out_of_scope')


@pytest.mark.parametrize(('title', 'collision'), [
    ('TRICEPS traffic control system', True),
    ('INFLUENCE OF TRICEPS OVERHEAD EXTENSION EXERCISE', False),
])
def test_acronym_check_distinguishes_uppercase_study_titles(title, collision):
    article = dict(title=title, summary='', url='https://example.org/study')
    payload = dict(articles=[article], mode_used='summary', semantic_query='triceps brachii training')
    events = [dict(prose='Trial findings.', citations=[dict(source='Journal')]),
              dict(event='done', sources=[dict(article, source='Journal')])]
    if collision:
        with pytest.raises(AssertionError, match='Acronym collision'):
            validate(payload, events)
    else:
        validate(payload, events)


def test_dossier_headings_follow_question_and_keep_verified_citations():
    from services.worker.pipeline.answer import format_dossier
    from services.worker.pipeline.prompting import messages

    facts = 'River Authority opened an inquiry. The mayor ordered the inquiry after flooding closed schools.'
    row = dict(id=1, source='Dawn', title='School closures and inquiry', summary=facts,
               sentiment_label='neutral', url='https://example.org/flooding')
    roles = 'Lead\nRiver Authority opened an inquiry [S1].\n### Mayor And Authority\nThe mayor ordered the inquiry after flooding closed schools, according to Source S1.'
    timeline = 'Lead\nFlooding closed schools [S1].\n### Trigger For Inquiry\nRiver Authority opened an inquiry [S1].'
    raw = [
        ('Who is involved?', roles, 'Mayor And Authority'),
        ('What triggered it?', timeline, 'Trigger For Inquiry'),
    ]
    for question, draft, heading in raw:
        assert question in messages(question, [row])[1]['content']
        answer = format_dossier(draft, [row], support=lambda passage, _: passage)
        assert answer['sections'][0]['heading'] == heading
        assert answer['lead']['citations'][0]['url'] == row['url']
        assert answer['sections'][0]['citations'][0]['url'] == row['url']
        assert '[S1]' not in answer['lead']['prose']
        assert 'Source S1' not in answer['sections'][0]['body']


def test_structured_dossier_has_only_retrieved_citation_ids():
    import json
    from services.worker.pipeline.answer import format_dossier
    from services.worker.pipeline.prompting import dossier_schema

    rows = [dict(id=1, source='Dawn', title='Council inquiry', sentiment_label='neutral',
                 url='https://example.org/study')]
    output = dict(lead=dict(body='The council opened an inquiry.', citations=['S1']), sections=[
        dict(heading='Agency In Charge', body='The transport agency led the inquiry.', citations=['S1']),
        dict(heading='Next Public Hearing', body='The council scheduled a hearing for Friday.', citations=['S1']),
    ])
    result = format_dossier(json.dumps(output), rows, support=lambda passage, _: passage)
    assert [section['heading'] for section in result['sections']] == ['Agency In Charge', 'Next Public Hearing']
    assert all(section['citations'][0]['url'] == rows[0]['url'] for section in result['sections'])
    properties = dossier_schema(1)['$defs']['DossierSection']['properties']
    assert properties['citations']['items']['enum'] == ['S1']
    assert properties['body']['maxLength'] == 250
