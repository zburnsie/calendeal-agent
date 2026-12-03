# Guardrails

> **Evidence that these trigger:** `scripts/guardrail_check.py` (10/10 pass) and LangSmith screenshots with explanations in [`EVALUATION.md` → Evidence: LangSmith screenshots](EVALUATION.md#evidence-langsmith-screenshots-dec-3-2026).

What keeps the agent from doing something bad, and how each guardrail maps to what we covered in class (middleware, human-in-the-loop).

## 1. Link safety middleware — Tier 1

Every deal URL is checked with the **VirusTotal** public API before it can reach a user.

- Free limits: **4 requests/minute, 500/day**. The public API is for non-commercial / academic use, which fits a class project.
- **When: right before a deal goes on a calendar** (D23): the chat agent's `add_to_calendar`, the app's Add button, and "Add automatically". That's the one action that changes anything, and it's usually 1–3 links, so it fits the free tier. Code: `calendeal/middleware.py` → `check_before_add()`, at most 4 new lookups per add.
- A flagged link (any engine says **malicious** or **suspicious**) is **blocked**, and the user/agent is told why. A link VirusTotal hasn't seen yet is added but stays `link_safe = None`, and the calendar event says "(link not known to VirusTotal yet; it wasn't flagged)"; the Calendar tab shows the same note. A failed lookup (quota, network) never blocks the user. Suggestions (search results, This week picks) carry no link note: they haven't been checked *by design*, since the check happens at add time, and a note on every deal just made the chat repeat "not safety-checked" (Dec 3).
- Also optional for a whole snapshot: `python -m calendeal.main snapshot --check-links` → `check_links()` (slow: ~90 min for ~350 links).
- Verdicts are cached in `data/link_cache.json`, so a URL is never checked twice. `add_to_calendar` also refuses deals that have **ended**, even if given the id directly.
- Key: `VIRUSTOTAL_API_KEY` in `.env`. Without a key nothing is looked up and links stay unverified.
- **Proof it works:** `python scripts/guardrail_check.py` (see `EVALUATION.md` → "Guardrail check").

## 2. Expired and fake deals — Tier 1

- Drop any deal whose `end` date has passed (`filter_expired()`).
- Drop deals with no title or store.
- Optional rule: be wary of deals that look too good ("90%+ off electronics"). Could be an LLM check later.

## 3. Human in the loop — Tier 2

- `UserProfile.hitl_mode`:
  - `auto`: deals go straight onto the CalenDeal calendar.
  - `approve`: the agent proposes, and the user taps to approve or reject each one first.
- For the chat agent, wrap the `add_to_calendar` tool in LangChain's `HumanInTheLoopMiddleware` (same pattern as `middlewareHITLMAS.py` from the lab), with `allowed_decisions: approve / edit / reject`, when the user's mode is `approve`.
- The agent also **never reads** the user's own calendar (D27): to plan in-person deals it only uses the free days/times the user picked on the Start tab. A time the agent picks must be inside the deal's dates and the days/hours the deal runs, not in the past, 6 am–10 pm (`scheduling.fits`); otherwise the first free slot is used and the agent is told why.
- The agent writes **only to its own CalenDeal calendar**, never to the user's main calendar. Turning that calendar off hides every deal, and removing it undoes everything. That keeps a wrong autonomous action cheap and reversible, which scores well on the matrix's "cost of autonomous error" row.
- A deal the user removed never comes back **on its own** (weekly picks, auto-add). It only comes back when the user picks it themselves: an Add button, or asking in chat (approved first in "Ask me first" mode, and link-checked like any add). `store.add(..., bring_back=True)`.

## 4. Limits

- `max_deals_per_week` caps calendar events (user-selectable, default 8, hard max 20).
- The agent never buys anything, never enters payment info, and never sends messages as the user.
- Reminders (email/text, Tier 2.11–2.12) are messages **to** the user **from CalenDeal**, about deals already on their CalenDeal calendar. Only with their opt-in, to the address/number they gave, with a one-tap way to stop (unsubscribe link, STOP). Never to anyone else. Their email/phone are personal data: store them in the database only, never log them, never commit them.
  - Text reminders as built (D24, `calendeal/reminders.py`): opt-in checkbox + the user's own number; at most 3 texts per user per day; each reminder sent once; only deals on their own calendar that haven't ended; every text ends "Reply STOP to opt out" (Twilio handles STOP). Numbers are masked (`•••0100`) in all output and traces, and a saved number is never put back in the Start form. Sending is a separate script, **not an agent tool**, so the agent still can't message anyone.

## 5. Privacy

- Store only what the profile needs: interests, city or ZIP, and radius. No exact address, and no email unless the user turns on reminders.
- If the agent gets its own inbox to collect promo emails (Tier 2), use a **project-only email address**, never a user's real inbox.
- Never commit `.env`, `credentials.json`, or `token.json` (already in `.gitignore`).
- User data is never served as static files: the app mounts Gradio with no `allowed_paths`, and the one-time .ics download is a per-user temp copy outside `data/users/` (a keyed-hash folder name, no user name) (`tests/test_file_exposure.py`).
- The Start tab's "Load a demo profile" dropdown lists only the demo profiles in `profiles/`, never students' saved profiles, and loads nothing else (QA onboarding-picks-7). **Still open:** a typed name is the only login, so anyone who types another student's exact name can open her calendar, private subscribe link and goals. Until the team decides (see *Open questions* in `docs/DECISIONS.md`), don't invite real classmates to save profiles on the hosted app.
- **LangSmith traces leave the machine.** When `LANGSMITH_TRACING=true`, the model calls are sent to LangSmith with their full prompts and chat messages, which include profile details. Trace demo profiles only, not real users. Our own pipeline labels (`calendeal/tracing.py`) send summaries: deal counts and titles, profile name/categories/settings. Tests always run with tracing off (`tests/conftest.py`).

## 6. Scraping ethics

See `docs/DATA_SOURCES.md`: APIs and RSS first, check `robots.txt`/terms before scraping anything, use public pages only, and cache results.
