# CalenDeal Agent

Finds the deals each student would actually use (on things they already buy) and puts them on a dedicated **CalenDeal** calendar that works in **Apple Calendar and Google Calendar**, with the promo code, link, and a reminder before each deal ends. Toggle the calendar off to hide every deal at once.

**New here, or starting a Claude session?** Read [`CLAUDE.md`](CLAUDE.md), then [`docs/HANDOFF.md`](docs/HANDOFF.md).

| Doc | What's in it |
|---|---|
| [`docs/PRODUCT_SPEC.md`](docs/PRODUCT_SPEC.md) | Problem, users, what v1 does, the demo |
| [`docs/PRIORITIES.md`](docs/PRIORITIES.md) | Tier 1 / 2 / 3 backlog with status |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Pipeline, modules, data model, stack |
| [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md) | RSS/APIs + local agent search, the snapshot workflow, scraping rules |
| [`docs/GUARDRAILS.md`](docs/GUARDRAILS.md) | VirusTotal middleware, expiry, HITL, privacy |
| [`docs/EVALUATION.md`](docs/EVALUATION.md) | The 3–4 comparison runs and the metrics |
| [`docs/TEAM_WORKFLOW.md`](docs/TEAM_WORKFLOW.md) | Claim → branch → handoff → push → tell the chat |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Decision log, open questions, ideas set aside |
| [`docs/QA_LOOP.md`](docs/QA_LOOP.md) | Playwright tests on phones + the `/qa-cycle` agent team (test → review → fix) |
| [`docs/LAB_PATTERNS.md`](docs/LAB_PATTERNS.md) | Which class lab each part of the code follows |
| [`docs/DEPLOYMENT_HANDOFF.md`](docs/DEPLOYMENT_HANDOFF.md) | Remaining review and deployment steps for deal monitoring |

## How it works

```mermaid
flowchart LR
    A["RSS / APIs<br/>(Slickdeals, DealNews)"] --> S
    B["Web search + LLM<br/>local Provo deals"] --> S
    C["Sample deals"] --> S
    S["Weekly snapshot"] --> M["Middleware<br/>expired · VirusTotal"]
    M --> R["Match<br/>filters → semantic search → DeepSeek rerank"]
    P["Profile<br/>intake checkboxes + notes"] --> R
    R --> H{"HITL mode"}
    H -- auto --> CAL[".ics calendar<br/>Apple + Google"]
    H -- approve --> T["User approves picks"] --> CAL
    M --> A["Chat agent<br/>search · add · remove"]
    A --> CAL
```

v1 is built (web app, chat agent, local search). Next steps are in `docs/HANDOFF.md`.

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # add DEEPSEEK_API_KEY (agent + rerank) and VIRUSTOTAL_API_KEY (link checks); both optional

# check the matching model: 3 test users, their picks, example searches, PASS/FAIL checks
python scripts/try_profiles.py

# the web app (open http://127.0.0.1:7860, use your browser's phone view for demos)
python -m app.app

# try it on the sample deals: print picks for each demo profile
python -m calendeal.main match --profile profiles/eats_out.json --sources sample --dry-run
python -m calendeal.main match --profile profiles/grocery_saver.json --sources sample --dry-run

# write a calendar file you can import into Apple/Google Calendar
python -m calendeal.main match --profile profiles/online_shopper.json --sources sample --yes --ics out/olivia.ics

# weekly "mega scrape" -> data/snapshots/<date>.json, then match against it
python -m calendeal.main snapshot --check-links
python -m calendeal.main match --profile profiles/eats_out.json --snapshot latest
```

If the sample deals have expired by the time you run this, add `--today 2026-11-22`.

The **Monitoring** tab lets you save a time-bounded goal, such as “watch for sushi for 7 days.”
Goals are checked when the app loads a profile and by the daily **Deal goal monitoring** GitHub
workflow after it is enabled on the deployed `main` branch. The workflow's agent can launch a focused
web search when the current deals do not fit the goal. Matches appear in the tab; add them to your
calendar from there. For a local check against a snapshot, run
`python -m calendeal.main monitor --snapshot latest`; add `--agentic` to let it launch a targeted
search when needed (requires the LLM/search keys).

### Getting deals onto your calendar

In the web app's **Calendar** tab, tap **Subscribe in Apple Calendar** or **Add to Google Calendar** once. That adds a private CalenDeal calendar feed, and from then on whatever the agent adds or removes shows up by itself (Google can take a few hours to refresh; Apple checks hourly). There's also a one-time `.ics` download. We dropped the old "write straight to Google Calendar" option (decision D20).

## Deploying

The app runs on Render's free plan: see [`docs/DEPLOY.md`](docs/DEPLOY.md) (one person sets it up once, about 10 minutes).

## Working together

Short version of [`docs/TEAM_WORKFLOW.md`](docs/TEAM_WORKFLOW.md): claim the task in the group chat, branch, run `pytest`, add a `docs/HANDOFF.md` entry, push, open a PR, and tell the chat.
