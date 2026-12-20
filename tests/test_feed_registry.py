from services.shared.feeds import get_feeds


def test_feed_registry_hot_reloads_yaml(tmp_path, monkeypatch):
    path = tmp_path / 'feeds.yaml'
    path.write_text('feeds:\n  - id: first\n    name: First\n    urls: [https://example.com/rss]\n    enabled: true\n    category: Tech\n    rate_limit_seconds: 1.5\n')
    monkeypatch.setenv('FEEDS_FILE', str(path))
    assert [feed['id'] for feed in get_feeds()] == ['first']
    path.write_text('feeds:\n  - id: second\n    name: Second\n    urls: [https://example.org/rss]\n    enabled: true\n    category: World\n    rate_limit_seconds: 2\n')
    assert [feed['id'] for feed in get_feeds()] == ['second']


def test_disabled_feed_is_not_active():
    feeds = get_feeds()
    assert sum(feed['domain'] == 'news' for feed in feeds) >= 45
    assert sum(feed['domain'] == 'research' for feed in feeds) == 8
    assert all(feed['enabled'] for feed in feeds)
    assert all('rate_limit_seconds' in feed and 'category' in feed for feed in feeds)


def test_active_rss_urls_are_unique_and_replaced_feeds_are_absent():
    from urllib.parse import urlsplit
    urls = [url for feed in get_feeds() for url in feed['urls']]
    assert len(urls) == len(set(urls))
    assert all(urlsplit(url).scheme == 'https' and urlsplit(url).hostname for url in urls)
    assert not {'https://www.aljazeera.com/xml/rss/all.xml', 'https://rss.dw.com/rdf/rss-en-all',
                'https://www.cbc.ca/webfeed/rss/rss-world'}.intersection(urls)
