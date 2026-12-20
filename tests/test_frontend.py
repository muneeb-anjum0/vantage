from pathlib import Path

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from services.api.main import DIST, app

ROOT = Path(__file__).resolve().parents[1]


def test_production_bundle_and_spa_routes():
    assert (DIST / 'index.html').is_file(), 'Build the frontend first with npm ci and npm run build'
    client = TestClient(app)
    page = client.get('/')
    assert page.status_code == 200
    html = BeautifulSoup(page.text, 'html.parser')
    assert html.title.text.startswith('Vantage')
    assert html.select_one('#root')
    script = html.select_one('script[type=module]')['src']
    css = html.select_one('link[rel=stylesheet]')['href']
    bundle = client.get(script)
    assert bundle.status_code == 200
    assert 'vantage_domain' in bundle.text
    assert 'Peer-reviewed sports science' in bundle.text
    assert 'Real-time regional & tech news intelligence' in bundle.text
    stylesheet = client.get(css).text.lower()
    for token in ('#f4f1ea', '#fbf9f5', '#d9480f', '#fff1e6', '#eef1f4', '#f8fafc', '#0f766e', '#e6f7f5'):
        assert token in stylesheet
    assert client.get('/conversation/example', headers={'Accept': 'text/html'}).text == page.text
    assert client.get('/api/missing', headers={'Accept': 'text/html'}).status_code == 404
    assert client.get('/assets/missing.js').status_code == 404


def test_no_standalone_html_templates():
    for directory in (ROOT / 'frontend', ROOT / 'services', ROOT / 'docs'):
        templates = [path for path in directory.rglob('*.html')
                     if not {'node_modules', 'dist'}.intersection(path.parts)]
        assert not templates


def test_research_sources_are_scoped(monkeypatch):
    from services.api.routes import analytics
    def query(sql, args):
        assert 'WHERE a.domain=%s' in sql
        assert args == ('research',)
        return [{'source': 'pubmed', 'articles': 8, 'enriched': 7}]
    monkeypatch.setattr(analytics, 'query', query)
    response = TestClient(app).get('/sources?domain=research').json()
    assert all(feed['domain'] == 'research' for feed in response['sources'])
    assert next(feed for feed in response['sources'] if feed['id'] == 'pubmed')['articles'] == 8


def test_built_border_uses_svg_dashes_without_canvas():
    client = TestClient(app)
    html = BeautifulSoup(client.get('/').text, 'html.parser')
    bundle = client.get(html.select_one('script[type=module]')['src']).text
    assert 'webgl2' not in bundle and 'electric-border__canvas' not in bundle
    css = client.get(html.select_one('link[rel=stylesheet]')['href']).text
    assert 'PixelCommandBorder' not in bundle and 'ResizeObserver' not in bundle
    assert 'command-orbit-loop' in css and 'stroke-dashoffset' in css
    assert 'command-orbit-svg' in bundle
    assert 'pixel-command-border' not in css


def test_domain_scoped_history():
    app = (ROOT / 'frontend/src/App.jsx').read_text()
    history = (ROOT / 'frontend/src/components/HistoryDropdown.jsx').read_text()
    migration = (ROOT / 'infra/sql/migrations/005_chat_thread_domains.sql').read_text()
    routes = (ROOT / 'services/api/routes/threads.py').read_text()
    assert 'vantage_active_thread_' in app
    assert 'payload: result, domain' in app
    assert 'domain={domain}' in app
    assert "'/api/threads?domain=' + domain" in history
    assert "ADD COLUMN IF NOT EXISTS domain TEXT NOT NULL DEFAULT 'news'" in migration
    assert "t.domain=%s" in routes
    assert "Thread belongs to another domain" in routes


def test_history_dropdown_is_anchored_and_opaque_and_suggestions_have_a_carousel():
    css = (ROOT / 'frontend/src/theme.css').read_text()
    hero = (ROOT / 'frontend/src/components/HeroEmptyState.jsx').read_text()
    history = (ROOT / 'frontend/src/components/HistoryDropdown.jsx').read_text()
    styles = (ROOT / 'frontend/src/history.css').read_text()
    assert 'aria-expanded={open}' in history and 'role="region"' in history
    assert '<dialog' not in history and 'backdrop' not in styles
    assert 'position: absolute' in styles and 'position: fixed' in styles
    assert 'background: var(--surface)' in styles
    assert '.suggestion-track' in css and 'requestAnimationFrame(tick)' in hero
    assert 'speed += (target() - speed)' in hero


def test_command_bar_is_mounted_in_masthead_for_dossiers():
    css = (ROOT / 'frontend/src/broadsheet.css').read_text()
    app = (ROOT / 'frontend/src/App.jsx').read_text()
    assert '.masthead { position: sticky' in css
    assert 'scroll-margin-top: calc(var(--masthead-height' in css
    assert '!landing && <div className="command-row">{command}' in app
    assert 'className="dock"' not in app
