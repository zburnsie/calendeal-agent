---
name: qa-cycle
description: Run CalenDeal's QA cycle after a PR or any major change - a team of agents tests the app on phones and desktop with Playwright, a reviewer triages, a designer specs UX fixes, engineers ship fixes with tests, and the reviewer re-reviews until everything passes. Use when someone says "run the QA cycle", "/qa-cycle", "test everything", "QA this PR", or after finishing a Tier item before opening or merging a PR.
---

# QA cycle (test → triage → design → fix → re-review)

You are the **orchestrator**. You don't test or fix things yourself; you brief the agents in `.claude/agents/`, pass results between them, and decide when the cycle is done. Full background: `docs/QA_LOOP.md`.

Argument (optional): what changed, e.g. a PR number or "the monitoring tab". With a PR number, read it with `gh pr view <n> --json title,body,files` and `gh pr diff <n>`.

## 0. Setup (once per machine)
`.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m playwright install chromium`. Then make sure the baseline is green: `.venv/bin/python -m pytest -q` and `.venv/bin/python -m pytest tests/e2e -q`. If the baseline fails, stop and report: that's the first finding.

Work on a branch: `git checkout -b <name>/qa-<yyyy-mm-dd>` from the branch under test (never on `main`).

Working files for the whole cycle (findings, triage, design specs, screenshots) go in `qa-results/` (git-ignored). Never put them in `test-results/`: pytest-playwright empties that folder on every run.

## 1. Test (qa-tester agents, in parallel)
Pick 3 to 5 focus areas: always the areas the change touched, plus the core flow. Default set:
1. `calendar-linking`: subscribe links and per-deal adds on iPhone 15, Pixel 7, Desktop (Apple + Google + feed validity).
2. `onboarding-picks`: Start → This week → add/remove, on iPhone 15 and Desktop.
3. `monitoring`: deal goals create/check/stop/add matches.
4. `layout-a11y`: every tab at 375px and desktop: sideways scroll, overlaps, tap target size, contrast, labels.
5. `changed-area`: whatever the PR changed, from its diff.

Launch one `qa-tester` per focus in the same message (Agent tool, `subagent_type: "qa-tester"`), each with its focus, devices, and its **own port** (7871, 7872, ...). Tell each one what changed.

## 2. Triage (qa-reviewer, mode 1)
Give the reviewer all findings files (`qa-results/*/findings.json`). It returns `qa-results/triage.json`. Anything `needs_decision` goes in the report for the team, not into code.

## 3. Design (ux-designer, only for accepted findings with needs_design)
One designer agent can take several findings. Its specs land in `qa-results/design/`.

## 4. Fix (qa-engineer agents)
Give each engineer its own git worktree (`git worktree add -b <name>/qa-<area> ../<repo>-wt-<area> HEAD`) so parallel engineers never share a working tree; they can use the main checkout's `.venv` by absolute path. Merge each branch into the cycle branch only after the reviewer's PASS, then run both suites on the merged result.
Group accepted `fix_now` findings so that **no two engineers touch the same file at the same time** (most UI fixes live in `app/app.py`, so usually: one engineer for `app/app.py`, others for `calendeal/*`). Give each engineer: finding ids, the full findings, the reviewer's `acceptance`, the designer spec if any, and the branch. Engineers commit; they don't push.

## 5. Re-review (qa-reviewer, mode 2) and loop
Send the reviewer the finding ids and `git diff <start-commit>...HEAD`. For every `CHANGES`, send the `must_fix` list back to an engineer, then re-review. **Stop after 3 rounds** for a finding and move it to "left open" in the report. The cycle is done when every fix_now finding is PASS or left open, and both suites are green.

Optional last step for big changes: one more `qa-tester` pass on the changed areas to catch regressions from the fixes.

## 6. Report and ship
1. Write `docs/qa/<yyyy-mm-dd>-<topic>.md`: what was tested (areas × devices), a table of findings (id, kind, severity, verdict, fixed in commit / left open / needs decision), and the team questions. Keep screenshots out of git (they're in `qa-results/`, which is ignored); describe them instead.
2. Add the `docs/HANDOFF.md` entry (CLAUDE.md template) pointing to the report.
3. Push the branch and open a PR whose body links the report and lists the needs-decision questions. Remind the teammate to post in the group chat.

## Guardrails for every agent
- Offline only: the test server has no API keys, no database, temp user data. Never use `.env` values, the hosted app's database, real calendars, or the paid live workflows.
- No real people's data in fixtures or reports.
- Agents don't push, merge, or touch `main`. One orchestrator, a handful of agents: keep it to at most 5 testers and 3 engineers per cycle.
