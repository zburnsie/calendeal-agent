# Architecture

**One agent.** The team decided a single agent is enough; the professor said single vs. multi-agent doesn't matter. Reuse what we built in the labs (semantic search with Chroma, the RAG chatbot, middleware/HITL, Gradio) instead of starting over.

## Pipeline

```mermaid
flowchart LR
    subgraph Ingest["1. Ingest (weekly, once)"]
        A1["RSS / APIs<br/>Slickdeals + DealNews feeds"]
        A2["Agent web search<br/>local Provo/Utah deals"]
        A3["Hand-entered /<br/>sample deals"]
    end
    Ingest --> S["Snapshot<br/>data/snapshots/&lt;week&gt;.json"]
    S --> M["2. Middleware<br/>drop expired · VirusTotal link check<br/>(cached, rate-limited)"]
    M --> V["3. Deal store<br/>Chroma + all-MiniLM-L6-v2"]
    P["User profile<br/>intake checkboxes + notes"] --> R
    V --> R["4. Match<br/>filters → semantic search → LLM rerank + 'why you'"]
    R --> H{"5. HITL mode"}
    H -- auto --> C["6. Calendar<br/>private .ics subscribe link<br/>(Apple + Google)"]
    H -- approve --> U["Deal cards in the app:<br/>tap to keep"] --> C
    V --> Chat["RAG chat agent<br/>tools: search_deals, add_to_calendar"]
    Chat --> C
```

## Chat agent tools

`search_deals` (RAG retrieval) · `weekly_picks` · `find_local_deals` (live web search, "look extra hard for X") · `create_deal_goal` / `list_deal_goals` / `stop_deal_goal` · `find_times` (open slots for an in-person deal that fit when the user is free, D27) · `add_to_calendar` (paused for approval in approve mode; takes the time the agent chose for in-person deals) · `reschedule` (move a planned deal) · `remove_from_calendar` · `my_calendar`. The system prompt forbids inventing deals: it may only mention deals the tools return, by id.

## Modules

| Path | Job | Status |
|---|---|---|
| `calendeal/models.py` | `Deal` and `UserProfile`: the shared data shapes every other module uses | ✅ updated |
| `calendeal/sources/` | One module per source; each exposes `fetch() -> list[Deal]` | sample ✅, slickdeals 🟡, dealnews 🟡, local_search ✅ |
| `calendeal/snapshot.py` | Runs all sources once, saves a dated JSON snapshot, and loads it back | ✅ |
| `calendeal/middleware.py` | Expiry filter + VirusTotal URL check with a cache and 4-per-minute throttle | ✅ (needs `VIRUSTOTAL_API_KEY`) |
| `calendeal/vectorstore.py` | Persistent Chroma deal index (all-MiniLM-L6-v2 via ONNX); `python -m calendeal.vectorstore build` embeds a snapshot ahead of time | ✅ |
| `calendeal/matcher.py` | Hard filters → semantic retrieval (Chroma if installed, else TF-IDF) → optional LLM rerank; `search()` for the chat agent | ✅ |
| `calendeal/llm.py` | One place to get the chat model (`init_chat_model`), DeepSeek by default; `structured()` = Pydantic + bounded retry | ✅ |
| `calendeal/store.py` | Per-user profile, calendar, dismissed deals, subscribe token: files locally, Postgres when `DATABASE_URL` is set (Render) | ✅ |
| `calendeal/monitoring.py` | Saves time-bounded natural-language deal goals and records new matches per snapshot | ✅ |
| `calendeal/ics.py` | Builds a `.ics` calendar from picked deals (works with Apple, Google, Outlook) | ✅ |
| `calendeal/main.py` | CLI: `snapshot`, `match`, `--ics` | ✅ |
| `calendeal/agent.py` | RAG chat agent (LangChain `create_agent` + tools + `HumanInTheLoopMiddleware`) | ✅ v1 |
| `calendeal/sources/local_search.py` | Web search (ddgs, no key) → LLM extracts deals (Pydantic); drops deals whose URL wasn't in the results | ✅ v1 |
| `app/app.py` | Gradio web app, mobile layout: intake, weekly picks, calendar, chat | ✅ v1 |

## Deal goal monitoring

Users can save a natural-language query and a duration (1–90 days) from the Monitoring tab or by
asking the chat agent to watch for something. Goals and their matches use the existing per-user
store, so they persist in local files or Postgres. The matcher checks only non-expired deals that
start before the goal expires, applies the profile's avoid and brand rules, and stores each deal
once per goal. Users can stop goals and explicitly add matched deals to their calendar through the
existing VirusTotal gate.

The app checks goals when a user loads their profile. The **Deal goal monitoring** GitHub Actions
workflow fetches RSS deals daily and runs a constrained LLM agent for each active goal. The agent
reviews semantic candidates and can call a one-query targeted local search when none clearly fit;
that search is limited to once per goal every three days. The agent has no calendar-write or messaging
tools. Retrieval is capped at 12 candidates; a goal-specific relevance pass keeps at most three direct
fits per check and eight currently active matches per goal. Legacy unreviewed matches are hidden
until re-screened. The workflow needs the Render **external** `DATABASE_URL` plus `DEEPSEEK_API` and
`TAVILY_API_KEY` as GitHub secrets. Matches are shown the next time the user opens the Monitoring
tab; this version does not send push, email, or SMS alerts. Run a local check with
`python -m calendeal.main monitor --snapshot latest`; add `--agentic` to enable targeted search.

## Data model (short version)

`Deal`: title, store, start, end (inclusive), description, category, channel (in store / online), url, location, **promo_code**, **brand**, **product_type**, source, plus `link_safe` (set by middleware) and `score`/`reason` (set by the matcher).

`UserProfile`: name, **categories** (from the checkboxes), interests (free text), stores, avoid, location, **radius_miles**, prefers_online, **brand_loyal**, **notes**, **hitl_mode** (`auto` | `approve`), max_deals_per_week.

Full definitions: `calendeal/models.py`.

## Matching, step by step

1. **Hard filters.** Drop deals that are expired, outside the profile's categories (when categories are set), on the avoid list, or flagged unsafe.
2. **Retrieve.** Embed `profile.text()` and search the deal collection (Chroma + `all-MiniLM-L6-v2`, same as Lab 1). If `chromadb`/`sentence-transformers` aren't installed, fall back to TF-IDF so tests and quick runs still work.
3. **Boosts.** Favorite stores, preferred channel, and brand-loyal products get a small score bump. Brand-loyal means: only show *that* brand for that product type.
4. **Rerank.** With an LLM key (DeepSeek by default), the model picks the final ≤ `max_deals_per_week` deals and writes a "why you" line for each, as Pydantic structured output with a bounded retry. Without a key, the top retrieval scores are kept.

## Calendar: why `.ics` is the default

One teammate uses Apple Calendar, so the Google-only API wasn't enough. An `.ics` file can be imported anywhere. Served from a URL, it becomes a **subscription**: when we regenerate the file (say, after a user swipes a deal away), every subscribed calendar updates. That's how the app delivers deals: each user gets a private subscribe link (see "Calendar subscribe link" below). The Google Calendar API path was removed (D20): Google-only, and every user would need a Google sign-in.

### Calendar subscribe link

`calendeal/feed.py`: every user gets a secret token (`data/users/<user>/feed_token`), and the app serves their calendar at `<app url>/feed/<token>.ics`, rebuilt from `calendar.json` on every request. The Calendar tab shows **Subscribe in Apple Calendar** (`webcal://` link) and **Add to Google Calendar** (`calendar.google.com/calendar/r?cid=…`). The `.ics` asks subscribers to refresh hourly (Apple honors it; Google refreshes on its own schedule, often every few hours). The app and the feed run on one server (`app/app.py` → `serve()`: FastAPI + Gradio). Set `CALENDEAL_PUBLIC_URL` when hosting if the app can't work out its own URL. Google can't reach `localhost`, so Google subscriptions need the hosted app.

Each event is all-day across the deal window, has a reminder before it starts, and includes the store, the "why you" line, the promo code, and the link.

## Stack

- Python 3.11+
- Embeddings and vector store: `sentence-transformers` (`all-MiniLM-L6-v2`) + `chromadb` (Lab 1)
- LLM: **DeepSeek `deepseek-flash`** via `langchain-deepseek` + `init_chat_model` (cheap: pennies per weekly run). Thinking mode off by default (see `calendeal/llm.py`). Swap to Claude or a local Ollama model with `CALENDEAL_LLM`.
- Agent and HITL: `langchain` `create_agent` + `HumanInTheLoopMiddleware` (middleware lab)
- Web UI: Gradio Blocks, mobile layout (Lab 2)
- Local search: `ddgs` (DuckDuckGo, free, no key)
- Tracing / evals: LangSmith (optional; on with `LANGSMITH_TRACING=true`). `calendeal/tracing.py` labels the non-LangChain steps so each trace shows the whole pipeline; see `EVALUATION.md` → "Tracing with LangSmith"
