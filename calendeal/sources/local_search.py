"""Local deals (Provo / Utah County by default) found with web search + the LLM. Tier 1.3.

How it works:
  1. For each category, run a web search like "pizza deals this week Provo UT". With TAVILY_API_KEY
     set, that's the Tavily search API (built for agents; free tier 1,000 searches/month). Without it,
     or if Tavily fails, it's DuckDuckGo via the free `ddgs` package (no key, but flaky).
  2. Hand ONLY the search snippets (title, link, summary) to the LLM and ask for structured deals
     (Pydantic schema + bounded retry, same as the Lab 4 structured-output script).
  3. Keep a deal only if its URL is one of the search results: the model can't invent a source.

We read search-result snippets, not the sites themselves, so this isn't scraping. Every URL still
goes through middleware.py (VirusTotal) before it can reach a calendar.

Bulk category search is off unless CALENDEAL_LOCAL_SEARCH=1, because each run costs a few LLM calls.
Saved deal goals can instead trigger one focused search when the monitoring agent decides the current
snapshot has no credible match.
"""
from __future__ import annotations

import os
import re
import time
from datetime import date, timedelta
from email.utils import parsedate_to_datetime

from pydantic import BaseModel, Field

from calendeal import llm
from calendeal.models import CATEGORIES, Deal
from calendeal.tracing import step

LOCATION = os.getenv("CALENDEAL_LOCATION", "Provo, UT")
RESULTS_PER_QUERY = 8

# What to search for in each intake category (local, in-person things first).
# Tuned 2026-12-01 after the first live runs: plain "X deal" queries often returned nothing, and the
# hits that worked were named offers (Megaplex MegaReelDeals, Cinemark Discount Tuesdays, Konala BOGO).
QUERIES = {
    "food": ["restaurant BOGO deal this week", "BYU student discount food", "happy hour food specials",
             "free food deal this week"],
    "grocery": ["grocery weekly ad sale"],
    "car": ["oil change coupon", "car wash discount"],
    "entertainment": ["discount movie tickets", "college student discount activities"],
    "clothing": ["clothing store sale this week"],
    "health & beauty": ["haircut student discount", "pharmacy weekly deals"],
}
SEARCH_TRIES = 3  # ddgs is free but flaky: the same query often fails once and works on a retry
TAVILY_URL = "https://api.tavily.com/search"  # docs: docs.tavily.com/documentation/api-reference/endpoint/search
MAX_POST_AGE_DAYS = 120  # drop results posted longer ago than this (old Instagram/Facebook posts, old articles)
MAX_PER_CATEGORY = 5     # keep one category (e.g. car: lots of oil-change coupons) from crowding out the rest

# A real deal names an offer. Store home pages and location pages don't (seen in the 12-01 run).
OFFER_RE = re.compile(
    r"\$\s?\d|\d+\s?%|\bbogo\b|\bbuy one\b|\bfree\b|\b\d+\s?for\s?\$?\d|2[- ]for[- ]1|half[- ]?(?:off|price)"
    r"|\boff\b|\bdiscount|\bhappy hour\b|\bspecials?\b|\bcoupon\b|\bpromo\b",
    re.I,
)


def names_an_offer(text: str) -> bool:
    return bool(OFFER_RE.search(text or ""))


AMOUNT_RE = re.compile(r"\$\s?(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s?%")


def amounts(text: str) -> set[str]:
    """Prices and percentages in text, normalized: '$15.00' -> '$15', '50 %' -> '50%'."""
    out = set()
    for dollars, pct in AMOUNT_RE.findall(text or ""):
        num = dollars or pct
        num = num.rstrip("0").rstrip(".") if "." in num else num
        out.add(f"${num}" if dollars else f"{num}%")
    return out


UNKNOWN_STORES = {"", "unknown", "n/a", "na", "none", "various", "local business", "multiple"}


class FoundDeal(BaseModel):
    title: str = Field(description="short name of the deal, e.g. 'BOGO burritos'")
    store: str = Field(description="business name")
    url: str = Field(description="the search result link this deal came from, copied exactly")
    description: str = Field(default="", description="one sentence: what you get and any conditions")
    promo_code: str = Field(default="", description="code to use, if the snippet gives one")
    start: str | None = Field(default=None, description="YYYY-MM-DD if stated, else null")
    end: str | None = Field(default=None, description="YYYY-MM-DD if stated, else null")
    channel: str = Field(default="in store", description="'in store', 'online', or 'in store & online'")


class FoundDeals(BaseModel):
    deals: list[FoundDeal]


def search_backend() -> str:
    return "tavily" if os.getenv("TAVILY_API_KEY", "").strip() else "ddgs"


def tavily_search(query: str, max_results: int = RESULTS_PER_QUERY) -> list[dict]:
    """One Tavily basic search (1 credit). Raises on HTTP errors (401 bad key, 429 rate limit, 432 out of credits)."""
    import requests

    r = requests.post(
        TAVILY_URL,
        headers={"Authorization": f"Bearer {os.environ['TAVILY_API_KEY'].strip()}"},
        json={"query": query, "max_results": max_results, "search_depth": "basic", "topic": "general",
              "country": "united states", "include_answer": False, "include_published_date": True},
        timeout=20,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Tavily search failed (HTTP {r.status_code})")  # never include the key
    return [
        {"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", ""),
         "published": x.get("published_date") or ""}
        for x in r.json().get("results", [])
    ]


@step("web search", run_type="tool")
def web_search(query: str, max_results: int = RESULTS_PER_QUERY, tries: int = SEARCH_TRIES) -> list[dict]:
    """Tavily if TAVILY_API_KEY is set (falls back to free search if it fails), else free DuckDuckGo search."""
    if search_backend() == "tavily":
        try:
            return tavily_search(query, max_results)
        except Exception as e:
            print(f"[warn] {e}; using the free search for '{query}'")
    return ddgs_search(query, max_results, tries)


def ddgs_search(query: str, max_results: int = RESULTS_PER_QUERY, tries: int = SEARCH_TRIES) -> list[dict]:
    from ddgs import DDGS

    for attempt in range(tries):
        try:
            return [
                {"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")}
                for r in DDGS().text(query, max_results=max_results)
            ]
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(1 + 2 * attempt)  # back off: 1 s, then 3 s
    return []


def _parse_date(s: str | None, fallback: date) -> date:
    try:
        return date.fromisoformat(s) if s else fallback
    except ValueError:
        return fallback


def _published(r: dict) -> date | None:
    """When a search result was posted, if the search API knows (Tavily does; free search doesn't)."""
    raw = (r.get("published") or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        try:
            return parsedate_to_datetime(raw).date()
        except (TypeError, ValueError, IndexError):
            return None


def too_old(r: dict, today: date) -> bool:
    posted = _published(r)
    return posted is not None and (today - posted).days > MAX_POST_AGE_DAYS


@step("local search: extract deals")
def extract(results: list[dict], category: str, location: str, today: date, model=None) -> list[Deal]:
    """Turn search snippets into Deals with the LLM. Drops old posts and anything whose URL wasn't in the results."""
    results = [r for r in results if not too_old(r, today)]
    if not results:
        return []
    listing = "\n".join(
        f"- {r['title']} | {r['url']} | " + (f"posted {_published(r)} | " if _published(r) else "") + r["snippet"]
        for r in results
    )
    prompt = (
        f"Today is {today:%A %B %d, %Y}. These are web search results for {category} deals near {location}.\n"
        "List only real, specific deals at a named local business (a price, % off, BOGO, free item, "
        "or code). Skip listicles, news, coupon-aggregator homepages, and anything expired or not near "
        f"{location}. Skip a store's home page or location page unless the result itself states a "
        "specific offer; put that offer in the description.\n"
        "Not deals: regular prices or price lists, memberships or subscriptions at their normal price, and "
        "sign-up perks like birthday rewards. Skip grand-opening or limited-time promotions unless the result "
        "shows they are happening now. When a result shows when it was posted, skip offers from posts more than "
        "a couple of months old unless the result says the offer is ongoing (like 'every Tuesday').\n"
        "Copy the url exactly from the result it came from. Return an empty list if nothing qualifies.\n\n"
        f"Results:\n{listing}"
    )
    found = llm.structured(FoundDeals, prompt, model=model)
    if not found:
        return []

    allowed = {r["url"] for r in results}
    week_end = today + timedelta(days=6)
    deals = []
    for f in found.deals:
        if f.url not in allowed:
            continue  # guard: the model must cite one of the actual results
        snippet = next((f"{r['title']} {r['snippet']}" for r in results if r["url"] == f.url), "")
        if not names_an_offer(f"{f.title} {f.description} {snippet}"):
            continue  # guard: a store page with no stated offer isn't a deal
        store_name = re.sub(r"\(.*?\)", "", f.store).strip().lower()
        if store_name in UNKNOWN_STORES or store_name == location.split(",")[0].strip().lower():
            continue  # guard: we have to be able to tell the user where the deal is ("Provo" isn't a store)
        if not amounts(f.title) <= amounts(snippet):
            continue  # guard: every price/percent in the title must appear in the result it cites
        start = _parse_date(f.start, today)
        end = max(_parse_date(f.end, week_end), start)
        deals.append(Deal(
            title=f.title[:120], store=f.store[:60], start=start, end=end,
            description=f.description[:300], category=category, channel=f.channel or "in store",
            url=f.url, location=location, promo_code=f.promo_code, source="local_search",
        ))
    return deals


@step("local search")
def search(
    categories: list[str] | None = None,
    location: str = LOCATION,
    extra: str = "",
    today: date | None = None,
    model=None,
    searcher=web_search,
) -> list[Deal]:
    """Search for local deals. `extra` adds a targeted query ("look extra hard for X this week")."""
    today = today or date.today()
    model = model or llm.get_model(temperature=0)
    if model is None:
        print("[warn] local_search needs an LLM key (DEEPSEEK_API_KEY by default); skipped")
        return []

    plan: list[tuple[str, str]] = []
    for cat in categories or list(QUERIES):
        for q in QUERIES.get(cat, [f"{cat} deals"]):
            plan.append((cat, q))
    if extra:
        plan.insert(0, ("shopping" if not categories else categories[0], extra))

    print(f"  local_search: {len(plan)} searches via {search_backend()}")
    deals: list[Deal] = []
    for cat, q in plan:
        try:
            results = searcher(f"{q} {location}")
        except Exception as e:
            print(f"[warn] search failed for '{q}': {e}")
            continue
        deals.extend(extract(results, cat if cat in CATEGORIES else "shopping", location, today, model))
    return cap_per_category(dedupe(deals))


@step("targeted local deal search")
def search_targeted(query: str, location: str = LOCATION, today: date | None = None, model=None) -> list[Deal]:
    """Run one focused web query for a saved goal, then extract only sourced deal offers."""
    query = " ".join((query or "").split())
    if not query:
        return []
    today = today or date.today()
    model = model or llm.get_model(temperature=0)
    if model is None:
        print("[warn] targeted local search needs an LLM key; skipped")
        return []
    try:
        results = web_search(f"{query} deal discount sale {location}")
    except Exception as e:
        print(f"[warn] targeted search failed for '{query}': {e}")
        return []
    category = _category_for_query(query)
    return dedupe(extract(results, category, location, today, model))


def _category_for_query(query: str) -> str:
    """A lightweight label for extracted offers; matching still uses the full goal query."""
    text = query.lower()
    words = {
        "food": ("sushi", "restaurant", "pizza", "food", "cafe", "coffee", "burger", "taco"),
        "grocery": ("grocery", "groceries", "produce", "market", "milk", "bread"),
        "car": ("car", "oil change", "tire", "car wash"),
        "home": ("home", "grill", "furniture", "appliance", "mattress", "patio"),
        "electronics": ("tv", "laptop", "phone", "computer", "headphones", "camera"),
        "clothing": ("clothing", "shoes", "jacket", "coat", "shirt", "dress"),
        "entertainment": ("movie", "concert", "tickets", "event", "game"),
        "health & beauty": ("haircut", "salon", "beauty", "pharmacy", "skincare"),
    }
    for category, terms in words.items():
        if any(term in text for term in terms):
            return category
    return "shopping"


def _offer_key(d: Deal) -> tuple:
    """Same store + same numbers in the title = same deal (e.g. two pages for Jiffy Lube's $15 off)."""
    store_key = " ".join(re.sub(r"\(.*?\)", "", d.store.lower()).replace("'", "").split()[:2])
    nums = tuple(sorted(set(re.findall(r"\d+(?:\.\d+)?", d.title))))
    return store_key, nums or re.sub(r"[^a-z0-9]+", " ", d.title.lower()).strip()


def dedupe(deals: list[Deal]) -> list[Deal]:
    seen, out = set(), []
    for d in deals:
        key = _offer_key(d)
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def cap_per_category(deals: list[Deal], cap: int = MAX_PER_CATEGORY) -> list[Deal]:
    counts: dict[str, int] = {}
    out = []
    for d in deals:
        counts[d.category] = counts.get(d.category, 0) + 1
        if counts[d.category] <= cap:
            out.append(d)
    return out


def fetch() -> list[Deal]:
    if os.getenv("CALENDEAL_LOCAL_SEARCH") != "1":
        return []
    return search()
