# Deal monitoring: deployment handoff

For the next agent taking this feature through review and deployment. This file records the current
state and the remaining work; it does not mean the feature has been deployed.

## Current state

- Local branch: `spencer/deal-monitoring`, based on `fa3e8a8` (`main` at the time this work started).
- The branch has no configured upstream and the feature changes are currently uncommitted. Do not
  assume the GitHub workflow or Render service can see them yet.
- The Monitoring tab and chat tools can create, list, and stop saved goals. Goals and match history
  use the existing local-file/Postgres store.
- `python -m calendeal.main monitor` checks active goals. With `--agentic`, it runs a constrained
  per-goal LLM agent after retrieving snapshot matches. If the agent judges candidates inadequate,
  it can call one focused Tavily/local web search. The targeted search is limited to once per goal
  every three days. The agent has no calendar-write or messaging tools.
- `.github/workflows/deal-monitoring.yml` is configured for daily execution and manual dispatch.
  It fetches Slickdeals and DealNews RSS first, then invokes the agentic monitor command.
- The feature does not send push/email/SMS notifications. New results are saved and appear in the
  Monitoring tab when the user next opens it.
- No tests were added or run for this feature. `git diff --check` was clean.

## Finish code readiness before deployment

1. Review the current diff and preserve the user's changes. All feature files are listed in the
   newest entry in `docs/HANDOFF.md`.
2. Add focused tests for goal creation/expiry/stop, matching and de-duplication, both storage
   backends, the agent's decision to call (or skip) targeted search, and the safety gate before a
   user adds a matched deal to the calendar.
3. Run the full local suite with `pytest`. Also exercise `python -m app.app` with a local profile and
   goal. For a live targeted search, use a local `.env` with `DEEPSEEK_API_KEY` and `TAVILY_API_KEY`
   and run `python -m calendeal.main monitor --agentic --snapshot latest` against a goal that has
   no clear snapshot match. This can make paid/free-tier API calls; do not run it repeatedly.
4. Close the guardrail gap before exposing the flow: targeted results pass the existing source
   extraction checks and `clean()`, and calendar additions use `check_before_add()`. Unknown links
   are not live VirusTotal-checked when the monitor records or displays a match; the live check
   happens only when a user adds it. Decide whether to VirusTotal-check before surfacing a match or
   keep the current visible “not yet safety-checked” indication and verify the add-time block.
5. Update this handoff and `docs/HANDOFF.md` with test results and any unresolved issue.

## Merge and Render setup

1. Push `spencer/deal-monitoring` and open a PR into `main`. There is no general push/PR test
   workflow, so require the local test results in the PR review. The separate Live LLM check is
   manually dispatched (and also has an old branch-specific push trigger).
2. After review and merge, follow [`DEPLOY.md`](DEPLOY.md) to connect Render to the repository's
   `main` branch and apply the Blueprint in `render.yaml`. The repo handoff says this Render service
   has not yet been created or verified; confirm current account/service state before changing it.
3. Set Render service secrets `DEEPSEEK_API_KEY` and `TAVILY_API_KEY`. Set `VIRUSTOTAL_API_KEY` too
   if live link checks should run before calendar additions. Keep secrets out of git and logs.
4. In GitHub repository Actions secrets, set:
   - `DATABASE_URL`: Render's **External Database URL** (GitHub-hosted runners cannot use Render's
     internal URL).
   - `DEEPSEEK_API`: the DeepSeek key consumed by the scheduled workflow.
   - `TAVILY_API_KEY`: the Tavily key for targeted searches.
5. Manually run **Actions → Deal goal monitoring → Run workflow**. Confirm it connects to Postgres,
   fetches RSS deals, and either skips or calls targeted search based on a real saved goal. Confirm
   matches persist and render in the hosted Monitoring tab.
6. Verify the deployed app end to end: load/save a profile, create a monitoring goal, stop a goal,
   view a match, and add a safe test deal through the existing gate. Confirm an unsafe test URL is
   blocked by the add-time VirusTotal gate if the API key is configured. Do not use a real user's
   profile or calendar for guardrail tests.
7. Confirm the daily schedule is enabled on the default branch and that one scheduled run completes.
   Report that alerts are currently in-app only. Render's free Postgres expiry and service sleep
   caveats are documented in `DEPLOY.md`.

## Main implementation locations

- `calendeal/monitoring.py`: persistence orchestration, goal scan, and constrained agent tool.
- `calendeal/sources/local_search.py`: one-query targeted search plus existing extraction checks.
- `calendeal/store.py`: persistent `goals.json` record for file/Postgres backends.
- `calendeal/agent.py`: chat tools to create/list/stop goals.
- `app/app.py`: Monitoring UI and explicit add-to-calendar action.
- `calendeal/main.py`: `monitor` CLI command; `--agentic` enables autonomous targeted search.
- `.github/workflows/deal-monitoring.yml`: daily/manual hosted run.
- `docs/ARCHITECTURE.md`, `docs/DEPLOY.md`, `docs/HANDOFF.md`: current product and operations notes.
