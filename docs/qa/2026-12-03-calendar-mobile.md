# QA cycle 2026-12-02/03: Google Calendar on phones + Spencer's deal monitoring

First run of `/qa-cycle` (`docs/QA_LOOP.md`). Orchestrator: Olivia's Claude session. Branch `olivia/google-calendar-mobile` (stacked on Tessa's PR #18, `tessa/google-empty-feed`).

## What was tested

| Focus | Devices | Tester found |
|---|---|---|
| Calendar linking (subscribe links, copy/email, per-deal Google adds, feed) | iPhone 15, Pixel 7, Desktop Chrome | 6 |
| Sign-up → This week → add/remove, demo profiles, search-only chat, auto mode | iPhone 15, Desktop Chrome | 10 |
| Deal monitoring (Spencer's direct push to main: `monitoring.py`, Monitoring tab, agent tools, `monitor` CLI, cron workflow) | iPhone 15, Desktop Chrome, CLI | 10 |
| Layout & accessibility (every tab, dark mode, keyboard, tap targets) | iPhone 15, Pixel 7, 375px phone, Desktop Chrome | 5 |

Before the cycle, building the Playwright suite itself caught two phone bugs from the monitoring merge: the 5th tab made the page 488px wide on a 393px iPhone, and Calendar/Monitoring/Chat were hidden behind Gradio's "⋯" menu.

**Result:** 31 findings + 1 found in review = 32. 17 fixed now, each with a test that fails without the fix and a reviewer PASS (most needed 2–4 review rounds). 4 need a team decision, 8 low ones deferred, 1 rejected, 2 duplicates. Unit tests 135 → 195, browser tests 0 → 53 (each runs on iPhone 15, Pixel 7 and Desktop).

## Fixed (reviewer PASS)

| id | sev | What was wrong | Fix |
|---|---|---|---|
| onboarding-picks-7 | **high** | Start dropdown listed every saved student; picking one + Save showed her calendar, private subscribe link and goals, and let you remove her deals | Dropdown lists only the 3 demo profiles; nothing else loads |
| onboarding-picks-7c | **high** (found by the reviewer) | Gradio served all of `data/` as files: anyone who knew a name could download `data/users/<name>/profile.json` (phone number), `feed_token` and the calendar | No `allowed_paths`; the .ics download is one per-user temp copy under an unguessable folder; Gradio cache cleared daily. Probed 180 path variants: all 403/404 |
| monitoring-1 | **high** | Every Monitoring tab open re-checked goals and kept adding "new" matches from the same deals (past the cap of 8) | Each goal remembers what it has seen; opening the tab is read-only; checks run on save, the button, the agent and the cron job |
| monitoring-2 | **high** | One goal with a bad/missing `expires_on` crashed the whole daily run for every user | Bad rows skipped with a warning; one user's failure doesn't stop the others; clean CLI errors |
| onboarding-picks-1 | **high** | After an error (empty name, bad phone) "Save & find my deals" stayed disabled until reload, losing the form | Save, Add and Refresh buttons always reset |
| monitoring-7 | med | Scoring wrote each student's scores and "Why you" reasons onto the shared deal list, so concurrent students saw each other's | Matcher returns copies; agent keeps its own scored picks |
| monitoring-5 | med | Without an AI key, goal "a TV" matched a TV tray; "the" was accepted as a goal | All meaningful words must match (deal words like sale/cheap/near ignored); empty goals rejected |
| monitoring-3 | med | Adding matches silently dropped ones over the limit; the result note was off-screen on phones | Note counts added / already on calendar / skipped for the limit, right under the button (This week too) |
| onboarding-picks-3 | med | Search-only chat answered "add the pizza deal" with unrelated deals and raw ids | Says what chat can't do and where to go instead; no ids; search-style example chips |
| onboarding-picks-6 | med | A name with nothing else saved, said "Categories: all", then found 0 deals | Asks for at least one thing (category, interest, store, brand, note) |
| calendar-linking-1 | med | "Copy my calendar link" did nothing when the browser blocks the clipboard | Shows "Couldn't copy" with the link selected in a box |
| calendar-linking-2 | med | Phone Google steps never said to send yourself the link first; long raw URL | Numbered steps in order: send link → Settings › Add calendar › From URL → paste |
| calendar-linking-3 | med | Android users saw "Apple Calendar" as the main button | Apple button says "iPhone · Mac"; same-size "Google Calendar" toggle under it |
| layout-a11y-1, -2 | med | Status line overlapped the tab pills; "Chat" wrapped to its own row | All 5 tabs on one row at 360–412px; status line clear |
| layout-a11y-3 | med | Tabs, "Get deal", chips under 44px tall | 44px tap targets on phones |
| onboarding-picks-4 | med | This week checklist repeated the cards with a different date and the hint below the button | Checklist reads like the cards, hint above it, "Add checked deals to my calendar" |
| onboarding-picks-5 | med | The "Connect your calendar" card filled the first phone screen | Google steps folded into a "Google Calendar" toggle; card is under half the screen |

Also fixed while building the tests: the "Â·" mojibake in Monitoring goal headers, the flaky monitoring browser test (typed before Gradio wired the box), and unit/browser tests sharing `data/chroma`.

## Needs a team decision

1. **Names are the only login (onboarding-picks-7b, high).** Typing another student's exact name on Start still opens her calendar, link and goals and overwrites her profile. Options: (a) a per-user return link or PIN, (b) refuse an existing name from a new browser, (c) accept it for the class demo and say so in GUARDRAILS. Until decided, don't invite real classmates to save profiles on the hosted app.
2. **Turn on the daily deal-monitoring cron (monitoring-9)?** `.github/workflows/deal-monitoring.yml` needs a `DATABASE_URL` repo secret (the production Postgres), has no failure alert, and matches only appear in the tab (nobody is notified). Who adds the secret and does the first run?
3. **Monitoring tab layout (monitoring-4).** Long page on phones; checkbox per card and collapsing stopped goals: before or after the demo?
4. **goals.json is rewritten whole with no locking (monitoring-8).** Only matters once the cron runs alongside the web app.
5. **`max_deals_per_week` caps the whole calendar, not each week.** Rename it, or count per week?

## Deferred (low)

Placeholder contrast and focus rings (layout-a11y-4), empty checkbox boxes (layout-a11y-5), goal window one day longer than chosen and ISO dates (monitoring-6), goals hidden after a reload until the profile is reloaded (monitoring-10), stale "Added" note after a remove (onboarding-picks-8), pick relevance for unmatched interests (onboarding-picks-9), "Notes for the agent" wording (onboarding-picks-10), promo code twice in Google event titles (calendar-linking-4). Rejected: iPad emulation (calendar-linking-6, likely an emulator artifact).

## Lessons for the next cycle

- Working files go in `qa-results/`, not `test-results/` (pytest-playwright empties that folder each run). Fixed in the skill.
- Give each engineer its own git worktree and merge only after PASS; the reviewer's trial merge with exact conflict resolutions made the final merges mechanical.
- Reviewers caught real regressions in the first fixes (a score cut-off that hid exact hits, a category check that blocked valid profiles, a temp-folder leak) and found the worst bug of the cycle (7c). Don't skip the re-review.
