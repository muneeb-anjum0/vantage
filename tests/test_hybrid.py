import pytest
from services.api.services.retrieval import retrieve
from services.api.services import retrieval
from services.api.services.briefing import frame_contrast
from services.api.services.storylines import cluster
from services.worker.pipeline.grounding import validate_line


def test_reranker_reorders_dense_candidates(monkeypatch):
    rows=[{'id':i,'title':str(i),'body':'Source report','entities':[],'similarity':.8,'rrf_score':1/(61+i)} for i in range(3)]
    monkeypatch.setattr(retrieval,'candidates',lambda *args, **kwargs:rows)
    class Scores:
        def __call__(self,*args):return ((1,5,2),False)
        def cache_info(self):return type('Cache',(),{'hits':0})()
    monkeypatch.setattr(retrieval,'scores',Scores())
    result,timing=retrieve(None,lambda text:[0.0]*768,'query',limit=2)
    assert [row['id'] for row in result]==[1,2]
    assert timing['candidate_count']==3


def test_contrast_requires_cross_source_divergence():
    rows=[{'id':1,'source':'dawn','sentiment_label':'negative'}, {'id':2,'source':'npr_world','sentiment_label':'neutral'}]
    assert frame_contrast(rows)['title']=='Media Framing Contrast'
    rows[1]['source']='dawn'
    assert frame_contrast(rows) is None


def test_citation_resolution_accepts_paraphrase_and_outlet_names():
    rows=[{'id':5,'source_name':'BBC World','aliases':['BBC'],'title':'Company opens 3 research centers','summary':'New research facilities.','url':'https://example.com/story'}]
    for text in ('New research facilities [S1]', 'BBC World describes a research expansion.', 'Research facilities (BBC World)', 'Research expands [Company opens research centers]'):
        result=validate_line(text,rows)
        assert result['citations'][0]['article_id']==5
        assert '[BBC World](https://example.com/story)' in result['markdown']
    assert validate_line('Facilities [S99]',rows) is None
    assert validate_line('Facilities [S0]',rows) is None


def test_generated_urls_are_replaced_with_verified_database_urls():
    rows=[{'id':1,'source_name':'Dawn','title':'News','url':'https://dawn.com/real'}]
    result=validate_line('[Dawn](https://invented.example/story) reports developments.',rows)
    assert 'invented.example' not in result['markdown']
    assert result['citations'][0]['url']=='https://dawn.com/real'


def test_framing_ring_exact_proportions_and_outlet_counts():
    rows=[{'id':i,'source':source,'sentiment_label':label} for i,(source,label) in enumerate([
        ('dawn','negative'),('dawn','negative'),('npr_world','neutral'),('bbc_world','positive')])]
    result=frame_contrast(rows)
    assert [r['count'] for r in result['ring']]==[1,1,2]
    assert sum(r['percentage'] for r in result['ring'])==100
    assert result['dominant_percent']==50
    assert result['total']==4
    assert next(o for o in result['outlets'] if o['source']=='dawn')['counts']['negative']==2


def test_prompt_includes_top_five_passages_for_an_adaptive_dossier():
    from services.worker.pipeline.prompting import messages
    rows=[{'id':i,'source_name':f'Outlet {i}','source':f'outlet_{i}','title':f'Story {i}','url':f'https://example.com/{i}','summary':'Evidence','region':'Pakistan','sentiment_label':'neutral'} for i in range(10)]
    prompt=messages('Compare reporting',rows)
    assert 'one short factual sentence per body' in prompt[0]['content']
    assert 'question-specific section headings' in prompt[0]['content']
    assert 'OPTIONAL AGREEMENT HINTS' in prompt[1]['content']
    assert '[S5] Source: Outlet 4' in prompt[1]['content']
    assert all(row['url'] in prompt[1]['content'] for row in rows[:5])
    assert '[S6]' not in prompt[1]['content']


def test_neural_pair_cache_reports_real_hits(monkeypatch):
    class BusyClient:
        def post(self,*args,**kwargs):
            class Response:
                def raise_for_status(self): return self
                def json(self): return {'scores': [1.25], 'backend': 'cpu', 'inference_ms': 2.0}
            return Response()
    monkeypatch.setattr(retrieval,'worker_client',lambda:BusyClient())
    from collections import OrderedDict
    monkeypatch.setattr(retrieval,'SCORE_CACHE',OrderedDict())
    pairs=((1,'Source text'),)
    assert retrieval.scores('query',pairs)==((1.25,),False)
    assert retrieval.scores('query',pairs)==((1.25,),True)
    assert retrieval.SCORING_CONTEXT.backend == 'cache'

def test_story_radar_suppresses_duplicate_headline_prompts():
    from datetime import datetime,timezone
    now=datetime.now(timezone.utc)
    def edge(a,b):
        return {'id':a,'title':'Same developing story','source':'dawn','event_at':now,'sentiment_label':'neutral',
                'peer_id':b,'peer_title':'Same developing story','peer_source':'npr_world','peer_event_at':now,'peer_sentiment_label':'neutral','similarity':.9}
    result=cluster([edge(1,2),edge(3,4)])
    assert len(result)==1


def test_gpu_scores_are_used_and_pair_cache_avoids_duplicate_requests(monkeypatch):
    from collections import OrderedDict
    monkeypatch.setattr(retrieval,'SCORE_CACHE',OrderedDict())
    class Response:
        def raise_for_status(self):return self
        def json(self):return {'scores':[2.5],'inference_ms':37.0}
    class Client:
        calls=0
        def post(self,*args,**kwargs):
            self.calls+=1
            return Response()
    client=Client()
    monkeypatch.setattr(retrieval,'worker_client',lambda:client)
    pairs=((33,'Evidence'),)
    assert retrieval.scores('Uncached query',pairs)==((2.5,),False)
    assert retrieval.scores('Uncached query',pairs)==((2.5,),True)
    assert client.calls==1


def test_retrieval_reports_uncached_scoring_time(monkeypatch):
    monkeypatch.setattr(retrieval, "review", lambda text, rows: rows)
    rows=[{'id':1,'title':'Report','body':'Evidence','entities':[],'rrf_score':.01,'similarity':.8}]
    monkeypatch.setattr(retrieval,'candidates',lambda *args, **kwargs:rows)
    monkeypatch.setattr(retrieval,'scores',lambda *args:((1.0,),False))
    ticks=iter([10.0,10.025,10.145,10.145])
    monkeypatch.setattr(retrieval.time,'perf_counter',lambda:next(ticks))
    result,timing=retrieve(None,lambda _:[], 'query')
    assert timing['rerank_ms']==120.0
    assert timing['total_ms']==145.0
    assert timing['rerank_cached'] is False


def test_relevance_is_shared_before_perspective_and_limit(monkeypatch):
    monkeypatch.setenv('SEARCH_MIN_RERANK_SCORE','0.0')
    monkeypatch.setenv('SEARCH_MIN_SIMILARITY','0.35')
    rows=[{'id':i,'title':f'Report {i}','body':'In-memory test evidence','entities':[],
           'rrf_score':.01,'similarity':similarity,'sentiment_label':sentiment}
          for i,(sentiment,similarity) in enumerate([
              ('neutral',.8),('negative',.85),('negative',.82),('positive',.9),('positive',.2),
              *[('negative',.7)]*7],1)]
    values=(4,3,2,-1,5,*[-5]*7)
    calls=[]
    def candidates(query,text,vector,**kwargs):
        calls.append((text,vector));return [dict(row) for row in rows]
    monkeypatch.setattr(retrieval,'candidates',candidates)
    monkeypatch.setattr(retrieval,'scores',lambda *args:(values,False))
    def results(sentiment=None,limit=10):return retrieve(None,lambda _:[], 'topic',sentiment,limit)
    all_rows,timing=results()
    assert [r['id'] for r in all_rows]==[1,2,3]
    assert [r['id'] for r in results('negative')[0]]==[2,3]
    assert results('positive')[0]==[]
    assert [r['id'] for r in results('neutral')[0]]==[1]
    assert [r['id'] for r in results('negative',limit=1)[0]]==[2]
    assert timing['candidate_count']==12 and timing['eligible_count']==3
    assert calls==[('topic',[])]*5


def test_low_similarity_rows_are_removed_before_limit(monkeypatch):
    monkeypatch.setattr(retrieval, "review", lambda text, rows: rows)
    rows=[{'id':i,'title':'Report','body':'Evidence','entities':[],'rrf_score':.01,
           'similarity':.1 if i<11 else .8,'sentiment_label':'negative'} for i in range(1,13)]
    monkeypatch.setattr(retrieval,'candidates',lambda *args, **kwargs:rows)
    monkeypatch.setattr(retrieval,'scores',lambda *args:((9,8,7,6,5,4,3,2,1,.5,.4,.3),False))
    result,_=retrieve(None,lambda _:[], 'topic','negative',limit=1)
    assert [r['id'] for r in result]==[11]


def test_candidate_sql_never_restricts_sentiment():
    calls=[]
    def query(sql,params):
        calls.append((sql,params));return []
    assert retrieval.candidates(query,'topic',[0.0]*768)==[]
    assert len(calls)==1
    sql,params=calls[0]
    assert 'ORDER BY e.embedding <=>' in sql and 'WHERE a.domain=%s' in sql
    assert all(token not in sql.lower() for token in ('ilike','tsquery','search_tsv','sentiment_label=%s'))


@pytest.mark.parametrize('headline', [
    'Google to pay $1 billion, let schools opt out of AI mode in FTC settlement',
    'Anthropic, OpenAI, Meta, SpaceX, Alphabet sued by four states over safety concerns',
])
def test_suggested_questions_preserve_the_indexed_headline(headline):
    from services.api.services.storylines import story_question
    for anchor in range(3):
        question = story_question(headline, anchor)
        assert headline in question
