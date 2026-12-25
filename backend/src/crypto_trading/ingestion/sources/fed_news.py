"""Thông cáo chính sách tiền tệ + phát biểu của Fed qua RSS chính thức (ING-11).

Nguồn: gold_trading@72b7dd2 ``ingestion/news.py`` + ``docs/thiet-ke/21-khung-tin.md`` (rút gọn: chỉ
RSS 2.0, chỉ Fed); gọi thật lại 2026-12-22. Nội dung tin chỉ là **dữ liệu**: làm sạch thành văn bản
thuần, không bao giờ thực thi hay làm theo.
"""

from __future__ import annotations

import hashlib
import html
import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

from crypto_trading.ingestion.sources.base import Get, SourceInvalid

SITE = "https://www.federalreserve.gov/"
FEEDS = (f"{SITE}feeds/press_monetary.xml", f"{SITE}feeds/speeches_and_testimony.xml")
MAX_ITEMS, MAX_TITLE, MAX_SUMMARY, MAX_URL = 300, 500, 2000, 1000
_HIDDEN = re.compile("[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")

#: Phát biểu, điều trần: không phải thông cáo chính sách.
_TALKS = (f"{SITE}newsevents/speech/", f"{SITE}newsevents/testimony/")


@dataclass(frozen=True)
class NewsItem:
    key: str
    title: str
    summary: str
    url: str | None
    published_at: datetime | None  # ``None`` = nguồn không ghi / ghi sai giờ; không đoán
    category: str | None = None  # chỉ thông báo của Binance có


def is_policy(url: str | None) -> bool:
    """Thông cáo chính sách tiền tệ. Địa chỉ lạ hoặc thiếu → coi là có: chặn thừa còn hơn sót."""
    return url is None or not url.startswith(_TALKS)


def clean(raw: str | None, limit: int) -> str:
    text = html.unescape(re.sub(r"<[^>]{0,2000}>", " ", raw or ""))
    text = re.sub(r"<[^>]{0,2000}>", " ", text)  # thẻ được mã hóa hai lần
    return re.sub(r"\s+", " ", _HIDDEN.sub(" ", text)).strip()[:limit]


def published(raw: str | None, now: datetime) -> datetime | None:
    try:
        t = parsedate_to_datetime((raw or "").strip())
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:  # gồm ``-0000`` = "không rõ múi giờ"
        return None
    t = t.astimezone(UTC)
    return t if t <= now + timedelta(minutes=5) else None


def parse_feed(text: str, now: datetime) -> list[NewsItem]:
    # RSS không cần DTD; chặn để tránh XXE và "billion laughs".
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I):
        raise SourceInvalid("FEED_DTD_FORBIDDEN")
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError):
        raise SourceInvalid("FEED_NOT_XML") from None
    items = root.findall("./channel/item") if root.tag == "rss" else []
    if not items or len(items) > MAX_ITEMS:
        raise SourceInvalid("FEED_BAD_FORMAT")
    out = []
    for x in items:
        link = (x.findtext("link") or "").strip()
        identity = (x.findtext("guid") or "").strip() or link
        title = clean(x.findtext("title"), MAX_TITLE)
        if not identity or not title:
            raise SourceInvalid("FEED_BAD_ITEM")
        out.append(NewsItem(
            hashlib.sha256(identity.encode()).hexdigest()[:40], title,
            clean(x.findtext("description"), MAX_SUMMARY),
            link if link.startswith(SITE) and len(link) <= MAX_URL else None,
            published(x.findtext("pubDate"), now)))
    return out


def collect(get: Get, now: datetime) -> list[NewsItem]:
    """Cả hai feed phải đọc được. Một bài nằm ở cả hai → lấy bản đầu."""
    found: dict[str, NewsItem] = {}
    for url in FEEDS:
        for item in parse_feed(get(url), now):
            found.setdefault(item.key, item)
    return list(found.values())
