"""National / online deals from DealNews' public category RSS feeds (editor-curated, checked before posting).

Why add it next to Slickdeals: each DealNews item carries structured fields that Slickdeals' RSS doesn't,
so less guessing:
  - dealnews:expires   a real end date/time for most deals (Slickdeals: assumed DEFAULT_DAYS)
  - dealnews:retailer  the store, as a field (Slickdeals: regex on the title)
  - dealnews:category  a fine-grained type ("Shoes", "Coats"), used as product_type
  - one feed per category, so clothing/home/beauty get real coverage, not just the front page

DealNews offers these feeds publicly (dealnews.com/rss.html); their only stated restriction is not
using the content in a public browser extension. robots.txt allows the feed paths and asks for a
2-second delay between requests, which fetch() respects. See docs/DATA_SOURCES.md.

Each feed holds roughly the newest 50 deals and changes all day, so take snapshots regularly.
"""
from __future__ import annotations

import html
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

from calendeal.models import Deal

# category feed -> our intake category (models.CATEGORIES). Comment out feeds you don't want.
FEEDS = {
    "https://www.dealnews.com/c202/Clothing-Accessories/?rss=1": "clothing",
    "https://www.dealnews.com/c142/Electronics/?rss=1": "electronics",
    "https://www.dealnews.com/c39/Computers/?rss=1": "electronics",
    "https://www.dealnews.com/c196/Home-Garden/?rss=1": "home",
    "https://www.dealnews.com/c756/Health-Beauty/?rss=1": "health & beauty",
    "https://www.dealnews.com/c186/Gaming-Toys/?rss=1": "entertainment",
    "https://www.dealnews.com/c178/Movies-Music-Books/?rss=1": "entertainment",
    "https://www.dealnews.com/c238/Automotive/?rss=1": "car",
    "https://www.dealnews.com/c211/Sports-Fitness/?rss=1": "shopping",
    "https://www.dealnews.com/c182/Office-School-Supplies/?rss=1": "shopping",
}
DEFAULT_DAYS = int(os.getenv("CALENDEAL_RSS_DEAL_DAYS", "7"))  # same setting Slickdeals uses
LOCAL_TZ = ZoneInfo(os.getenv("CALENDEAL_TZ", "America/Denver"))
CRAWL_DELAY = 2  # seconds, from dealnews.com/robots.txt
UA = {"User-Agent": "CalenDeal class project (BYU) - RSS reader"}

# DealNews category names that just repeat the feed's own category (so they say nothing about the product)
GENERIC_TYPES = {"clothing & accessories", "electronics", "computers", "home & garden", "health & beauty",
                 "gaming & toys", "movies, music & books", "automotive", "sports & fitness",
                 "office & school supplies"}

TAG_RE = re.compile(r"<[^>]+>")
CODE_RE = re.compile(r"(?:promo|coupon) codes? ((?:[\"“][A-Z0-9]{3,20}[\"”](?:,? and |, )?)+)", re.I)
QUOTED_RE = re.compile(r"[\"“]([A-Z0-9]{3,20})[\"”]")
TAIL_RE = re.compile(r"\s*(?:Buy|Shop) Now at .*$")


def _field(item: ET.Element, name: str) -> str:
    """Read a dealnews:<name> field without caring which namespace URI the feed declares."""
    for child in item:
        if child.tag.endswith("}" + name):
            return (child.text or "").strip()
    return ""


def _promo_codes(text: str) -> list[str]:
    codes: list[str] = []
    for m in CODE_RE.finditer(text):
        codes += [c for c in QUOTED_RE.findall(m.group(1)) if c not in codes]
    return codes


def _end_date(expires: str, posted: datetime) -> date:
    """The deal's last day in local time. Falls back to DEFAULT_DAYS when DealNews has no real end date.

    DealNews fills in posted + 90 days (to the second) when a deal has no stated end, so that value
    means "unknown", not "runs until March".
    """
    fallback = posted.astimezone(LOCAL_TZ).date() + timedelta(days=DEFAULT_DAYS)
    try:
        exp = datetime.fromisoformat(expires)
    except ValueError:
        return fallback
    if abs(exp - (posted + timedelta(days=90))) < timedelta(minutes=5):
        return fallback
    local = exp.astimezone(LOCAL_TZ)
    # "ends 3:00 AM" really means the night before is the last day to use it
    return local.date() - timedelta(days=1) if local.hour < 4 else local.date()


def parse_item(item: ET.Element, category: str = "shopping") -> Deal | None:
    title = html.unescape((item.findtext("title") or "").strip())
    if not title:
        return None
    raw = item.findtext("description") or ""
    desc = re.sub(r"\s+", " ", html.unescape(TAG_RE.sub(" ", raw))).strip()
    desc = TAIL_RE.sub("", desc)
    try:
        posted = parsedate_to_datetime(item.findtext("pubDate") or "")
    except (TypeError, ValueError):
        posted = datetime.now(LOCAL_TZ)

    store = _field(item, "retailer") or "Online"
    dn_type = _field(item, "category")
    codes = _promo_codes(desc)
    return Deal(
        title=title[:120],
        store=store,
        start=posted.astimezone(LOCAL_TZ).date(),
        end=_end_date(_field(item, "expires"), posted),
        description=desc[:400],
        category=category,
        channel="online",
        url=(item.findtext("link") or "").strip(),
        promo_code=" + ".join(codes),  # stacked codes ("CYBER + EXTRA20") stay together
        # Title starts with the retailer's name ("Nike Men's ...") = it's that brand's own store
        brand=store if title.lower().startswith(store.lower()) else "",
        product_type="" if dn_type.lower() in GENERIC_TYPES else dn_type.lower(),
        source="dealnews",
    )


def parse_feed(xml_text: str, category: str = "shopping") -> list[Deal]:
    root = ET.fromstring(xml_text)
    deals = [parse_item(it, category) for it in root.iter("item")]
    return [d for d in deals if d]


def fetch() -> list[Deal]:
    import requests

    deals: list[Deal] = []
    for i, (url, category) in enumerate(FEEDS.items()):
        if i:
            time.sleep(CRAWL_DELAY)
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.raise_for_status()
            deals.extend(parse_feed(r.text, category))
        except Exception as e:  # one dead feed shouldn't drop the other nine
            print(f"[warn] dealnews feed {url} failed: {e}")
    return deals


if __name__ == "__main__":
    for d in fetch()[:20]:
        print(f"{d.start}–{d.end}  [{d.category}/{d.product_type or '-'}] {d.title} @ {d.store}"
              f"  code={d.promo_code or '-'}")
