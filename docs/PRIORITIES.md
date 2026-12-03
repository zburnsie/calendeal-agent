# Priorities (tiered backlog)

The team agreed on a tiered list: **Tier 1 = must ship**, **Tier 2 = hope to ship**, **Tier 3 = cool if there's time**.
5 people × 3 weeks, with Claude doing a lot of the building, so the scope can be bigger than usual. Still, finish Tier 1 before you start Tier 2.

Status key: ✅ done · 🟡 started · ⬜ not started. Update it when you finish something.

## Tier 1 — must ship

| # | Item | Status | Notes |
|---|---|---|---|
| 1.1 | Problem statement written, with real cited stats | 🟡 | `docs/PRODUCT_SPEC.md`. Stats need sources. |
| 1.2 | Deal ingestion from **APIs / RSS** (Slickdeals feed first) | 🟡 | `calendeal/sources/slickdeals.py`; **DealNews** category feeds added 12-01 (`sources/dealnews.py`, real end dates + codes). Both still need a live run on a laptop |
| 1.3 | **Local deals for Provo/Utah** via agent web search, limited by location/radius | 🟡 | Tuned 12-01: retries + offer filter → ~5 real deals per run (DeepSeek). Food and grocery still thin; free search (ddgs) is flaky. Next: Tavily search API and/or Kroger API (Smith's); radius filter |
| 1.4 | One-week **snapshot** ("mega scrape") saved to `data/snapshots/` | 🟡 | `python -m calendeal.main snapshot` |
| 1.5 | **Middleware**: drop expired deals + check every link with **VirusTotal**, run once per snapshot, within free API limits | ✅ | `calendeal/middleware.py`. Links now checked right before each add (D23); live VirusTotal block shown in `scripts/guardrail_check.py` |
| 1.6 | **Semantic search** over deals (embeddings + Chroma, like Lab 1), with a TF-IDF fallback | ✅ | `calendeal/vectorstore.py`: persistent Chroma index, all-MiniLM-L6-v2 via ONNX (no PyTorch); embed + LLM rerank pass every check |
| 1.7 | **RAG chat agent** (single agent) that answers from the deal store and can add to the calendar | ✅ local | `calendeal/agent.py`; works live on local Qwen incl. Approve/Reject (12-01). One DeepSeek run still to do before the demo |
| 1.8 | **Calendar output that works on Apple and Google**: `.ics` file / subscribable feed | 🟡 **verify** | Private **subscribe link** per user (`calendeal/feed.py`, D20); `.ics` download as a fallback. Built and unit-tested, but **never tested in a real Google/Apple calendar**: needs the app online (Render). Checklist: `HANDOFF.md` top entry, step 0 |
| 1.9 | **Intake**: category checkboxes + free-text notes → `UserProfile` | ✅ | App "Start" tab |
| 1.10 | **Web app, mobile-friendly**: intake, deal list, calendar link, chat | ✅ v1 | `app/app.py` (Gradio). Polish welcome |
| 1.11 | **2–3 demo profiles** that get visibly different results | ✅ | `profiles/` |
| 1.12 | **Evaluation runs**: compare matcher settings 3–4 times and report the results | ✅ | 4 runs on the 12-01 snapshot (`scripts/compare_runs.py`, Tessa), labeled: relevance 82% keywords → 59% semantic → 91% + filters → 95% + AI rerank. Results in `EVALUATION.md` → Results |
| 1.13 | Weekly limit on deals per user | ✅ | `max_deals_per_week` |

## Tier 2 — hope to ship (the "agentic" layer)

| # | Item | Status | Notes |
|---|---|---|---|
| 2.1 | **Human-in-the-loop toggle**: auto-add vs. approve-first | ✅ | Picks tab (checkboxes) + chat (`HumanInTheLoopMiddleware`, Approve/Reject buttons) |
| 2.2 | **Tappable deal cards in chat** to approve/reject | 🟡 | Cards + Approve/Reject shown when the agent pauses; per-card toggles = later |
| 2.3 | **Promo code + direct link** in each calendar event | ✅ | In event title + notes |
| 2.4 | Remove a deal from the app → it disappears from the CalenDeal calendar (swipe to dismiss) | 🟡 | Works through the subscribe link (removed deals drop out on the next refresh). Swipe gesture = later |
| 2.5 | "**Look extra hard for X this week**" → on-demand targeted search | 🟡 | Chat tool `find_local_deals` |
| 2.6 | **Brand-loyal vs. "any brand"** per product (Tide only vs. any detergent on sale) | ✅ | `brand_loyal` on the profile + intake field |
| 2.7 | "What we learned about you" editable profile page | ✅ | Top of "This week"; edit on Start |
| 2.8 | Agent gets its **own inbox** and signs up for store promo emails, then reads them as a source | ⬜ | Phase-2 idea from the meeting |
| 2.9 | Facebook group / community deal sources (public only) | ⬜ | Check terms first |
| 2.10 | **Improve the agentic workflow** (Phase 2): weekly autonomous run, multi-step plans, learning from approvals/removals | 🟡 **started** | Time-bounded deal goals added: chat/UI setup, snapshot matching, daily GitHub Actions workflow. **Planning around free times (D27, Tessa):** in-person deals get a time the user is free; the agent finds slots, spreads outings out, and reschedules on request. Feedback learning remains. See `ARCHITECTURE.md` → "Deal goal monitoring" |
| 2.11 | **Email reminders** for deals on your CalenDeal calendar (opt-in) | ⬜ **next** | Moved up from Tier 3.2 (Olivia, 12-01). Email first |
| 2.12 | **Text (SMS) reminders** (opt-in) | ⏸ **later** | Built (Tessa, D24): `calendeal/reminders.py`, `scripts/send_reminders.py` (dry run by default). **Hidden in the app for now** (12-03): a Twilio trial can't send our own message text (error 572006), so the Start tab option only shows when Twilio is set up on that server. **To turn it on later:** paid Twilio account (~$20) + A2P 10DLC registration, put `TWILIO_*` in Render's environment, then decide on a daily timer. Cost/benefit in `PRODUCT_SPEC.md` |

## Tier 3 — nice to have

| # | Item | Notes |
|---|---|---|
| 3.1 | **Photo of a paper coupon** (mailers like Cafe Rio) → read it with a vision model → add to calendar | |
| 3.2 | ~~Text / email reminders~~ | Moved to Tier 2 (2.11, 2.12) on 12-01 |
| 3.3 | Route planning to hit several deals in one trip | |
| 3.4 | AI promo-code autofill at checkout (like a password manager) | |
| 3.5 | Chrome extension / native mobile app | |
| 3.6 | Multi-agent debate (e.g., a skeptic agent that argues a deal is a scam) | The professor likes these, but the team chose a single agent |

## Explicitly out of scope

- Covering every site on the internet. A strong one-week demo is the goal.
- Buying anything or handling payments on the user's behalf.
- Broad scraping of sites that forbid it (see `docs/DATA_SOURCES.md`).
