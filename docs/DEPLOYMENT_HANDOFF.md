# Deal monitoring: deployment handoff

For the next agent taking this feature through production verification. The feature is merged to
`main`; this file records the remaining setup and validation. A merge does not prove that Render is
connected or deployed.

## Current state

- Feature commit: `6c561b7` on `spencer/deal-monitoring`.
- Merge commit: `476ff37` on `main`, including the newer commits that had reached `origin/main`.
- At the end of the merge, the local worktree was clean and `main` matched `origin/main`.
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

## Production verification

1. Confirm Render is connected to this repository's `main` branch and check whether the service
   deployed commit `476ff37`. The repo handoff previously said the Render service had not yet been
   created or verified; do not assume the merge triggered a deployment.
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

## Render and GitHub Actions setup

1. Follow [`DEPLOY.md`](DEPLOY.md) to connect Render to the repository's `main` branch and apply the
   Blueprint in `render.yaml` if the service is not already set up. Confirm account/service state
   before creating a duplicate service or database.
2. Set Render service secrets `DEEPSEEK_API_KEY` and `TAVILY_API_KEY`. Set `VIRUSTOTAL_API_KEY` too
   if live link checks should run before calendar additions. Keep secrets out of git and logs.
3. In GitHub repository Actions secrets, set:
   - `DATABASE_URL`: Render's **External Database URL** (GitHub-hosted runners cannot use Render's
     internal URL).
   - `DEEPSEEK_API`: the DeepSeek key consumed by the scheduled workflow.
   - `TAVILY_API_KEY`: the Tavily key for targeted searches.
4. Manually run **Actions → Deal goal monitoring → Run workflow**. Confirm it connects to Postgres,
   fetches RSS deals, and either skips or calls targeted search based on a real saved goal. Confirm
   matches persist and render in the hosted Monitoring tab.
5. Verify the deployed app end to end: load/save a profile, create a monitoring goal, stop a goal,
   view a match, and add a safe test deal through the existing gate. Confirm an unsafe test URL is
   blocked by the add-time VirusTotal gate if the API key is configured. Do not use a real user's
   profile or calendar for guardrail tests.
6. Confirm the daily schedule is enabled on the default branch and that one scheduled run completes.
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
