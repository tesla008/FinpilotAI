"""Server-side finance news via Marketaux (https://www.marketaux.com/), free
tier: 100 requests/day. Routed through our own backend and cached hard —
one shared 30-minute cache serves every user, so real traffic never comes
close to the daily cap regardless of how many people open the page.

Without a MARKETAUX_API_KEY (or when Marketaux fails) the feed comes from
the public RSS feeds of a few Indian business publications instead, so the
News page works with no configuration at all.
"""
import hashlib
import html
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

from app.core.config import get_settings
from app.news.schema import NewsArticle

logger = logging.getLogger("finpilot.news")

CACHE_TTL_SECONDS = 1800
_NEWS_URL = "https://api.marketaux.com/v1/news/all"
_TIMEOUT = 8.0

# (publication name, markets RSS feed). All public, no key required.
RSS_FEEDS = [
    ("The Economic Times", "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("Mint", "https://www.livemint.com/rss/markets"),
    ("BusinessLine", "https://www.thehindubusinessline.com/markets/feeder/default.rss"),
]
_RSS_LIMIT = 20
_MEDIA_NS = "{http://search.yahoo.com/mrss/}"

_cache: tuple[list[NewsArticle], float, str] | None = None


class NewsUnavailableError(Exception):
    """Raised when the provider fails AND there's no cached value to fall
    back to."""


def _clean_text(raw: str | None, limit: int = 280) -> str:
    """RSS descriptions often carry HTML; keep plain text only."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _iso_date(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return parsedate_to_datetime(raw.strip()).isoformat()
    except (TypeError, ValueError):
        return None


def parse_rss(xml_text: str, source: str) -> list[NewsArticle]:
    """Parse one RSS 2.0 feed into articles. Items without a title, link or
    readable date are skipped rather than shown half-empty."""
    root = ET.fromstring(xml_text)
    articles = []
    for item in root.iter("item"):
        title = _clean_text(item.findtext("title"), 200)
        link = (item.findtext("link") or "").strip()
        published = _iso_date(item.findtext("pubDate"))
        if not title or not link.startswith("http") or not published:
            continue
        image = None
        for tag in (f"{_MEDIA_NS}content", f"{_MEDIA_NS}thumbnail", "enclosure"):
            el = item.find(tag)
            if el is not None and (el.get("url") or "").startswith("http"):
                if tag != "enclosure" or (el.get("type") or "image").startswith("image"):
                    image = el.get("url")
                    break
        articles.append(
            NewsArticle(
                uuid=hashlib.sha1(link.encode()).hexdigest(),
                title=title,
                description=_clean_text(item.findtext("description")),
                url=link,
                image_url=image,
                source=source,
                published_at=published,
            )
        )
    return articles


def _fetch_from_rss() -> list[NewsArticle]:
    collected: dict[str, NewsArticle] = {}
    headers = {"User-Agent": "FinPilot news reader"}
    with httpx.Client(timeout=_TIMEOUT, headers=headers, follow_redirects=True) as client:
        for source, url in RSS_FEEDS:
            try:
                response = client.get(url)
                response.raise_for_status()
                for article in parse_rss(response.text, source):
                    collected.setdefault(article.url, article)
            except Exception as exc:  # noqa: BLE001 — one bad feed mustn't sink the others
                logger.warning("RSS feed %s failed: %s", source, exc)
    if not collected:
        raise NewsUnavailableError("No RSS feed could be read.")
    # Feeds use different time zones, so compare real instants, not strings.
    return sorted(collected.values(), key=lambda a: datetime.fromisoformat(a.published_at), reverse=True)[:_RSS_LIMIT]


def _fetch_from_provider(api_key: str) -> list[NewsArticle]:
    params = {
        "api_token": api_key,
        "countries": "in",
        "language": "en",
        "limit": 20,
        "filter_entities": "true",
    }
    with httpx.Client(timeout=_TIMEOUT) as client:
        response = client.get(_NEWS_URL, params=params)
        response.raise_for_status()
        payload = response.json()

    if "error" in payload:
        raise NewsUnavailableError(payload["error"].get("message", "Marketaux returned an error."))

    articles = []
    for item in payload.get("data", []):
        articles.append(
            NewsArticle(
                uuid=item["uuid"],
                title=item["title"],
                description=item.get("description") or item.get("snippet") or "",
                url=item["url"],
                image_url=item.get("image_url"),
                source=item.get("source", "Unknown"),
                published_at=item["published_at"],
            )
        )
    return articles


def get_news() -> tuple[list[NewsArticle], bool, str]:
    """Returns (articles, is_stale, source label). Raises NewsUnavailableError
    only if there's truly nothing — no fresh fetch from any source and no
    cache — to show."""
    global _cache

    if _cache and (time.monotonic() - _cache[1]) < CACHE_TTL_SECONDS:
        return _cache[0], False, _cache[2]

    settings = get_settings()
    attempts: list[tuple[str, object]] = []
    if settings.marketaux_api_key:
        attempts.append(("Marketaux", lambda: _fetch_from_provider(settings.marketaux_api_key)))
    attempts.append(("Public RSS feeds", _fetch_from_rss))

    for label, fetch in attempts:
        try:
            fresh = fetch()
            if fresh:
                _cache = (fresh, time.monotonic(), label)
                return fresh, False, label
        except Exception as exc:  # noqa: BLE001
            logger.warning("News fetch from %s failed: %s", label, exc)

    if _cache:
        return _cache[0], True, _cache[2]
    raise NewsUnavailableError("Could not fetch news and no cached value is available.")
