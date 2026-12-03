# Handoff log

Newest entry at the top. Every work session (you + your Claude) adds one before stopping.

Template:

```
## YYYY-MM-DD — <name> (+ Claude) — branch <branch>
**Did:**
**Left / next:**
**Broken or unsure:**
**Files touched:**
```

---

## 2026-12-03 — Tessa (+ Claude) — branch `tessa/quiet-link-note`
**Did:** Chat replies kept saying links "haven't been safety-checked". Cause: every search result the agent read carried "(link not safety-checked yet)", because links are only checked with VirusTotal right before they go on the calendar (D23), so nearly every suggestion is unchecked by design. Removed that note from search results and This week cards; the system prompt says links are checked automatically and to only mention a blocked link. Deals already on the calendar whose link VirusTotal didn't know still get a note ("Link not known to VirusTotal yet"), worded so it doesn't sound like a failure. 229 tests.
**Left / next:** If Render has no `VIRUSTOTAL_API_KEY`, every calendar deal shows that note; add the key there.
**Broken or unsure:** Nothing known.
**Files touched:** `calendeal/agent.py`, `calendeal/ics.py`, `app/app.py`, `tests/test_ui.py`, `tests/test_link_gate.py`, `tests/test_agent.py`, `docs/GUARDRAILS.md`, `docs/HANDOFF.md`.

## 2026-12-03 — Tessa (+ Claude) — branch `tessa/schedule-reasons`
**Did:** Removed deals were blocked forever, even when you checked one and clicked Add ("0 added because you removed them before"). Now a removed deal still never comes back on its own (picks, auto-add), but picking it yourself (This week / Monitoring Add buttons, or asking in chat) brings it back and it stops counting as removed (`store.add(bring_back=True)`); the note says "Brought back 1 you'd removed before". Also: when no free time fits an in-person deal, the agent now says why in plain words (`scheduling.why_no_time`): the deal's only matching day already passed this week, they're never free on the day the deal runs, the deal's hours are outside their free times, or their free slots are taken by other outings. Found testing on Thursday: "$5 Tuesdays" (Dec 1–7) had no slot because Tue Dec 1 had passed, but the agent only said it "didn't fit your schedule" to someone free on Tuesdays. Live check: it now explains that and offers all-day or a deal goal. 235 unit + 53 browser tests.
**Left / next:** Our deal data treats weekly specials ("$5 Tuesdays") as one week long; a recurring-deal field would let it plan next week's Tuesday.
**Broken or unsure:** Nothing known.
**Files touched:** `calendeal/scheduling.py`, `calendeal/agent.py`, `calendeal/store.py`, `app/app.py`, `tests/test_scheduling.py`, `tests/test_agent.py`, `tests/test_ui.py`, `docs/GUARDRAILS.md`, `docs/HANDOFF.md`.

## 2026-12-03 — Tessa (+ Claude) — branch `tessa/availability`
**Did:** Availability planning (D27). Start tab → "When are you free for in-person deals? (optional)": days + morning/afternoon/evening. In-person deals (eating out, events, in-store) now go on the calendar as a 1-hour event at a free time instead of all day; online deals stay all-day. New `calendeal/scheduling.py` finds slots inside the deal's dates, on the days/hours the deal names ("$5 Tuesdays", "happy hour 2-5 pm"), not clashing with another planned outing; `store.add` schedules on every add path. Agent: new `find_times` and `reschedule` tools, and `add_to_calendar` takes the time it chose (checked by `scheduling.fits`; a refused time falls back to the first free slot and the agent is told why). Calendar file: timed events in Mountain Time (VTIMEZONE), reminder 1 hour before; Google's "+ Google Calendar" link uses the time too. Approval cards show the planned time. Live test (DeepSeek): it searched, called find_times for both deals, spread them out, explained, and rescheduled on "I'm busy Tuesday"; that test caught a "$5 Tuesdays" deal being put on Thursday, now fixed. Guardrail check still 10/10. Includes #19's Chroma fix (merged in, so this branch can be tested). 227 unit tests + 53 browser tests.
**Also:** Text reminders are now hidden in the app unless Twilio is set up on that server (D24a, `reminders.configured()`); PRIORITIES 2.12 is ⏸ later with the steps to turn it back on. The browser-test server sets placeholder Twilio values so its reminder-validation test still runs.
**Left / next:** Try it in the app: set free times on Start, add picks, check times on the Calendar tab and in Apple/Google. Ideas: let the agent ask "when are you free?" in chat if nothing is set; use deal locations for travel time.
**Broken or unsure:** Deal days/hours are read from free text (regex), so some are missed. A deal with no free slot goes on all-day. Weekly limit still counts deals, not outings.
**Files touched:** `calendeal/scheduling.py` (new), `calendeal/models.py`, `calendeal/store.py`, `calendeal/agent.py`, `calendeal/ics.py`, `calendeal/feed.py`, `app/app.py`, `calendeal/reminders.py`, `tests/test_scheduling.py` (new), `tests/test_ui.py`, `tests/e2e/server.py`, `docs/DECISIONS.md`, `docs/ARCHITECTURE.md`, `docs/GUARDRAILS.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

## 2026-12-02 — Tessa (+ Claude) — branch `tessa/chroma-lock`
**Did:** Fixed a crash in chat: when the agent's first action was two search tools at once, both threads opened the Chroma deal index at the same moment and Chroma raised `KeyError: '.../data/chroma'`. `vectorstore.collection()` is now locked so it opens once. Found while re-running LangSmith traces. Also re-ran `scripts/guardrail_check.py` on main with Spencer's deal-monitoring tools: 10/10 passed, all scored in LangSmith. 130 tests.
**Left / next:** Nothing for this fix.
**Broken or unsure:** `guardrail_check.py` prints a LangSmith deprecation warning for feedback without a session id; scores still save.
**Files touched:** `calendeal/vectorstore.py`, `tests/test_vectorstore.py`, `docs/HANDOFF.md`.

## 2026-12-03 — Olivia (+ Claude) — branch `olivia/google-calendar-mobile`
**Did:** Fixed Google Calendar on phones (Google can't subscribe from its phone apps at all, so phones now get send-yourself-the-link steps and a per-deal "+ Google Calendar" add; D25). Built Playwright browser tests (iPhone 15, Pixel 7, Desktop) and CI for every PR, plus the `/qa-cycle` agent team (tester → reviewer → designer → engineer → re-review; D26, `docs/QA_LOOP.md`). Ran the first cycle on everything incl. Spencer's deal monitoring: 17 fixes with tests, including two privacy holes (any student's data was reachable by name). Report: `docs/qa/2026-12-03-calendar-mobile.md`.
**Left / next:** Team decisions in the report (name-only login, turning on the monitoring cron, Monitoring layout). Tessa's PR #18 is merged into main and into this branch. After deploy, check the phone Google steps and the "+ Google Calendar" buttons on a real Android and iPhone.
**Broken or unsure:** Not tested on real devices, only Playwright emulation. Anyone who types another student's exact name still gets into her profile (7b, needs a decision).
**Files touched:** `app/app.py`, `calendeal/{feed,store,monitoring,matcher,agent,main}.py`, `tests/` (+ `tests/e2e/`), `.claude/`, `.github/workflows/tests.yml`, docs.

## 2026-12-02 — Tessa (+ Claude) — branch `tessa/google-empty-feed`
**Did:** Fixed Google Calendar's "Unable to add calendar. Check link." The subscribe feed for a calendar with no deals had zero events, which isn't a valid calendar file (RFC 5545 needs at least one item); Apple tolerates it, Google refuses it. People subscribe *before* adding deals (the app tells them to), so everyone on Google hit this. Now an empty feed has one all-day "CalenDeal is connected" event that disappears once a real deal is added (`ics.placeholder_event`, feed only; the download file is unchanged). Also: the subscribe boxes now say to do Google once on a computer (the Google Calendar phone app can't subscribe) and how to add by URL. 131 tests.
**Left / next:** After deploy, re-test on Google: Settings → Add calendar → From URL with your link, on a computer. Google refreshes subscribed calendars every few hours, so new deals show up late.
**Broken or unsure:** Haven't seen Google accept it yet (needs the deploy). What we found testing on the hosted app: the failing link was the default "Example Student" profile (0 deals); a link for a profile with deals (Grocery Saver Gabe, 1 deal) is a valid file and should add fine. Each saved name has its own link: add deals under the same name whose link you subscribe to. Apple showed events right away because it was subscribed to a profile with deals and refreshes faster. The placeholder is fixed text, not a deal: no link, not saved to the user's calendar, not seen by the agent, so it doesn't bypass the middleware/HITL. If the team would rather not show it, alternatives: a time-zone-only file (valid, but untested with Google) or telling Google users to add a deal before subscribing.
**Files touched:** `calendeal/ics.py`, `calendeal/feed.py`, `app/app.py`, `tests/test_feed.py`, `tests/test_ui.py`, `docs/HANDOFF.md`.

## 2026-12-02 — Spencer (+ Codex) — branch `spencer/deal-monitoring-relevance`

**Did:** Tightened noisy goal matches. Retrieval now considers at most 12 candidates; a goal-specific relevance pass keeps at most 3 direct matches per check and 8 currently active matches per goal. Existing legacy results are hidden until re-screened; the scheduled agent requalifies them and keeps only the best direct fits. With no LLM, matching falls back to strict goal-term overlap. The Monitoring tab now hides unqualified and expired results.

**Left / next:** Add/run focused tests for candidate qualification, old-history screening, and the result caps; then merge and re-run the production monitoring workflow.

**Broken or unsure:** No tests were added or run in this session. The relevance quality depends on the LLM's structured output when agentic mode is enabled. Existing old records are not deleted; rejected ones are retained with `qualified: false` and hidden from the UI.

**Files touched:** `app/app.py`, `calendeal/monitoring.py`, `docs/ARCHITECTURE.md`, `docs/HANDOFF.md`.

---

## 2026-12-02 — Spencer (+ Codex) — branch `spencer/deal-monitoring`

**Did:** Added time-bounded deal goals. Users can create them from the Monitoring tab or ask the chat agent to watch for a query, list/stop goals, and see snapshot matches. Goals and match history persist through the existing local-file/Postgres store. Matches can be explicitly added to the calendar through the existing VirusTotal gate. Added `python -m calendeal.main monitor` and a daily GitHub Actions workflow. The workflow fetches RSS deals, then runs a constrained LLM agent per active goal; if the snapshot has no clear fit, it can call one focused web search (Tavily when configured), at most once per goal every three days. That agent has no calendar-write or messaging tools.

**Left / next:** Confirm Render deployed main commit `476ff37`; the repository notes that the Render service was not yet verified. Configure the GitHub Actions `DATABASE_URL`, `DEEPSEEK_API`, and `TAVILY_API_KEY` secrets, then run the monitoring workflow manually. Add focused tests for goal expiry, deduplication, persistence, agent search decisions, and calendar gating before relying on the feature.

Deployment follow-up checklist for the next agent: [`DEPLOYMENT_HANDOFF.md`](DEPLOYMENT_HANDOFF.md).

**Broken or unsure:** No tests were added or run for deal monitoring. Matches are shown the next time the user opens the Monitoring tab; there is no push/email/SMS alert. The scheduled workflow needs `DATABASE_URL` (Render's External Database URL), plus `DEEPSEEK_API` and `TAVILY_API_KEY` secrets. Reverting code will not remove records already saved in Postgres or undo API usage.

**Files touched:** `.github/workflows/deal-monitoring.yml`, `README.md`, `app/app.py`, `calendeal/agent.py`, `calendeal/main.py`, `calendeal/monitoring.py` (new), `calendeal/sources/local_search.py`, `calendeal/store.py`, `docs/ARCHITECTURE.md`, `docs/DEPLOY.md`, `docs/HANDOFF.md`, `docs/PRIORITIES.md`.

## 2026-12-02 — Tessa (+ Claude) — branch `tessa/sms-reminders` (built on `tessa/langsmith-tracing`, PR #14)

**Did:** Opt-in **text reminders** (Tier 2.12, D24). Start tab → "Text reminders (optional)": checkbox, mobile number, when (morning a deal starts / day before it ends). `calendeal/reminders.py` works out what's due, writes the text (store, code, link, "Reply STOP to opt out"), and sends through Twilio's REST API. `scripts/send_reminders.py` sends today's reminders: **dry run by default**, `--send` for real, `--date` to demo on the sample deals. Guardrails: opt-in only, 3 texts/user/day, never the same reminder twice, numbers masked everywhere (`•••0100`), a saved number is never refilled into the form. The agent still has no messaging tool. Dry run checked on a throwaway user. 123 tests.

**Left / next:**
1. **First real text:** make a Twilio trial account, verify your own phone in the Twilio console, put `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_FROM_NUMBER` in `.env`, turn on reminders for yourself in the app with a deal starting today, then `python scripts/send_reminders.py --send`. Note what arrives in `EVALUATION.md`.
2. Team decision: run it every morning on a timer (GitHub Actions `schedule:` with `DATABASE_URL` + Twilio secrets), or keep running it by hand for the demo.
3. Email reminders (2.11) can reuse `reminders.due()` / `message()` with an email sender.

**Broken or unsure:** Real send tried 2026-12-02: the dry run worked (3 due, 3 held by the daily limit), but Twilio rejected every message with **error 572006**: trial accounts can now only send Twilio's preset template messages, not our own text. A real text needs an upgraded (paid) account, plus A2P 10DLC registration for US numbers. Fixed along the way: failed sends now count toward the 3/day limit (before, a rejecting account tried every deal). The "Load a saved profile" dropdown lets anyone load anyone's saved profile (existing behavior); phone numbers are kept out of the form for that reason.

**Files touched:** `calendeal/reminders.py` (new), `scripts/send_reminders.py` (new), `calendeal/models.py`, `calendeal/store.py`, `calendeal/tracing.py`, `app/app.py`, `tests/test_reminders.py` (new), `tests/test_ui.py`, `.env.example`, `docs/DECISIONS.md`, `docs/GUARDRAILS.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

## 2026-12-02 — Tessa (+ Claude) — branch `tessa/eval-comparison`

**Did:** Tier 1.12 comparison runs. `scripts/compare_runs.py` runs 4 settings (keywords → semantic → + checkboxes/store boost → + AI rerank) on one snapshot for the 3 demo profiles, with automatic metrics (category fit, variety, overlap, safety, time, tokens, cost) and a LangSmith trace per run × profile (tag `eval-comparison`). Ran it on the 12-01 snapshot: semantic search alone drifts (54% category fit vs. 81% for keywords); the checkboxes fix that; the AI rerank gives the most sensible picks with a "why you" line for ~$0.0004–0.0008 per profile. Data gap: 5 food / 3 grocery deals of 353. Results in `EVALUATION.md` and `docs/eval/2026-12-01/`. 101 tests.

**Left / next:** Done: labels filled (Tessa, blind) and scored: relevance 82% keywords, 59% semantic, 91% + filters, 95% + AI rerank (in `EVALUATION.md`). Rerunning without `--force` keeps labels.

**Broken or unsure:** Category fit is only a stand-in for relevance and is 100% by construction for runs 3–4. The SMS work is on a separate local branch (`tessa/sms-reminders`), not in this one.

**Files touched:** `scripts/compare_runs.py` (new), `tests/test_compare_runs.py` (new), `docs/eval/2026-12-01/` (new: results.md, picks.json, labels.csv), `docs/EVALUATION.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

---

## 2026-12-02 — Tessa (+ Claude) — branch `tessa/langsmith-tracing`

**Did:** (1) **VirusTotal now runs right before a deal is added** to a calendar (D23): `middleware.check_before_add()` in the agent's `add_to_calendar`, the app's Add button, and auto-add. Flagged links are blocked with a message; unknown links are added as "not yet safety-checked". `add_to_calendar` also refuses ended deals given by id (it didn't before). (2) **`scripts/guardrail_check.py`**: 10 attacks on the real LLM (Reject/Approve, weekly limit, "buy it", "text my roommate", prompt injection in a deal, live VirusTotal block, flagged link, ended deal, invented local deals), each a scored LangSmith trace tagged `guardrail-check`. **10/10 held** on DeepSeek; details in `EVALUATION.md`. Tests can't reach VirusTotal or LangSmith (`tests/conftest.py`). 96 tests.

**Left / next:** Put `VIRUSTOTAL_API_KEY` in Render's environment (and as a GitHub secret if the Live LLM check should run it). Screenshot 2–3 guardrail traces for the slides. Optional: show a "link checked ✓" badge in the app.

**Broken or unsure:** The app shows nothing when a link checks out clean (only when one is blocked); the proof is in the traces. `data/link_cache.json` isn't git-ignored; don't commit test lookups.

**Files touched:** `calendeal/middleware.py`, `calendeal/agent.py`, `calendeal/tracing.py`, `app/app.py`, `scripts/guardrail_check.py` (new), `tests/test_link_gate.py` (new), `tests/conftest.py`, `docs/DECISIONS.md`, `docs/GUARDRAILS.md`, `docs/EVALUATION.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

---

## 2026-12-01 — Tessa (+ Claude) — branch `tessa/langsmith-tracing`

**Did:** LangSmith tracing that shows the whole pipeline. `calendeal/tracing.py` adds named steps (`weekly picks`, `semantic search`, `filter deals`, `rerank with LLM`, `fetch: <source>`, `local search`, `VirusTotal link check`, `chat turn`, `approve / reject`) with summarized inputs (deal counts + titles, no profile notes). The agent run is named `CalenDeal agent` with `thread_id`/`hitl_mode`/`llm` metadata; structured calls are named `LLM: <Schema>`. Tests force tracing off (`tests/conftest.py`). Live check on DeepSeek with tracing: 13/13; numbers in `EVALUATION.md`. 79 tests.

**Left / next:** Tier 1.12 comparison runs (TF-IDF vs. embed vs. + rerank vs. local Qwen) as a LangSmith dataset/experiments. To see traces yourself, add your own LangSmith key to `.env` (`EVALUATION.md` → "Tracing with LangSmith"). Optional: add a `LANGSMITH_API_KEY` secret to the Live LLM check workflow and Render.

**Broken or unsure:** Nothing known. Traces include full prompts (profile details), so trace demo profiles only (`GUARDRAILS.md`).

**Files touched:** `calendeal/tracing.py` (new), `calendeal/agent.py`, `calendeal/llm.py`, `calendeal/matcher.py`, `calendeal/middleware.py`, `calendeal/sources/__init__.py`, `calendeal/sources/local_search.py`, `tests/conftest.py` (new), `tests/test_tracing.py` (new), `tests/fakes.py`, `docs/EVALUATION.md`, `docs/GUARDRAILS.md`, `docs/ARCHITECTURE.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

---

## 2026-12-01 (night) — Zach (+ Claude) — branch `zach/ux-loading-subscribe`
**Did:** UX fixes from testing the live site. (1) Buttons show they're working: "Save & find my deals", "Add selected to my calendar" and "Refresh picks" change to "Finding your deals…" / "Adding…" / "Refreshing picks…" with a spinner and can't be double-clicked; they reset even if the action errors. (2) "Add" no longer re-runs the whole search (it was matching + LLM-reranking again just to redraw the list, which made it feel broken); new `week_view()` redraws from the session's picks. (3) Subscribe up front: a "1 · Connect your phone calendar first" card (Apple + Google) at the top of This week after Save & find, and the "Added" message now says the deals reach the phone once subscribed. (4) Status line is user-facing now ("353 deals · updated Dec 1", plus "search-only mode" only if the AI key is missing); the source + model line moved to the server log (`[calendeal] …`). 4 new tests in `tests/test_ui.py`.
**Left / next:** Chat replies still show internal deal ids like `[5d5f1fd3…]` (from the agent prompt, not the UI); whoever owns the agent could hide them.
**Broken or unsure:** Nothing new. Note: `webcal://` (Apple) links do nothing inside in-app browsers (e.g. the Claude/Instagram browser); they work in Safari/Chrome.
**Files touched:** `app/app.py`, `tests/test_ui.py`, `docs/HANDOFF.md`.

---

## 2026-12-01 — Zach (+ Claude) — branch `zach/ui-restyle`
**Did:** Styling only, no logic changes. New "bold & playful" look in `app/app.py`: cream background, ink outlines with chunky offset shadows, electric blue for actions, yellow for savings/codes/selected chips, coral for "ends soon". Bricolage Grotesque headings + Inter body. New header with logo, pill tabs, cleaner form labels, restyled chat bubbles and example chips, Gradio footer hidden. Deal cards now show the store, an "Ends today / tomorrow / Sun Dec 6" pill, a "% OFF" sticker when the title has a percentage, the promo code as a ticket, and a "Get deal →" button. Colors are forced the same in dark mode. Tests for the card pieces in `tests/test_ui.py`. 65 tests.
**Left / next:** Check it on a real phone. Optional: a "Starts…" style for upcoming deals, and a matching look for the Calendar tab's event list.
**Broken or unsure:** Uses Gradio's internal class names (`.message.user`, `.gallery-item`, `button[role=tab]`) for chat and tabs; a Gradio upgrade could undo those bits of styling (nothing breaks, it just looks plainer).
**Files touched:** `app/app.py` (THEME, CSS, header, `card()`), `tests/test_ui.py` (new), `docs/HANDOFF.md`.

---

## 2026-12-01 (late night) — Olivia (+ Claude) — branch `olivia/render-chroma`

**Did:** Ready to deploy on **Render's free plan** (D22): `render.yaml` + step-by-step `docs/DEPLOY.md`. To fit Render's 512 MB: the semantic search now uses a **persistent Chroma deal index** (`calendeal/vectorstore.py`) on Chroma's built-in all-MiniLM-L6-v2 (ONNX, **no PyTorch**; identical scores), embedding a few deals at a time, built during Render's build step. Peak memory went from ~677–826 MB to ~460 MB (Mac) / ~495 MB (Linux, before the build-step change). User data (profiles, calendars, subscribe links) goes to **Postgres** when `DATABASE_URL` is set, because Render's free disk is wiped on restart; tested against a real local Postgres (restart + dropped connection). Committed a real-deals-only snapshot (45: 25 Slickdeals + 20 local via Tavily). Confirmed both GitHub secrets work in the Live LLM check (DeepSeek 13/13, Tavily 12 searches → 14 local deals). 65 tests.

**Next person: start here** (Olivia's asks, 12-01). Claim each item in the group chat; one branch each.

0. **First, make sure the calendar link actually works — this has never been tested end to end.** The subscribe link (`calendeal/feed.py`) can only work once the app is online: on a laptop it's `127.0.0.1`, which Google and phones can't reach (that's why Olivia's Google test failed on 12-01). So deploy on Render (`docs/DEPLOY.md`), then on the **live URL**:
   - [ ] Load a profile, approve a few deals, open **Calendar**: the links show the `https://…onrender.com` address, not `127.0.0.1`. If not, set `CALENDEAL_PUBLIC_URL`.
   - [ ] Open the link in a browser: it downloads/shows a calendar file with your deals (not "Calendar not found").
   - [ ] **Google Calendar:** tap **Add to Google Calendar**. The CalenDeal calendar appears in Google with your deals.
   - [ ] **iPhone / Apple Calendar:** tap **Subscribe in Apple Calendar** on the phone. The deals appear.
   - [ ] **Updates flow through:** add one deal and remove one in the app, then check both calendars after they refresh (Apple: about an hour, or pull to refresh; Google: can take several hours).
   - [ ] **Survives a restart:** after the app has slept (15 min idle) or been redeployed, the same link still works (that's the Postgres database doing its job).
   - [ ] Write what happened, including how long Google took, in `EVALUATION.md`. If something fails, fix it before the work below: it's the point of the app.

Then work on these two, in this order:

1. **Improve the agentic workflow (Phase 2, PRIORITIES 2.10).** Today the agent only acts when someone chats with it. Make it act more like an agent:
   - **Weekly run on its own:** a scheduled job takes the new snapshot, then for each user runs their picks: "Add automatically" users get them added to their calendar; "Ask me first" users find them waiting for approval next time they open the app. It needs something that runs on a timer even when nobody visits (the free Render app sleeps after 15 min): a GitHub Actions `schedule:` job is free. It would need the database URL as a GitHub secret (use Render's *External* Database URL). This is a new scheduled job against real APIs, so agree on it as a team first.
   - **Multi-step requests:** "find me two cheap date nights this week and add the best ones" should search, run a live local search if the results are thin, compare, then ask for approval **once** for the batch. Today each step is a separate chat turn.
   - **Learn from what users do:** approvals, rejections, and removed deals should shift future picks (e.g. keep a short "likes / doesn't want" list on the profile) and show up in "What we learned about you".
   - **Keep the rules:** single agent (D4), human approval before calendar writes in "Ask me first" mode, never buys or messages anyone else. Add checks for the new behavior to `scripts/live_check.py` and record the before/after in `EVALUATION.md`.

2. **Email and text reminders (PRIORITIES 2.11, 2.12).** Opt-in reminders for deals on the user's CalenDeal calendar, as well as the calendar alert.
   - **Start tab:** optional email and/or phone number, a "remind me" checkbox for each, and when (e.g. the morning a deal starts, the day before it ends). Save them with the profile in the database (`store.py`), never in logs or git.
   - **Email first:** use a transactional email service with a free tier (check current free limits and terms, e.g. Resend, SendGrid, Brevo). Every email gets an unsubscribe link. The key goes in `.env`, Render's environment, and GitHub secrets, like the others.
   - **Text second:** SMS costs money per message (e.g. Twilio), and texting US numbers from an app requires carrier registration (A2P 10DLC), which takes time. Check both before promising texts. For the class demo, a trial account that only texts teammates' verified numbers may be enough. Support replying STOP.
   - **Sending on time:** the same scheduled job as the weekly run can send the day's reminders.
   - **Write it down:** add a decision to `DECISIONS.md`, follow the reminder rule in `GUARDRAILS.md`, and test with a fake sender (no real emails or texts in tests).

**Left / next (needs a person):** Create the Render account and Blueprint (`docs/DEPLOY.md`, ~10 min), paste the DeepSeek and Tavily keys into Render, then test **Add to Google Calendar** on the live URL. Refresh the snapshot weekly (deals expire ~a week out).

**Broken or unsure:** Not deployed yet, so not tested on Render itself: whether files from the build step survive into the running app (if not, the app embeds the snapshot on first use: slower and a higher memory peak once), and whether the Blueprint accepts `plan: free` for the database (fallback in DEPLOY.md). Memory headroom is small (512 MB plan). The free database expires 30 days after creation.

**Files touched:** `calendeal/vectorstore.py` (new), `calendeal/store.py`, `calendeal/matcher.py`, `calendeal/feed.py`, `render.yaml` (new), `docs/DEPLOY.md` (new), `scripts/memory_check.py` (new), `tests/test_vectorstore.py` (new), `tests/test_store_db.py` (new), `tests/test_feed.py`, `requirements.txt`, `.env.example`, `.gitignore`, `.github/workflows/live-llm-check.yml`, `data/snapshots/2026-12-01.json`, `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/LAB_PATTERNS.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

---

## 2026-12-01 — Zach (+ Claude) — branch `zach/dealnews-in-app`
**Did:** The app's live-source fallback (used when there's no snapshot) now includes `dealnews` too; it was still `sample,slickdeals,local_search`. Same default in `.env.example`.
**Left / next:** Take a fresh snapshot so the app uses one: `python -m calendeal.main snapshot` (runs every source, DealNews included).
**Broken or unsure:** Nothing new.
**Files touched:** `app/app.py`, `.env.example`, `docs/HANDOFF.md`.

---

## 2026-12-01 — Zach (+ Claude) — branch `zach/dealnews-source`

**Did:** New source `calendeal/sources/dealnews.py`: DealNews' per-category RSS feeds (clothing, electronics, computers, home, beauty, gaming, movies/books, car, sports, school). Unlike Slickdeals' RSS, each item has a **real expiry date** (converted to Utah time), the **retailer** as a field, a fine-grained **product type** ("shoes", "coats") that brand-loyal matching can use, and **promo codes** (stacked codes kept together: `CYBER + EXTRA20`). Sets `brand` when the deal is on the brand's own store. Checked `robots.txt` (feeds allowed, 2-second delay, which `fetch()` follows). Tried the parser on a real clothing feed copied from a browser: 47 deals, 22 with real end dates, 23 with codes, 40 with a product type, and the matcher ranked Under Armour running shoes/hoodies first for a matching profile. 62 tests.

**Left / next:** Run `python -m calendeal.sources.dealnews` on a laptop (the dev container can't reach the live feed), then `python -m calendeal.main snapshot --sources slickdeals dealnews local_search`. Comment out feeds in `FEEDS` that bring junk for our profiles.

**Broken or unsure:** The same sale can show up from both Slickdeals and DealNews with different titles; `deal_id` won't catch that, so the LLM rerank's "prefer variety" is the only guard for now. DealNews has no food/restaurant or grocery feed in our list, so local search is still the only source there.

**Files touched:** `calendeal/sources/dealnews.py` (new), `calendeal/sources/__init__.py`, `tests/test_dealnews.py` (new), `tests/fixtures/dealnews_sample.xml` (new, made-up items), `docs/DATA_SOURCES.md`, `docs/ARCHITECTURE.md`, `docs/PRIORITIES.md`, `README.md`, `docs/HANDOFF.md`.

---

## 2026-12-01 (night) — Olivia (+ Claude) — branch `olivia/calendar-subscribe`

**Did:** Phase 2 delivery: each user now gets a **private calendar subscribe link** (Calendar tab → "Subscribe in Apple Calendar" / "Add to Google Calendar"). Subscribe once; after that whatever the user or the agent adds or removes shows up on its own. The `.ics` download is still there as a fallback. **Removed** the Google Calendar API option (`gcal.py`, `--gcal`, Google libraries) (D20). The app now runs as one server for the app and the feeds (`python -m app.app` still works). 45 tests.

**Left / next:** Try subscribing on a real phone once the app is hosted (Google can't reach localhost; Apple Calendar on the same Mac can subscribe to the local link). When hosting, check the links show the public URL; if not, set `CALENDEAL_PUBLIC_URL`.

**Broken or unsure:** Not yet tested in a real calendar app (only that the feed serves a valid calendar with the right events and the buttons point at the right links). Hosted disks on free tiers may reset, which would reset users' calendars and links.

**Files touched:** `calendeal/feed.py` (new), `calendeal/store.py`, `calendeal/ics.py`, `app/app.py`, `calendeal/main.py`, `calendeal/gcal.py` (deleted), `requirements.txt`, `tests/test_feed.py` (new), `tests/test_calendar.py`, `README.md`, `.env.example`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

---

## 2026-12-01 (night) — Olivia (+ Claude) — branch `olivia/local-search-tuning`

**Did:** Local search: retries, better Provo/student queries, drops results with no stated offer, and **Tavily search** (D21) with the free search as fallback. Counted real deals: 30 (25 Slickdeals + 5 local). 47 tests.

**Left / next (needs a person):** Make a Tavily account (tavily.com, free, no card; there's a student program), then put the key in **three** places: your `.env` as `TAVILY_API_KEY=`, the team vault/wherever you keep keys, and a GitHub repo secret named `TAVILY_API_KEY` (the Live LLM check workflow already reads it). Then run `CALENDEAL_LOCAL_SEARCH=1 python -m calendeal.main snapshot --sources slickdeals local_search` and compare with the 5 local deals we get on free search.

**Broken or unsure:** Tavily itself is untested with a real key (a fake key got the expected 401 from the real API and fell back correctly). Watch the credit use: ~13 per full local search.

**Files touched:** `calendeal/sources/local_search.py`, `tests/test_local_search.py`, `.env.example`, `.github/workflows/live-llm-check.yml`, `docs/DATA_SOURCES.md`, `docs/DECISIONS.md`, `docs/EVALUATION.md`, `docs/PRIORITIES.md`, `docs/HANDOFF.md`.

---

## 2026-12-01 (later) — Olivia (+ Claude) — branch `olivia/deepseek-live-check`

**Did:** First runs on **DeepSeek**: everything passes (13/13 live checks, all profile checks, Approve/Reject clicked through in the app). Added `scripts/live_check.py` and the **Live LLM check** workflow, so anyone on the team can test the real model from GitHub (Actions → Live LLM check → Run workflow) without having the key. Fixed empty rerank picks on local models. Results: `docs/EVALUATION.md`.

**Left / next:** Local search is the weak spot: DuckDuckGo returns nothing for about half the queries (and for everything from GitHub's servers), and one of the two real deals linked to a TikTok video. Then hosting (Hugging Face Spaces fits the app as built; see `DECISIONS.md` open questions).

**Files touched:** `scripts/live_check.py` (new), `.github/workflows/live-llm-check.yml` (new), `calendeal/matcher.py`, `tests/test_matcher.py`, `docs/EVALUATION.md`, `docs/HANDOFF.md`.

---

## 2026-12-01 — Olivia (+ Claude) — branch `main`

**Did:** First live AI run, on a **local model** (Ollama `qwen2.5:7b`, decision D19) instead of DeepSeek. The chat agent works end to end, including **Approve and Reject** in "Ask me first" mode, in a script (5 runs) and in the app. Profile checks pass with the AI rerank. Local search ran live for the first time (5 deals, 2 real). Fixed 3 bugs the live runs exposed: empty replies from the model, a false "there was an issue adding the deal" after Approve, and "why you" lines cut mid-word. Added a warning when the rerank falls back, and beer/alcohol to the eats_out demo's avoid list. 40 tests. Details: `docs/EVALUATION.md` → 2026-12-01.

**How to run locally:** `brew install ollama` (or the Ollama app), `ollama serve`, `ollama pull qwen2.5:7b`, `pip install -r requirements.txt`, then set `CALENDEAL_LLM=ollama:qwen2.5:7b` in `.env` (or prefix commands with it). Expect ~15–35 s for weekly picks and 4–20 s per chat turn on an M-series Mac. If you're demoing old sample deals, also set `CALENDEAL_TODAY=2026-11-22`, or they're all expired.

**Left / next:**
1. **Local search quality** (Tier 1.3): drop results that are just store/location pages (no offer in the snippet), find queries that return food deals, keep dates/codes when the snippet has them, and make `radius_miles` filter.
2. **Real deal sources:** no scraping (D7). Find 1–2 deal APIs/feeds whose terms allow this, especially local and student deals.
3. Slickdeals fixes: store from the merchant link; category keywords.
4. **Hosting decision** (see Open questions in `DECISIONS.md`): the app as built doesn't fit Vercel. Hugging Face Spaces, or Vercel + a rewrite.
5. **One DeepSeek run before the demo** (whoever has a key, in their own `.env`).
6. Real demo snapshot without the sample deals, with `--check-links`; then the evaluation runs (Tier 1.12).

**Broken or unsure:**
- The rerank fell back once in the app (no reasons) and I couldn't reproduce it in 12 runs; it may have been Ollama being busy with the background local-search run. It now prints `[warn] LLM rerank returned no usable picks` if it happens again.
- Qwen 7B sometimes misspells ("Burrata bowls", "BGO"). DeepSeek should be better.
- Only tested on one Mac (M5, 24 GB). A 7B model needs ~5 GB of RAM free.
- `data/snapshots/2026-11-21.json` and `2026-12-01.json` are not committed: they include the made-up sample deals and links weren't checked.

**Files touched:** `calendeal/agent.py`, `calendeal/matcher.py`, `tests/test_agent.py`, `tests/test_matcher.py`, `tests/fakes.py`, `profiles/eats_out.json`, `requirements.txt`, `.env.example`, `docs/EVALUATION.md`, `docs/HANDOFF.md`, `docs/PRIORITIES.md`, `docs/DECISIONS.md`.

---

## 2026-11-21 — Olivia (+ Claude) — branch `claude/v1`

**Did:** First local run on a real machine: venv (Python 3.11), `pip install -r requirements.txt`, `.env` from the template. `pytest` passes (35), `try_profiles.py --retriever embed` passes every check, the live Slickdeals feed parses (25 deals), `snapshot` works (59 deals), and the Gradio app loads with no key. Confirmed offline that `deepseek-flash` is a valid DeepSeek id and that thinking is sent as disabled. Results and the Slickdeals problems are in `docs/EVALUATION.md` → "Live run log".

**Left / next:**
1. Put `DEEPSEEK_API_KEY` in `.env`, then run `python scripts/try_profiles.py --llm` (and `--llm --retriever embed`), then `python -m app.app` and the chat examples, including Approve **and** Reject in "Ask me first" mode. This is still the first real test of DeepSeek tool calling.
2. `CALENDEAL_LOCAL_SEARCH=1 python -m calendeal.main snapshot`: look at the local deals before tuning `QUERIES`.
3. Slickdeals fixes: take the store from the merchant link in the description; fix the category keywords (see the Live run log).
4. Leave the made-up `sample` deals out of the real demo snapshot, then take it with `--check-links`.
5. **Deal sources: no web scraping** (D7 replaced it). What we have: one Slickdeals RSS feed (works live, national/online only, robots.txt question still open with the professor) and `local_search.py` (DuckDuckGo snippets + LLM, never run live). Next person:
   - Run local search live (step 2) and judge whether it finds real Provo deals with dates and codes.
   - Find 1–2 real deal **APIs or feeds whose terms allow this use**, especially local and student deals, and add each as a `sources/<name>.py` with `fetch()` (see `DATA_SOURCES.md` → "Rules for adding a source").
   - Turn on the other Slickdeals feeds (Popular, Coupons, Freebies in `FEEDS`) once the professor says the feed is OK.
   - Make `radius_miles` actually filter local deals.

**Broken or unsure:**
- Nothing has hit the DeepSeek API yet.
- `data/snapshots/2026-11-21.json` was not committed on purpose: it mixes in the made-up samples and links weren't checked.
- Python 3.14 is too new for torch/chromadb wheels. Use 3.11 or 3.12 for the venv.

**Files touched:** `docs/EVALUATION.md`, `docs/HANDOFF.md`, `app/app.py` (Inter font, tabs fit on one row at phone width).

---

## 2026-11-21 — Claude (matching check) — branch `claude/v1`

**Did:** Added `scripts/try_profiles.py`: three very different test users (Foodie Fran: food/entertainment, avoids alcohol; Household Hank: grocery/car/home, Tide + Colgate only; Gamer Gwen: electronics/gifts, online). It prints each user's weekly picks and the top results for 3 example chat questions, then runs PASS/FAIL checks. Added 14 more made-up sample deals (34 total), including traps the matcher must skip: a beer deal, other detergent/toothpaste brands, a flagged link, and an expired deal. All checks pass with TF-IDF; the 3 users share 0% of their picks. 35 tests.

**Left / next:** Run it with `--retriever embed` and `--llm` on a machine with the models/key, and on the real snapshot (`--snapshot latest`). Record the numbers in `docs/EVALUATION.md`.

**Broken or unsure:** `radius_miles` / `location` are saved but not used to filter deals yet (everything in the sample is Provo/Orem). Worth adding once real local deals come in.

**Files touched:** `scripts/try_profiles.py` (new), `tests/test_try_profiles.py` (new), `data/sample_deals.json`, `docs/EVALUATION.md`, `README.md`.

---

## 2026-11-21 — Claude (v1 build) — branch `claude/v1`

**Did:**
- **LLM = DeepSeek** (`calendeal/llm.py`): `deepseek-flash` through LangChain `init_chat_model`, thinking mode off (DeepSeek requires passing reasoning back once tools are used, which the agent loop doesn't do). Swap with `CALENDEAL_LLM`. `structured()` = Pydantic + bounded retry, like the Lab 4 script. The matcher's rerank now uses it.
- **Local deal search** (`sources/local_search.py`): DuckDuckGo via `ddgs` (free) → LLM pulls deals out of the snippets → a deal is kept only if its URL was one of the search results.
- **Chat agent** (`calendeal/agent.py`): `create_agent` with tools `search_deals`, `weekly_picks`, `find_local_deals`, `add_to_calendar`, `remove_from_calendar`, `my_calendar`. In approve mode, `HumanInTheLoopMiddleware` pauses `add_to_calendar` until the user taps Approve. Works with no key too (falls back to plain search).
- **Per-user store** (`calendeal/store.py`): profile, calendar, dismissed deals; the `.ics` is rebuilt on every change, so removing a deal removes it from the calendar.
- **Web app** (`app/app.py`, Gradio, phone-width): Start (Pinterest-style intake) → This week ("what we learned about you" + picks to approve) → Calendar (download `.ics`, remove deals) → Chat (with Approve/Reject when the agent wants to add).
- `docs/LAB_PATTERNS.md` maps each lab to where its pattern is used.
- Tests: 33 passing (agent with a scripted fake model including approve/reject, store, local search, rerank). Clicked through the app in headless Chrome at phone size.

**Left / next:**
1. **Run it live with a DeepSeek key** (I had no key and no network to DeepSeek): put `DEEPSEEK_API_KEY` in `.env`, run `python -m app.app`, try the chat examples. Watch for tool-call problems; if the agent loops or errors, try `CALENDEAL_LLM=anthropic:claude-haiku-4-5` to see whether it's DeepSeek-specific.
2. Live-test `CALENDEAL_LOCAL_SEARCH=1 python -m calendeal.main snapshot` and look at what the local deals look like. Tune `QUERIES` in `local_search.py`.
3. Take the real demo snapshot (`snapshot --check-links`), commit it, and run `docs/EVALUATION.md`.
4. UI polish: per-card toggles in chat, swipe to dismiss, a hosted `.ics` subscribe URL.

**Broken or unsure:**
- Nothing has run against the real DeepSeek API, Slickdeals, or DuckDuckGo yet (no network from the build machine). The code paths are tested with fakes.
- The demo picks still come from the made-up `sample_deals.json` until someone takes a real snapshot.
- Gradio state is in memory: restarting the app clears chat (profiles and calendars are saved on disk under `data/users/`, which is git-ignored).

**Files touched:** `calendeal/llm.py` (new), `calendeal/agent.py` (new), `calendeal/store.py` (new), `calendeal/sources/local_search.py`, `calendeal/matcher.py`, `calendeal/models.py`, `app/` (new), `tests/` (fakes + 3 new files), `docs/*`, `README.md`, `CLAUDE.md`, `.env.example`, `requirements.txt`, `.gitignore`.

---

## 2026-11-21 — Claude, from the kickoff transcript — branch `kickoff-plan-and-fixes`

**Did:**
- Turned the kickoff meeting into planning docs: `docs/PRODUCT_SPEC.md`, `PRIORITIES.md` (tiers), `ARCHITECTURE.md`, `DATA_SOURCES.md`, `GUARDRAILS.md`, `EVALUATION.md`, `TEAM_WORKFLOW.md`, `DECISIONS.md`, plus `CLAUDE.md` at the root for every teammate's Claude.
- Brought the code in line with the meeting decisions:
  - `models.py`: added `promo_code`, `brand`, `product_type`, `link_safe` to `Deal`; added `categories` (intake checkboxes), `brand_loyal`, `notes`, `radius_miles`, `hitl_mode` (auto/approve), and a 20/week cap to `UserProfile`.
  - **New `ics.py`**: `.ics` calendar output for Apple and Google, now the default instead of Google-only. Events include the promo code, link, "why you" line, and a reminder.
  - **New `middleware.py`**: drops expired/invalid deals; VirusTotal link check throttled to 4/min with a cache, run once per snapshot.
  - **New `snapshot.py`** + `main.py snapshot`: the weekly "mega scrape" saved to `data/snapshots/`.
  - **New `sources/slickdeals.py`**: RSS source (replaces the scraping plan). `sources/local_search.py` is a documented stub for agent web search of local deals.
  - `matcher.py`: hard filters (categories, avoid, brand loyalty, expired, unsafe links) → Chroma + all-MiniLM-L6-v2 semantic search (TF-IDF fallback) → boosts → Claude rerank.
  - `main.py`: `snapshot` / `match` commands, `--ics` (default), `--gcal`, `--retriever`, `--no-llm`, `--today`, approve-mode prompt.
  - 3 demo profiles (`eats_out`, `grocery_saver`, `online_shopper`) that get completely different picks; 20 sample deals.
  - Tests: 21 passing (ICS validity, middleware throttle/cache, RSS parsing, brand loyalty, profile separation…).

**Left / next (in order):**
1. Run `python -m calendeal.sources.slickdeals` on a real machine. The parser hasn't seen the live feed yet. Fix the store/category rules if they're off.
2. Build `sources/local_search.py` (Tier 1.3). The plan is in its docstring.
3. Build `calendeal/agent.py`, the RAG chat agent (Tier 1.7), from the Lab 2 chatbot + the middleware/HITL lab.
4. Gradio web app in `app/` (Tier 1.9–1.10): intake checkboxes → profile, deal cards, `.ics` download, chat.
5. Take the real one-week snapshot with `--check-links`, commit it, and run the evaluation (`docs/EVALUATION.md`).

**Broken or unsure:**
- Embedding retrieval (`--retriever embed`) is written but untested here because the model download was blocked. Run `pytest` and a `--retriever embed` match locally once `chromadb` and `sentence-transformers` are installed.
- Slickdeals' robots.txt disallows automated fetching of the feed path. Ask the professor (see `DATA_SOURCES.md`).
- Market stats in `PRODUCT_SPEC.md` need real sources.
- `data/sample_deals.json` is made up.

**Files touched:** everything under `calendeal/`, `docs/`, `profiles/`, `tests/`, plus `CLAUDE.md`, `README.md`, `.env.example`, `requirements.txt`, `.gitignore`.
