# Decision log

Decisions from the kickoff meeting (Nov 2026), plus anything decided later. Newest at the bottom. If you change a decision, add a new row; don't delete the old one.

| # | Decision | Why | Who / when |
|---|---|---|---|
| D1 | Product: an agent that finds deals that fit you and puts them on your calendar with reminders | Deals get missed or expire unused | Kickoff |
| D2 | Frame it as **saving on things you already buy**, not as encouraging spending | Real problem, honest value | Kickoff |
| D3 | v1 is a **web app with a mobile-first layout** (not a native app, not a Chrome extension) | Fastest to build; AI makes it easy to adapt to other platforms later | Kickoff |
| D4 | **Single agent**, not multi-agent | The professor said it doesn't matter; a debate setup isn't worth the complexity | Kickoff |
| D5 | Deals are stored as JSON → embedded → **semantic search / RAG** behind a chat agent with calendar tools | Reuses the Lab 1 and Lab 2 work | Kickoff |
| D6 | **Demo on one weekly snapshot** ("mega scrape") of Provo/Utah plus online deals, shown for 2–3 profiles | A strong demo doesn't need full coverage; it lets us focus on tailoring | Kickoff |
| D7 | **APIs / RSS feeds instead of web scraping** for national deals (Slickdeals first); **agent web search for local** deals by location/radius | Instructor raised the scraping-ethics concern; crowd-sourced feeds are already vetted | End of kickoff (overrides the earlier "manual scraping" plan) |
| D8 | Intake is **Pinterest-style category checkboxes + free-text notes/chat** | Checkboxes surface things people forget and become structured filters | Kickoff |
| D9 | Calendar output must work on **Apple and Google** → `.ics` feed/file | A teammate uses Apple Calendar | Kickoff |
| D10 | **HITL toggle**: auto-add vs. approve-first, with a **weekly cap** the user picks | Control and a clean calendar | Kickoff |
| D11 | **VirusTotal link checks in middleware**, run once per snapshot to stay in the free tier | Avoid scam and malicious links | Kickoff (Tier 1) |
| D12 | Tiered backlog: Tier 1 must / Tier 2 hope / Tier 3 nice | Avoid scope bloat | Kickoff |
| D13 | Work in turns, claim in the chat, leave a handoff `.md` after every session | Avoid merge conflicts; anyone can pick up the work | Kickoff |
| D14 | Everything lives in the GitHub repo, including class files | The last project's shared doc got messy | Kickoff |
| D15 | LLM = **DeepSeek `deepseek-flash`** through LangChain `init_chat_model`, thinking mode off; swappable with `CALENDEAL_LLM` | Team asked for a cheap API. Official price: $0.15–0.30 per 1M input, $0.60–1.20 per 1M output (off-peak/peak). Thinking mode needs reasoning_content passed back once tools are used, which breaks the agent loop | v1 build, Nov 21 |
| D16 | Web app in **Gradio** for v1 | Everyone used it in Lab 2; mobile layout via CSS | v1 build |
| D17 | Local search uses **DuckDuckGo via `ddgs`** (free, no key) + LLM extraction from snippets only; a deal is dropped unless its URL was in the search results | DeepSeek has no built-in web search; snippets aren't scraping; the URL rule blocks invented deals | v1 build |
| D18 | The app and agent work **without any API key** (retrieval order, search-only chat) | Demos never break on a missing key or quota | v1 build |
| D19 | **Develop on a local model** (Ollama `qwen2.5:7b`, `CALENDEAL_LLM=ollama:qwen2.5:7b`) until we deploy; DeepSeek stays the production model. Do one DeepSeek run before the demo | No shared API key until there's a hosted app to keep it in as a secret; local is free. A 7B model is weaker at tool calling, so passing locally doesn't prove DeepSeek works | Dec 1 (Olivia) |
| D20 | Deals reach calendars through a **private subscribe link** per user (`/feed/<token>.ics`), one tap for Apple (`webcal://`) or Google (add by URL). **Removed** the Google Calendar API option (`gcal.py`, `--gcal`) | Works on Apple and Google with no sign-in, and the agent's adds/removes show up on their own. The API path was Google-only and needed every user to sign in with Google (and be added as a test user) | Dec 1 (Olivia) |
| D21 | Local search uses the **Tavily search API** when `TAVILY_API_KEY` is set; free `ddgs` search stays as the fallback (updates D17) | The free search failed about half the time and found ~5 deals per run. Tavily is an official API built for agents (not scraping), free tier 1,000 searches/month, free for students. A full local-search run is ~13 searches; a chat "look for X" is ~1 + the profile's category queries | Dec 1 (Olivia) |
| D22 | **Host on Render's free plan** (`render.yaml`), with user data in Render's free **Postgres** and the semantic search on **Chroma's built-in all-MiniLM-L6-v2 (ONNX, no PyTorch)** in a persistent deal index (`vectorstore.py`) | Hugging Face needs a paid plan (or a 30-day-old account) for Gradio; Vercel can't run a long-lived Python app or fit our packages. Render is free and runs the app as is, but has 512 MB of memory and wipes its disk on restart: PyTorch pushed us to ~677–826 MB, the ONNX model + small embedding batches + building the index at deploy time bring it to ~460–495 MB. Same model, identical scores. Free Postgres expires after 30 days | Dec 1 (Olivia) |
| D23 | **Check links with VirusTotal right before a deal is added to a calendar** (`middleware.check_before_add`), in the chat agent's `add_to_calendar` and the app's Add / auto-add. Flagged = blocked with a message; a link VirusTotal doesn't know yet = added, marked "not yet safety-checked" in the event. The snapshot-wide check (D11) stays optional (updates D11) | Adding to the calendar is the one consequential action, so that's where the gate belongs. Usually 1–3 links, so it fits the free 4/min, 500/day; checking all ~350 snapshot deals takes ~90 min. Verdicts are cached | Dec 2 (Tessa) |
| D24 | **Text reminders through Twilio, sent by a script run by hand** (`scripts/send_reminders.py`, dry run unless `--send`), opt-in on the Start tab. Twilio **trial** for the demo (verified numbers only). Not an agent tool | Texts are what students actually see. The trial is free and needs no carrier registration; texting any US number needs a paid account + A2P 10DLC registration (days to weeks, fees). The free Render app sleeps, so it can't send on time by itself; a daily GitHub Actions job is the next step but needs the team's OK and the database URL as a secret. Keeping sending out of the agent keeps "the agent never messages anyone" true | Dec 2 (Tessa) |
| D25 | **Google Calendar on a phone gets its own path** (updates D20): phones see "Email the link to myself" / "Copy my calendar link" + 2 steps to finish once on a computer, and every deal on the Calendar tab has a **+ Google Calendar** one-off add (Google's new-event link). The one-click `cid=` button shows only on computers | Google can't subscribe to a calendar URL from its phone apps at all: the Android app swallows the `cid=` link and shows nothing, iPhone has no "Add by URL". Once added on a computer, it syncs to the phone app by itself. The per-deal link works in the phone app but doesn't update later | Dec 2 (Olivia) |
| D26 | **QA cycle with Claude Code agents for development** (`/qa-cycle`, `.claude/agents/`, `docs/QA_LOOP.md`): testers (Playwright on iPhone/Pixel/desktop) → reviewer triage → designer → engineers → reviewer re-review, plus Playwright tests in CI on every PR. This is how *we build* the app; the CalenDeal product agent stays single-agent (D4) | Agents found real phone bugs unit tests can't see (5th tab overflowed the page; Google dead end). Keeping tester, fixer and reviewer separate means nobody grades their own work. Plain Playwright in CI keeps found bugs fixed at no API cost | Dec 2 (Olivia) |
| D27 | **In-person deals go on the calendar at a time the user says they're free**, not all day (`calendeal/scheduling.py`). Start tab: "When are you free for in-person deals?" (days + morning/afternoon/evening). Every add path gives in-person deals the first free slot; the chat agent gets `find_times` (open slots: inside the deal's dates, on the days/hours the deal names like "$5 Tuesdays" or "2-5 pm", not clashing with another planned outing) and `reschedule`, and can pass its chosen time to `add_to_calendar`. Online deals and users who set nothing stay all-day. **We do not read the user's own calendar** | Makes the agent plan, not just find: it weighs the deal's window, the user's free times, and outings already planned, then explains the time it chose. Reading a real calendar would need Google sign-in (removed in D20), token storage, a privacy policy, and has no Apple equivalent; asking the user gets most of the benefit with none of that risk. Deal hours come from free text, so they're best effort | Dec 3 (Tessa) |

## Open questions

- **Where to host?** As built, the app doesn't fit Vercel: Vercel Python functions max out at 500 MB unzipped (our installed deps are ~1.9 GB, PyTorch alone 631 MB) and Gradio isn't a documented framework there. Options: Hugging Face Spaces (built for Gradio, key as a secret; creating a Gradio Space needs a PRO account; free tier sleeps when idle), or Vercel for a rewritten JS front end + the Python agent hosted elsewhere. Team decision.

- **A typed name is the only login** (QA onboarding-picks-7b). Anyone who types another student's exact name on Start and saves gets her calendar, private subscribe link and goals, can remove her deals, and overwrites her profile. Options: (a) a light per-user secret (a personal return link or a short PIN set at sign-up, needed to reopen an existing name); (b) refuse to reuse an existing name from a new browser and point to the return link; (c) accept the risk for the class demo, demo profiles only, and record it here and in `GUARDRAILS.md`. Team decision; until then, don't invite real classmates to save profiles on the hosted app.
- Is reading the Slickdeals RSS feed once a week OK with the professor, given its robots.txt disallows automated fetching of that path? (See `DATA_SOURCES.md`.)
- Which local deal sources are actually reachable and allowed? (Facebook groups are mostly behind a login.)
- Gradio was chosen for v1 (D16). Revisit (e.g., React) only if the swipe-to-dismiss UI is a must.
- Host the `.ics` feed somewhere (so subscriptions auto-update) or just offer a download for the demo?
- ~~Which LLM?~~ DeepSeek (D15).
- Brand-loyal vs. "show me alternatives": default per category?

## Ideas we considered and set aside

| Idea | Status |
|---|---|
| Travel-deals agent | Other project idea, not chosen |
| Manual HTML scraping of many deal sites as the main source | Replaced by D7 (APIs/RSS + local agent search) |
| Multi-agent debate (e.g., a skeptic agent) | Not needed (D4); maybe Tier 3 for fun |
| Agent that only re-shows deals already on deal sites | Rejected: the value is tailoring plus finding local and less obvious deals |
| Native mobile app / Chrome extension for v1 | Deferred (D3) |
