from services.shared.article_text import clean_body
import hashlib
import calendar
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit
import feedparser
from bs4 import BeautifulSoup

def clean_html(value):
    soup = BeautifulSoup(value or '', 'html.parser')
    for el in soup(['script','style','nav','footer']): el.decompose()
    return ' '.join(soup.get_text(' ',strip=True).split())

def normalize_url(url):
    p=urlsplit(url)
    if p.scheme not in ('http','https') or not p.netloc: raise ValueError('Invalid article URL')
    if p.hostname in ('arxiv.org', 'www.arxiv.org', 'export.arxiv.org') and p.path.startswith('/abs/'):
        return urlunsplit(('https', 'arxiv.org', re.sub(r'v[0-9]+$', '', p.path), '', ''))
    return urlunsplit((p.scheme,p.netloc.lower(),p.path,p.query,''))

def parse(source, content):
    entries = feedparser.parse(content).entries
    result=[]
    for e in entries:
        try:
            url=normalize_url(e.get('link',''))
            stamp=e.get('published_parsed') or e.get('updated_parsed')
            date=datetime.fromtimestamp(calendar.timegm(stamp),timezone.utc) if stamp else None
            result.append(dict(source=source,external_id=hashlib.sha256(url.encode()).hexdigest(),url=url,title=clean_html(e.get('title','')),body=(clean_body(clean_html(e.get('summary'))) or clean_body(clean_html(next((item.get('value','') for item in e.get('content',[])), ''))))[:30000],author=(e.get('author') or '')[:128],published_at=date))
        except (ValueError,KeyError,TypeError,OverflowError): continue
    return result
