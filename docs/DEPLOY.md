# Deploying CalenDeal on Render (free)

Why Render: free, runs our Python app as is, gives it a public `https://` address (needed for the
calendar subscribe links: Google and phones fetch the calendar from the internet, not from a laptop).
Decision D22 in `DECISIONS.md`.

## What's in the repo for this

| File | What it does |
|---|---|
| `render.yaml` | Render "Blueprint": one free web service + one free Postgres database |
| `calendeal/vectorstore.py` | Chroma deal index on the built-in all-MiniLM-L6-v2 (no PyTorch). The build step embeds the snapshot ahead of time |
| `calendeal/store.py` | Saves users in Postgres when `DATABASE_URL` is set (Render's free disk is wiped on restart) |
| `data/snapshots/2026-12-01.json` | The deals the server starts with: 353 real deals (25 Slickdeals + 307 DealNews + 21 local via Tavily), no made-up samples |
| `scripts/memory_check.py` | Checks the app fits in the free plan's 512 MB (also runs in the Live LLM check workflow) |

## One-time setup (one person, about 10 minutes)

1. Sign up at [render.com](https://render.com) with GitHub.
2. Give Render access to `zburnsie/calendeal-agent`. If you're not the repo owner, the owner may need to approve Render's GitHub app for this repo.
3. In Render: **New → Blueprint**, pick the repo and the `main` branch. Render reads `render.yaml` and shows a web service `calendeal` and a database `calendeal-db`.
4. It asks for the two secrets. Paste the same values as in your `.env` (they're also GitHub secrets, but Render can't read GitHub secrets):
   - `DEEPSEEK_API_KEY`
   - `TAVILY_API_KEY`
5. **Apply.** The first build takes a few minutes (installs packages, downloads the ~80 MB embedding model, embeds the snapshot).
6. Open the URL Render gives you (`https://calendeal-….onrender.com`). Pick a demo profile, then **Calendar → Add to Google Calendar**. Google should now be able to fetch it.

### Enable daily deal goal monitoring

The `Deal goal monitoring` GitHub Actions workflow checks active goals once a day. Its constrained
agent can decide to run a focused Tavily web search when the current RSS deals do not contain a clear
match. Add a repository
Actions secret named `DATABASE_URL` containing the Render **External Database URL** so the workflow
can read and update the same user records as the app. The workflow also uses `DEEPSEEK_API` and
`TAVILY_API_KEY` for local deal search; those are already used by the Live LLM check. Run it once
from **Actions → Deal goal monitoring → Run workflow** to confirm the secrets are configured. After
the workflow is merged to the default branch, the daily schedule starts. It records matches for the
next visit to the app's Monitoring tab; it does not send a push, email, or SMS alert.

**"Search for new deals now" button (optional).** The Monitoring tab can start the same workflow on demand
(`calendeal/monitor_dispatch.py`). To turn it on:

1. GitHub → your avatar → **Settings → Developer settings → Personal access tokens → Fine-grained tokens →
   Generate new token**. Resource owner: `zburnsie`; **Only select repositories** → `zburnsie/calendeal-agent`;
   Repository permissions → **Actions: Read and write** (nothing else). Pick an expiry after the class ends.
2. Render → `calendeal` → **Environment** → add `GITHUB_ACTIONS_TOKEN` = that token, save, redeploy.
   It is read only on the server, never sent to the browser.

The button only shows when that variable is set. Each run scans every user's active goals and can use
Tavily/DeepSeek quota, so the app starts at most one run every 30 minutes for the whole app
(`CALENDEAL_MONITOR_COOLDOWN_MINUTES`), and never while a run is already queued or running. The last
start time is saved in the database, so restarts don't reset the cooldown.

If Render refuses `plan: free` for the database in the Blueprint: create a free Postgres by hand (**New → Postgres → Free**), copy its **Internal Database URL**, and set it as `DATABASE_URL` on the web service.

## Things to know

- **It sleeps.** After 15 minutes with no visitors the app spins down; the next visit takes about a minute. Open it a couple of minutes before a demo. A calendar refresh from Google also wakes it (Google may retry later if it's slow).
- **The free database expires 30 days after it's created**, then is deleted after a 14-day grace period, with no backups. Fine for the class; note the date. After that, users and subscribe links are gone.
- **Memory:** the free plan has 512 MB. We measured ~460–495 MB peak with one user (search + one chat turn). If it crashes with "out of memory" under load, the cheapest fix is a paid instance.
- **Refreshing deals:** the server uses the newest file in `data/snapshots/`. To refresh: run `CALENDEAL_LOCAL_SEARCH=1 python -m calendeal.main snapshot --sources slickdeals dealnews local_search` locally, commit the new snapshot, merge to `main`. Render redeploys on its own. Deals expire about a week after the snapshot, so do this weekly.
- **Where the app thinks it lives:** the subscribe links use Render's public URL automatically. If they show the wrong address, set `CALENDEAL_PUBLIC_URL` on the service.
- **Never commit keys.** They live in `.env` locally, GitHub secrets for the workflow, and Render's environment for the server.
