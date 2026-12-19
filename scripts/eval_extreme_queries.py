"""Evaluate real model responses. Run with Python in the API container."""
import argparse
import json
import re
import urllib.parse
import urllib.request

NEWS = ["stuff happening with ai today","that big lawsuit thing","anything bad in tech","whats up with economy","any prob with artifical inteligence lawsut?","microsft","open ai safety","gogle","nvdia","OpenAI","Apple","Pakistan","Bitcoin","security","hey bro tell me what is going on with interest rates right now","so like is there any update on space x or something"]
RESEARCH = ["why am i not growing muscle","best way to get bigger arms","sleep and gains","tired after gym","creatin dose","tricps","bench prs chest grwth","protein timing bro","triceps","chest","memory"]
GUARDS = ["2 + 2","what is 15% of 240","write a python function to reverse a string","tell me a joke","who won the 1998 world cup"]
NOISE = ["???","...","the","issue","news","study"]
FOLLOWUPS = [
 ("news", ["What happened with the four-state AI lawsuit?","who is involved?","why are they suing?"]),
 ("news", ["OpenAI","any controversy?"]),
 ("research", ["Does creatine help with strength?","how much per day?","is it safe long term?"]),
 ("research", ["Do overhead extensions grow triceps more than pushdowns?","how many sets did they do?"]),
]
LEAK = re.compile(r"\bSource\s+S\d+\b|\[S\d+\]|Article URL:|Comments URL:|Points:|# Comments:|\b1 (?:studies|articles)\b", re.I)


def validate(data, events, guard=False, bridge=None):
    if guard:
        assert data['out_of_scope'] and not data['articles'] and not data['stream_url'], 'Failed abstention'
        return
    assert not data.get('out_of_scope') and data.get('semantic_query') != 'out_of_scope', 'Inconsistent search plan'
    if bridge:
        assert data.get('suggested_domain') == bridge and data.get('suggested_count', 0) > 0, 'Missing domain hint'
        return
    assert data['articles'], 'No relevant documents'
    assert data['mode_used'] == 'summary' and events and events[-1]['event'] == 'done', 'Summary did not complete'
    assert any(event.get('prose') and event.get('citations') for event in events), 'Missing cited prose'
    retrieved_urls = {row['url'] for row in data['articles']}
    assert all(source['url'] in retrieved_urls for source in events[-1]['sources']), 'Unretrieved source'
    for row in data['articles']:
        assert not LEAK.search(row.get('summary', '') + ' ' + row.get('excerpt', '')), 'Unclean article text'
    for event in events:
        for key in ('prose','claim'):
            assert not LEAK.search(event.get(key, '')), 'Narrative leaked internal labels or boilerplate'
        for citation in event.get('citations', []):
            name = re.escape(citation['source'])
            assert not re.search(name + r'[\s,.]+' + name, event.get('prose',''), re.I), 'Duplicate attribution'
    for source in events[-1]['sources']:
        assert source['source'] != source['title'], 'Headline used as publisher'
    assert not any(re.search(r'\bTRICEPS\b', article['title']) and
                   re.search(r'\b(?:traffic|intersection|vehicle routing)\b',
                             article['title'] + ' ' + article.get('summary', ''), re.I)
                   for article in data['articles']), 'Acronym collision'


def merge_results(previous, updates):
    from collections import defaultdict, deque
    pending = defaultdict(deque)
    for row in updates:
        pending[(row['domain'], row['query'])].append(row)
    return [pending[(row['domain'], row['query'])].popleft()
            if pending[(row['domain'], row['query'])] else row for row in previous]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default='http://192.168.100.10:8000')
    parser.add_argument('--output', default='/tmp/vantage-extreme.json')
    parser.add_argument('--retry-from', help='Recheck failures and affected conversations from a previous report')
    parser.add_argument('--include', action='append', default=[], help='Also repeat a previously passing question')
    args = parser.parse_args()
    previous = json.load(open(args.retry_from)) if args.retry_from else []
    for row in previous:
        if row.get('semantic_query') == 'out_of_scope' and row['query'] not in GUARDS + NOISE and row['passed']:
            row.update(passed=False, error='Inconsistent search plan')
    selected = {(row['domain'], row['query']) for row in previous if not row['passed']}
    selected.update((row['domain'], row['query']) for row in previous if row['query'] in args.include)
    for domain, questions in FOLLOWUPS:
        if any((domain, question) in selected for question in questions):
            selected.update((domain, question) for question in questions)
    results = []
    def call(path, body=None):
        request = urllib.request.Request(args.base+path, data=json.dumps(body).encode() if body else None,
                                         headers={'Content-Type':'application/json'})
        return urllib.request.urlopen(request, timeout=180)
    active_threads = set()
    def run(domain, question, guard=False, bridge=None, thread=None):
        if args.retry_from and (domain, question) not in selected:
            return
        data = {}
        try:
            if thread and question != next(qs[0] for _, qs in FOLLOWUPS if question in qs) and thread not in active_threads:
                raise AssertionError('Previous conversation turn did not save')
            params = dict(q=question,domain=domain,mode='summary')
            if thread and thread in active_threads:
                params['thread_id'] = thread
            data = json.load(call('/api/search?'+urllib.parse.urlencode(params)))
            events = []
            if data.get('stream_url'):
                events = [json.loads(line[5:]) for line in call(data['stream_url']) if line.startswith(b'data:')]
            try:
                validate(data, events, guard, bridge)
            except AssertionError as exc:
                detail = events[-1] if events else {'message': data.get('message'), 'mode': data.get('mode_used')}
                raise AssertionError(f'{exc}: {detail}') from exc
            if thread:
                call('/api/threads', dict(thread_id=thread,domain=domain,prompt=question,
                     content=' '.join(e.get('prose','') for e in events),payload=dict(mode='summary'))).close()
                active_threads.add(thread)
            results.append(dict(domain=domain, query=question, passed=True,
                                semantic_query=data.get('semantic_query'),
                                articles=[{key: row.get(key) for key in ('id','title','source','summary')}
                                          for row in data.get('articles',[])]))
        except Exception as exc:
            results.append(dict(domain=domain,query=question,passed=False,error=str(exc),semantic_query=data.get('semantic_query')))
        print(json.dumps({key:value for key,value in results[-1].items() if key != 'articles'}), flush=True)
        with open(args.output,'w') as output:
            report = merge_results(previous, results) if previous else results
            json.dump(report, output, indent=2)
    for domain, questions in [('news',NEWS),('research',RESEARCH)]:
        for question in questions:
            run(domain, question)
    for domain, questions in FOLLOWUPS:
        if args.retry_from and not any((domain, question) in selected for question in questions):
            continue
        thread = json.load(call('/api/threads',dict(domain=domain,title='Live evaluation conversation')))['id']
        try:
            for question in questions:
                run(domain, question, thread=thread)
        finally:
            request = urllib.request.Request(args.base+'/api/threads/'+thread,method='DELETE')
            urllib.request.urlopen(request).close()
    run('news','any peer-reviewed studies on creatine?',bridge='research')
    run('research','latest news about Elon Musk',bridge='news')
    for question in GUARDS+NOISE:
        run('news',question,guard=True)
    if previous:
        results = json.load(open(args.output))
    failures = sum(not r['passed'] for r in results)
    print(f'{len(results)-failures} passed, {failures} failed', flush=True)
    raise SystemExit(bool(failures))


if __name__ == '__main__':
    main()
