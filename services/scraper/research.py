import hashlib
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from xml.etree import ElementTree

import httpx

log = logging.getLogger(__name__)
PMC = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'
OPENALEX = 'https://api.openalex.org/works'
PUBMED = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
CROSSREF = 'https://api.crossref.org/works'
PLOS = 'https://api.plos.org/search'
_NCBI_LOCK = threading.Lock()
_NCBI_NEXT = 0.0
LIFE_SCIENCES = ('exercise physiology', 'resistance training', 'biomechanics', 'muscle hypertrophy',
                 'sports nutrition', 'supplementation', 'sleep', 'metabolic health')
TECH = ('computer science', 'machine learning', 'engineering')


def document(source, identifier, title, body, authors='', year=None, journal=None, study_type=None, doi=None, url=None):
    doi = (doi or '').removeprefix('https://doi.org/').strip().lower()
    if not re.fullmatch(r'10\.\d{4,9}/\S+', doi):
        doi = None
    body = ' '.join(unescape(re.sub(r'<[^>]+>', ' ', body or '')).split())
    if not body or not title or not (doi or url):
        return None
    return dict(source=source, external_id='research:' + hashlib.sha256(
        (doi or str(identifier)).encode()).hexdigest(), title=title, body=body[:30000],
        url='https://doi.org/' + doi if doi else url, authors=authors, publication_year=int(year) if str(year).isdigit() else None,
        journal=journal, study_type=study_type, doi=doi)


def europe_pmc(client, topic):
    data = client.get(PMC, params={'query': topic + ' AND HAS_ABSTRACT:Y', 'format': 'json',
                                  'resultType': 'core', 'pageSize': 8}).raise_for_status().json()
    return [document('europe_pmc', row['source'] + ':' + row['id'], row.get('title'), row.get('abstractText'),
                     row.get('authorString'), row.get('pubYear'), row.get('journalTitle') or
                     ((row.get('journalInfo') or {}).get('journal') or {}).get('title'),
                     ', '.join((row.get('pubTypeList') or {}).get('pubType', [])), row.get('doi'),
                     f"https://europepmc.org/article/{row['source']}/{row['id']}")
            for row in data['resultList']['result']]


def abstract_text(index):
    return ' '.join(word for _, word in sorted((position, word) for word, positions in (index or {}).items()
                                               for position in positions))


def openalex(client, topic):
    data = client.get(OPENALEX, params={'search': topic, 'filter': 'is_oa:true,has_abstract:true',
                                      'per_page': 8}).raise_for_status().json()
    return [document('openalex', row['id'], row.get('display_name'), abstract_text(row.get('abstract_inverted_index')),
                     ', '.join(a['author'].get('display_name') or '' for a in row.get('authorships', [])),
                     row.get('publication_year'),
                     (((row.get('primary_location') or {}).get('source')) or {}).get('display_name'),
                     row.get('type'), row.get('doi'), row['id']) for row in data['results']]


def crossref(client, topic):
    response = client.get(CROSSREF, params={'query.bibliographic': topic,
                          'filter': 'has-abstract:true,type:journal-article', 'rows': 4})
    rows = response.raise_for_status().json()['message']['items']
    return [document('crossref', row['DOI'], next(iter(row.get('title', [])), None), row.get('abstract'),
                     ', '.join(' '.join(filter(None, (author.get('given'), author.get('family'))))
                               for author in row.get('author', [])),
                     row.get('issued', {}).get('date-parts', [[None]])[0][0],
                     next(iter(row.get('container-title', [])), None), row.get('type'), row['DOI'])
            for row in rows if row.get('DOI')]


def plos(client, topic):
    response = client.get(PLOS, params={'q': topic, 'fq': 'article_type:"Research Article"',
                          'fl': 'id,title,abstract,author,publication_date,journal', 'rows': 4})
    rows = response.raise_for_status().json()['response']['docs']
    return [document('plos', row['id'], row.get('title'), ' '.join(row.get('abstract') or []),
                     ', '.join(row.get('author') or []), (row.get('publication_date') or '')[:4],
                     row.get('journal'), 'Research Article', row['id']) for row in rows if row.get('id')]


ACADEMIC_PROVIDERS = {'europe_pmc': 'Europe PMC', 'pubmed': 'PubMed', 'openalex': 'OpenAlex',
                      'crossref': 'Crossref', 'plos': 'PLOS'}


def ncbi_get(client, endpoint, params):
    global _NCBI_NEXT
    with _NCBI_LOCK:
        time.sleep(max(0, _NCBI_NEXT - time.monotonic()))
        _NCBI_NEXT = time.monotonic() + 0.4
    return client.get(PUBMED + endpoint, params=params).raise_for_status()


def pubmed(client, topic):
    ids = ncbi_get(client, 'esearch.fcgi', {'db': 'pubmed', 'term': topic + ' AND hasabstract',
                     'retmode': 'json', 'retmax': 6}).json()['esearchresult']['idlist']
    if not ids:
        return []
    response = ncbi_get(client, 'efetch.fcgi', {'db': 'pubmed', 'id': ','.join(ids),
                          'retmode': 'xml'})
    rows = []
    for record in ElementTree.fromstring(response.content).findall('PubmedArticle'):
        citation = record.find('MedlineCitation')
        article = citation.find('Article')
        pmid = citation.findtext('PMID')
        rows.append(document('pubmed', 'MED:' + pmid,
                             ''.join(article.find('ArticleTitle').itertext()),
                             ' '.join(''.join(node.itertext()) for node in article.findall('Abstract/AbstractText')),
                             ', '.join(a.findtext('CollectiveName') or ' '.join(filter(None, (
                                 a.findtext('ForeName'), a.findtext('LastName')))) for a in article.findall('AuthorList/Author')),
                             article.findtext('Journal/JournalIssue/PubDate/Year'),
                             article.findtext('Journal/Title'),
                             ', '.join(node.text or '' for node in article.findall('PublicationTypeList/PublicationType')),
                             record.findtext("PubmedData/ArticleIdList/ArticleId[@IdType='doi']"),
                             'https://pubmed.ncbi.nlm.nih.gov/' + pmid + '/'))
    return rows


def harvest(jobs, timeout=8):
    def fetch(job):
        provider, topic = job
        try:
            with httpx.Client(timeout=httpx.Timeout(timeout, connect=3), follow_redirects=True,
                              headers={'User-Agent': 'Vantage/1.0 (+https://github.com/muneeb-anjum0/vantage)'}) as client:
                return [row for row in provider(client, topic) if row]
        except (httpx.HTTPError, ValueError, TypeError, KeyError, ElementTree.ParseError):
            log.warning('Research provider failed: %s', provider.__name__, exc_info=True)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(fetch, jobs))


def unique_studies(batches):
    identifiers = set()
    titles = set()
    for batch in batches:
        for row in batch or []:
            title = ' '.join(re.findall(r'\w+', row['title'].casefold()))
            if row['external_id'] in identifiers or title in titles:
                continue
            identifiers.add(row['external_id'])
            titles.add(title)
            yield row


INSERT_STUDY = """
    INSERT INTO raw_articles(domain,source,external_id,url,title,body,authors,publication_year,journal,study_type,doi)
    VALUES ('research',%(source)s,%(external_id)s,%(url)s,%(title)s,%(body)s,%(authors)s,
            %(publication_year)s,%(journal)s,%(study_type)s,%(doi)s)
    ON CONFLICT(external_id) DO NOTHING RETURNING id
"""
