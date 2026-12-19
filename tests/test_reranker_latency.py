"""Opt-in benchmark against the actual warm service, never mocked model speed."""
import os
import statistics
import httpx
import pytest


@pytest.mark.skipif(os.getenv('RUN_LIVE_RERANK_BENCHMARK')!='1',reason='Requires running GPU services')
def test_uncached_gpu_reranking_latency():
    base=os.getenv('LIVE_API_URL','http://127.0.0.1:8000')
    measurements=[];fallbacks=[]
    with httpx.Client(timeout=30) as client:
        # A random timestamp changes the intent of a question and can trigger abstention.
        topics = (
            'Pakistan diplomacy', 'Gaza ceasefire negotiations', 'AI infrastructure investment',
            'International cricket', 'NVIDIA GPU inference', 'World oil prices', 'Open source models',
            'Federal Reserve interest rates', 'Microsoft cloud revenue', 'Apple iPhone launch',
            'United Nations peacekeepers', 'Google antitrust lawsuit', 'Tesla car sales',
            'European Union regulation', 'US presidential election', 'Bank of Japan inflation',
            'South Asian monsoon flooding', 'SpaceX rocket launch', 'Samsung chip manufacturing',
            'Pakistan stock exchange',
        )
        for topic in topics:
            response = client.get(base+'/search', params={'q': topic})
            response.raise_for_status()
            result = response.json()
            timing = result['timings']
            if result['out_of_scope'] or result.get('suggested_domain') or timing.get('rerank_cached'):
                continue
            assert timing['rerank_cached'] is False
            assert timing['candidate_count']==30
            if timing['rerank_backend']!='gpu':
                fallbacks.append(timing);continue
            measurements.append(timing['rerank_ms'])
            if len(measurements)==7:break
    assert len(measurements)==7,{'gpu':measurements,'fallbacks':fallbacks}
    print('Actual uncached reranking milliseconds:',measurements)
    assert statistics.median(measurements)<150,measurements
