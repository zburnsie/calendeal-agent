# QA loop: how CalenDeal gets tested after every big change

**Short version:** after a PR or any major change, in Claude Code type **`/qa-cycle`** (optionally with the PR number). Claude becomes the orchestrator and runs a small team of agents:

```mermaid
flowchart LR
    T["qa-tester × 3–5<br/>(Playwright on iPhone, Pixel, desktop)"] --> R1["qa-reviewer<br/>triage: real? severity? fix now?"]
    R1 -- UX finding --> D["ux-designer<br/>exact copy / layout"]
    R1 -- bug --> E["qa-engineer<br/>test first, smallest fix"]
    D --> E
    E --> R2["qa-reviewer<br/>review the fix"]
    R2 -- CHANGES (≤3 rounds) --> E
    R2 -- PASS --> S["report in docs/qa/ + PR"]
    R1 -- needs a product call --> Q["questions for the team"]
```

We're the product managers: we say what we want, the agents test, design, build and review it. Humans still decide anything in "needs decision", review the PR, and merge.

## The pieces

| Piece | Where | What it does |
|---|---|---|
| Unit tests | `tests/` | Logic: matcher, feed, calendar file, store, agent tools. `pytest -q` |
| Browser tests | `tests/e2e/` | Real app in Chromium as **iPhone 15, Pixel 7 and Desktop Chrome**: sign-up, add/remove, monitoring, subscribe links per device, layout fits the screen. `pytest tests/e2e -q` |
| Test server | `tests/e2e/server.py` | Starts the app offline (no keys, temp data, fixed date). `python -m tests.e2e.server` |
| Agents | `.claude/agents/` | `qa-tester`, `qa-reviewer`, `ux-designer`, `qa-engineer` (each file is its job description) |
| Orchestrator | `.claude/skills/qa-cycle/SKILL.md` | The `/qa-cycle` steps |
| CI | `.github/workflows/tests.yml` | Unit + browser tests on every PR and push to main; failure screenshots/videos/traces as an artifact |
| Working files | `qa-results/` (ignored) | Findings, triage, design specs, screenshots during a cycle (not `test-results/`, which Playwright empties) |
| Reports | `docs/qa/` | One file per cycle: what was tested, findings, what got fixed, open questions |

## Setup (once)

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium
pytest -q --ignore=tests/e2e && pytest tests/e2e -q   # plain `pytest -q` runs both
```

Watch the browser tests run: `pytest tests/e2e --headed --slowmo 300`. Keep failure evidence: `pytest tests/e2e --screenshot=only-on-failure --video=retain-on-failure --tracing=retain-on-failure`, then `playwright show-trace test-results/<test>/trace.zip`.

## When to run it

- After finishing a Tier item, before opening the PR (or right after).
- After merging something that touches the UI, calendar links, monitoring, or the agent.
- Before a demo.

## Writing a browser test

Use the `page_on` fixture: it runs your test once per device and hands you `(device_name, page)` already on the app. Helpers in `tests/e2e/helpers.py` (`sign_up`, `add_first_picks`). Prefer roles and labels; the app has stable ids (`#picks`, `#pick-choices`, `#calendar-deals`, `#remove-choices`, `#monitor-matches`). Add an `elem_id` when you need a new hook. A browser test must fail when the feature breaks: assert on what the user sees and where links point, not just that an element exists.

## Why this shape (research notes, 2026-12)

- Claude Code subagents live as Markdown files in `.claude/agents/`, each with its own context and tool list, so testing, reviewing and fixing stay separate and the reviewer isn't grading its own work.
- Plain Playwright tests (not an MCP server) are what run in CI: cheap, deterministic, and they keep the regressions the agents found from coming back. Agents write throwaway Playwright scripts for exploring, and turn real bugs into tests in `tests/e2e/`.
- Device emulation matters for this app: phones have no hover and a coarse pointer, which is how the app shows phone-only calendar steps. Playwright's device profiles reproduce that.
- Google Calendar can't subscribe to a calendar URL from its phone apps at all (the Android app swallows `cid=` links; there's no "Add by URL" on mobile). That's why the subscribe card differs on phones; see `docs/DECISIONS.md` D25.
