"""News without a Marketaux key: the public RSS fallback."""
import pytest

from app.news import service

FEED = """<?xml version="1.0"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
  <item>
    <title>Sensex &amp; Nifty close higher</title>
    <link>https://example.com/a</link>
    <description>&lt;p&gt;Markets &lt;b&gt;rallied&lt;/b&gt; today.&lt;/p&gt;</description>
    <pubDate>Mon, 30 Nov 2026 10:00:00 +0530</pubDate>
    <media:content url="https://example.com/a.jpg" />
  </item>
  <item>
    <title>Earlier story</title>
    <link>https://example.com/b</link>
    <pubDate>Mon, 30 Nov 2026 04:00:00 +0000</pubDate>
  </item>
  <item><title>No link, skipped</title><pubDate>Mon, 30 Nov 2026 04:00:00 +0000</pubDate></item>
  <item><title>No date, skipped</title><link>https://example.com/c</link></item>
</channel></rss>"""


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    monkeypatch.setattr(service, "_cache", None)
    monkeypatch.setattr(service.get_settings(), "marketaux_api_key", "")


def test_parse_rss_cleans_html_and_skips_incomplete_items():
    articles = service.parse_rss(FEED, "Test Times")
    assert [a.url for a in articles] == ["https://example.com/a", "https://example.com/b"]
    first = articles[0]
    assert first.title == "Sensex & Nifty close higher"
    assert first.description == "Markets rallied today."
    assert first.image_url == "https://example.com/a.jpg"
    assert first.source == "Test Times"


def test_without_a_key_news_comes_from_rss(monkeypatch):
    monkeypatch.setattr(service, "_fetch_from_rss", lambda: service.parse_rss(FEED, "Test Times"))
    articles, is_stale, source = service.get_news()
    assert source == "Public RSS feeds"
    assert not is_stale
    assert len(articles) == 2


def test_rss_results_sort_by_real_time_across_time_zones(monkeypatch):
    class _Resp:
        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            pass

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url):
            return _Resp(FEED)

    monkeypatch.setattr(service.httpx, "Client", _Client)
    monkeypatch.setattr(service, "RSS_FEEDS", [("Test Times", "https://example.com/rss")])
    articles = service._fetch_from_rss()
    # 10:00 IST (04:30 UTC) is later than 04:00 UTC, though "04:00+00:00" sorts higher as text.
    assert [a.url for a in articles] == ["https://example.com/a", "https://example.com/b"]


def test_marketaux_failure_falls_back_to_rss(monkeypatch):
    monkeypatch.setattr(service.get_settings(), "marketaux_api_key", "key")

    def _boom(_key):
        raise RuntimeError("provider down")

    monkeypatch.setattr(service, "_fetch_from_provider", _boom)
    monkeypatch.setattr(service, "_fetch_from_rss", lambda: service.parse_rss(FEED, "Test Times"))
    _, _, source = service.get_news()
    assert source == "Public RSS feeds"


def test_news_endpoint_reports_the_source(auth_client, monkeypatch):
    monkeypatch.setattr(service, "_fetch_from_rss", lambda: service.parse_rss(FEED, "Test Times"))
    body = auth_client.get("/api/news").json()
    assert body["is_available"] is True
    assert body["source"] == "Public RSS feeds"
    assert len(body["articles"]) == 2
