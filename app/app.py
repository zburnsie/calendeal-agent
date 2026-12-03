"""CalenDeal v1 web app (Gradio, mobile-first). Run from the repo root:

    python -m app.app            # then open http://127.0.0.1:7860 (use your browser's phone view for the demo)

Tabs:
  1. Start      Pinterest-style intake: tap categories, add details, choose auto vs. approve
  2. This week  "What we learned about you" + this week's picks as cards; tap to approve
  3. Calendar   what's on your CalenDeal calendar, remove a deal, download the .ics
  4. Chat       ask the agent ("cheap pizza tonight?"), approve calendar adds right in the chat

Deals come from the latest snapshot in data/snapshots/ if there is one, otherwise the sources
(sample deals + Slickdeals RSS; local web search if CALENDEAL_LOCAL_SEARCH=1).
Set CALENDEAL_TODAY=2026-11-22 to demo an old snapshot as if it were that day.
"""
from __future__ import annotations

import html
import os
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import gradio as gr  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from calendeal import feed, llm, matcher, monitor_dispatch, monitoring, reminders, scheduling, store  # noqa: E402
from calendeal.agent import CalenDealAgent  # noqa: E402
from calendeal.middleware import check_before_add  # noqa: E402
from calendeal.models import CATEGORIES, MAX_DEALS_CAP, Deal, UserProfile  # noqa: E402

load_dotenv(ROOT / ".env")

CATEGORY_LABELS = {
    "food": "🍕 Food & restaurants", "grocery": "🛒 Groceries & household", "clothing": "👕 Clothing",
    "electronics": "🎧 Electronics", "entertainment": "🎬 Movies & fun", "car": "🚗 Car care & gas",
    "home": "🏠 Home", "health & beauty": "🪥 Health & beauty", "gifts": "🎁 Gifts", "shopping": "🛍️ General / online",
}
LABEL_TO_CAT = {v: k for k, v in CATEGORY_LABELS.items()}
DEMO_PROFILES = {p.stem: p for p in sorted((ROOT / "profiles").glob("*.json"))}
# The Start dropdown offers only these demo profiles, never students' saved profiles (QA onboarding-picks-7).
# "example" is the CLI's default profile, not a useful demo.
START_DEMOS = {stem: f"Demo: {stem.replace('_', ' ').capitalize()}" for stem in DEMO_PROFILES if stem != "example"}

# ---------- look & feel (styling only) ----------
# Bold & playful: cream paper, ink outlines with a chunky offset shadow, electric blue for actions,
# sunny yellow for savings and promo codes, coral for "ends soon". Bricolage Grotesque for headings,
# Inter for everything else. The same colors are forced in dark mode so the app looks the same on every phone.
INK, PAPER, BLUE, SKY, SUN, CORAL = "#17182B", "#FFF8EC", "#3D5AFE", "#E3E9FF", "#FFD23F", "#FF6B5B"


def _theme() -> gr.themes.Base:
    t = gr.themes.Base(
        primary_hue=gr.themes.colors.blue, neutral_hue=gr.themes.colors.slate,
        radius_size=gr.themes.sizes.radius_lg,
        font=[gr.themes.GoogleFont("Inter"), "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        font_mono=[gr.themes.GoogleFont("IBM Plex Mono"), "ui-monospace", "Menlo", "monospace"],
    )
    look = dict(
        body_background_fill=PAPER, body_text_color=INK, background_fill_primary="#FFFFFF",
        background_fill_secondary=PAPER, border_color_primary=INK, color_accent=BLUE, color_accent_soft=SKY,
        block_background_fill="#FFFFFF", block_border_color=INK, block_border_width="2px", block_radius="18px",
        block_shadow=f"3px 3px 0 {INK}", block_label_background_fill="transparent", block_label_text_color=INK,
        block_label_text_weight="700", block_label_border_width="0px", block_label_shadow="none", block_title_text_color=INK, block_title_text_weight="700",
        input_background_fill="#FFFFFF", input_border_color=INK, input_border_width="2px",
        input_border_color_focus=BLUE, input_shadow="none", input_shadow_focus=f"0 0 0 3px {SKY}",
        checkbox_label_background_fill="#FFFFFF", checkbox_label_background_fill_hover=SKY,
        checkbox_label_background_fill_selected=SUN, checkbox_label_border_color=INK,
        checkbox_label_border_color_selected=INK, checkbox_label_border_width="2px",
        checkbox_label_text_color=INK, checkbox_label_text_color_selected=INK, checkbox_label_text_weight="600",
        checkbox_background_color_selected=INK, checkbox_border_color_selected=INK,
        button_primary_background_fill=BLUE, button_primary_background_fill_hover="#2F49E0",
        button_primary_text_color="#FFFFFF", button_primary_border_color=INK, button_primary_shadow=f"3px 3px 0 {INK}",
        button_secondary_background_fill="#FFFFFF", button_secondary_background_fill_hover=SKY,
        button_secondary_text_color=INK, button_secondary_border_color=INK, button_secondary_shadow=f"3px 3px 0 {INK}",
        button_border_width="2px", button_large_text_weight="800", slider_color=BLUE, loader_color=BLUE,
        link_text_color=BLUE, link_text_color_visited=BLUE,
    )
    # same values in dark mode (Gradio follows the phone's dark setting otherwise)
    t.set(**look, **{f"{k}_dark": v for k, v in look.items() if hasattr(t, f"{k}_dark")})
    return t


THEME = _theme()

# Colors come from the constants above; the rest is plain CSS (no Python formatting, so % is safe to use).
CSS_VARS = (f":root {{--ink: {INK}; --paper: {PAPER}; --blue: {BLUE}; --sky: {SKY}; --sun: {SUN}; --coral: {CORAL};\n"
            "       --display: 'Bricolage Grotesque', 'Inter', system-ui, sans-serif;}\n")
CSS = """
@import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800&display=swap');
""" + CSS_VARS + """
.gradio-container {max-width: 520px !important; margin: 0 auto !important; background: var(--paper) !important;
                   font-feature-settings: "cv11", "ss01"; letter-spacing: -0.005em;}
footer {display: none !important;}

/* header */
.brand {display: flex; align-items: center; gap: 14px; padding: 6px 2px 2px;}
.brand .logo {flex: none; width: 56px; height: 56px; transform: rotate(-6deg);}
.brand h1 {font-family: var(--display); font-weight: 800; font-size: 34px; line-height: 1; margin: 0; color: var(--ink);
           letter-spacing: -0.03em;}
.brand h1 span {background: var(--sun); padding: 0 6px; border-radius: 8px; border: 2px solid var(--ink);
                display: inline-block; transform: rotate(2deg); margin-left: 2px;}
.brand p {margin: 6px 0 0; font-size: 15px; color: var(--ink); opacity: .8;}
.block.status {opacity: .6;}
.block.status p {font-size: 12px !important; margin: 0 !important;}
/* Gradio's text blocks clip glyphs at their left edge with this theme */
.block.hide-container {overflow: visible !important;}

/* tabs: chunky segmented bar */
.tab-container {gap: 5px; border: none !important; padding: 4px 4px 10px 2px; overflow: visible !important;
                flex-wrap: wrap !important; height: auto !important;}  /* fallback: wrap rather than widen the page (phones stay on one row, see the 480px block) */
.tab-wrapper, .tab-container {overflow: visible !important;}
.tab-container::after {display: none !important;}
button[role="tab"] {border: 2px solid var(--ink) !important; border-radius: 999px !important; padding: 7px 11px !important;
                    height: auto !important; line-height: 1.1 !important;
                    font-weight: 700 !important; font-size: 14px !important; background: #fff !important; color: var(--ink) !important;}
button[role="tab"].selected {background: var(--blue) !important; color: #fff !important; box-shadow: 2px 2px 0 var(--ink);}
button[role="tab"].selected::after {display: none !important;}

/* form */
span[data-testid="block-info"] {font-family: var(--display); font-weight: 800 !important; font-size: 15px !important;
                                letter-spacing: -0.01em;}
button.primary, button.secondary {transition: transform .08s, box-shadow .08s;}
button.primary:active, button.secondary:active {transform: translate(3px, 3px); box-shadow: none !important;}
button.lg {font-family: var(--display); font-size: 17px !important;}

/* deal cards */
.deal {position: relative; background: #fff; border: 2px solid var(--ink); border-radius: 18px;
       box-shadow: 4px 4px 0 var(--ink); padding: 14px 16px 14px; margin: 14px 2px;}
.deal .top {display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px;}
.deal .store {font-size: 12px; font-weight: 800; text-transform: uppercase; letter-spacing: .06em; opacity: .7;}
.deal .ends {font-size: 12px; font-weight: 700; border: 2px solid var(--ink); border-radius: 999px; padding: 1px 9px;
             background: var(--sky); white-space: nowrap;}
.deal .ends.soon {background: var(--coral); color: #fff;}
.deal h4 {font-family: var(--display); font-weight: 800; font-size: 19px; line-height: 1.2; margin: 0 0 6px;
          letter-spacing: -0.015em; padding-right: 72px;}
.deal .save {position: absolute; top: 38px; right: 12px; width: 58px; height: 58px; border-radius: 50%;
             background: var(--sun); border: 2px solid var(--ink); display: flex; flex-direction: column; align-items: center;
             justify-content: center; box-shadow: 2px 2px 0 var(--ink);
             text-align: center; font-family: var(--display); font-weight: 800; font-size: 15px; line-height: .95;
             transform: rotate(10deg);}
.deal .save small {display: block; font-size: 10px; letter-spacing: .05em;}
.deal .desc {font-size: 14px; opacity: .8; margin: 0 0 8px;}
.deal .why {background: var(--sky); border-radius: 12px; padding: 8px 10px; font-size: 14px; margin: 0 0 10px;}
.deal .why b {font-family: var(--display);}
.deal .foot {display: flex; flex-wrap: wrap; align-items: center; gap: 6px;}
.deal .code {font-family: var(--font-mono, monospace); font-weight: 600; font-size: 13px; background: var(--sun);
             border: 2px dashed var(--ink); border-radius: 8px; padding: 2px 8px;}
.deal .tag {font-size: 12px; font-weight: 600; border-radius: 999px; padding: 2px 9px; background: var(--paper);
            border: 1px solid rgba(23,24,43,.25);}
/* per-deal buttons: 44px tall, "+ Google Calendar" is its own secondary button (QA layout-a11y-3) */
.deal .go, .deal .gcal {display: inline-flex; align-items: center; justify-content: center; min-height: 44px; box-sizing: border-box;
                        padding: 0 16px; text-decoration: none !important; border: 2px solid var(--ink); border-radius: 999px;
                        font-weight: 800; font-size: 14px; box-shadow: 2px 2px 0 var(--ink);}
.deal .go {margin-left: auto; color: #fff !important; background: var(--blue);}
.deal .gcal {margin-left: 0; background: #fff; color: var(--ink) !important;}
.deal .foot {row-gap: 8px;}
.deal .warn {display: block; margin-top: 8px; font-size: 12px; opacity: .6;}
.empty {text-align: center; padding: 28px 18px; border: 2px dashed var(--ink); border-radius: 18px; opacity: .75;}

/* busy buttons: dimmed, no press shadow, a little spinner */
button:disabled {opacity: .75; cursor: progress !important; box-shadow: none !important; transform: translate(3px, 3px);}
button.primary:disabled::before {content: ""; display: inline-block; width: 14px; height: 14px; margin-right: 8px;
  vertical-align: -2px; border: 2.5px solid rgba(255,255,255,.45); border-top-color: #fff; border-radius: 50%;
  animation: cd-spin .8s linear infinite;}
@keyframes cd-spin {to {transform: rotate(360deg);}}

/* "step 1" subscribe card at the top of This week */
.sub.step {position: relative; padding-left: 52px; background: var(--sky);}
.sub.step .stepno {position: absolute; left: 14px; top: 14px; width: 26px; height: 26px; border-radius: 50%;
  background: var(--sun); border: 2px solid var(--ink); display: flex; align-items: center; justify-content: center;
  font-family: var(--display); font-weight: 800;}
.sub.step .subrow {display: flex; gap: 8px; align-items: flex-start;}  /* each button keeps its own 44px height */
.sub.step .subrow .subbtn {flex: 1; margin: 8px 0 4px;}

/* calendar subscribe box */
.sub {background: #fff; border: 2px solid var(--ink); border-radius: 18px; box-shadow: 4px 4px 0 var(--ink);
      padding: 14px 16px; margin: 10px 2px;}
.sub .subbtn {display: block; text-align: center; padding: 10px; margin: 8px 0; border-radius: 999px; border: 2px solid var(--ink);
              background: var(--blue); color: #fff !important; text-decoration: none; font-weight: 800; box-shadow: 2px 2px 0 var(--ink);}
.sub .subbtn {display: flex; align-items: center; justify-content: center; min-height: 44px; box-sizing: border-box;
              padding-top: 4px; padding-bottom: 4px;}  /* 44px tap target (QA layout-a11y-3); one line = exactly 44px */
.sub .subbtn.apple {flex-direction: column; gap: 0; padding-top: 2px; padding-bottom: 2px; line-height: 1.1;
                    white-space: nowrap;}  /* label + small "iPhone · Mac" line, still one 44px button (QA calendar-linking-3) */
.sub .subbtn.apple small {font-size: 11px; line-height: 1; font-weight: 600; color: #fff !important; opacity: 1; margin-top: 2px;}
.sub .subbtn.off {opacity: .45; cursor: not-allowed;}
.sub code {word-break: break-all; font-size: .8em;}
.sub .meta {opacity: .75; font-size: .85em; margin: 8px 0 0 0;}
.sub .subbtn.alt {background: #fff; color: var(--ink) !important;}
.sub button.subbtn {width: 100%; font: inherit; font-weight: 800; cursor: pointer;}
.sub .gsteps {margin: 8px 0 0 20px; padding: 0; font-size: .95em;}
.sub .gsteps li {margin: 0 0 10px; padding-left: 2px;}
.sub .gsteps li::marker {font-family: var(--display); font-weight: 800;}
.sub .gsteps .subbtn {margin: 8px 0 0 -20px; width: calc(100% + 20px);}  /* buttons span the full card width, not the list indent */
.sub details.gdet {margin: 8px 0 4px;}
.sub details.gdet > summary {list-style: none; margin: 0; cursor: pointer; display: flex; align-items: center;
                             justify-content: center; gap: 8px; min-height: 44px; white-space: nowrap;}
.sub details.gdet > summary::-webkit-details-marker {display: none;}
.sub details.gdet > summary::after {content: "▾";}
.sub details.gdet[open] > summary::after {content: "▴";}
.sub details.gdet .gbody {padding-top: 6px;}
.sub .copyfail {margin: 8px 0 0;}
.sub .copyfail[hidden] {display: none;}
.sub .copyfail p {margin: 0 0 6px; font-size: .9em; color: var(--coral); font-weight: 600;}
.sub .linkbox {width: 100%; box-sizing: border-box; min-height: 44px; padding: 8px 10px; font: 600 13px var(--font-mono, monospace);
               border: 2px solid var(--ink); border-radius: 12px; background: var(--sun); color: var(--ink);}
/* Google Calendar can't subscribe from a phone, so phones get a different Google block */
.phone-only {display: none;}
@media (hover: none) and (pointer: coarse) {
  .phone-only {display: block;}
  .desktop-only {display: none !important;}
}

/* chat */
.bubble-wrap {margin-top: 40px !important; height: calc(100% - 40px) !important;}  /* keep the first bubble clear of the chat's title */
.message.user, .message.bot {border: 2px solid var(--ink) !important; border-radius: 18px !important;
                             box-shadow: 2px 2px 0 var(--ink); overflow: hidden;}
.message.user .message, .message.bot .message {border: 0 !important; box-shadow: none !important; background: transparent !important;}
.message.user {background: var(--blue) !important;}
.message.user * {color: #fff !important;}
.message.bot {background: #fff !important;}
.gallery-item {border: 2px solid var(--ink) !important; border-radius: 999px !important; background: #fff !important;
               font-weight: 600; box-shadow: 2px 2px 0 var(--ink);}
.gallery-item:hover {background: var(--sun) !important;}

/* Phones get 12px page padding instead of Gradio's 32px so all 5 tabs fit on one row (QA layout-a11y-2).
   Not inside the @media block: Gradio prefixes rules in @media with ".gradio-container ... .contain", which can't
   reach .main (it sits above .contain). clamp() does the same switch: 12px up to 480px wide, 32px above. */
.gradio-container .main.fillable {padding-left: clamp(12px, calc((100vw - 480px) * 100), 32px) !important;
                                  padding-right: clamp(12px, calc((100vw - 480px) * 100), 32px) !important;}
@media (max-width: 480px) {  /* phones: all 5 tabs on one row (no "⋯" menu, no wrapping), 44px tall; status line clear of them */
  .block.status {margin: 0 0 10px !important; padding: 0 2px !important; opacity: .75;}
  .block.status p {font-size: 12px !important; line-height: 1.3 !important;}
  .tab-container {flex-wrap: nowrap !important; gap: 4px !important; padding: 4px 2px 10px 2px !important;}
  button[role="tab"], .tab-container button {flex: 0 0 auto !important; min-height: 44px !important; padding: 0 8px !important;
    font-size: 13px !important; line-height: 1.1 !important; white-space: nowrap !important;}
  label:has(> input[type="checkbox"]), label:has(> input[type="radio"]) {min-height: 44px !important; box-sizing: border-box;}
}
@media (max-width: 380px) {  /* iPhone SE / mini, 360px Androids */
  .tab-container {gap: 3px !important;}
  button[role="tab"], .tab-container button {padding: 0 6px !important; font-size: 12.5px !important;}
}
"""

BRAND = f"""<div class="brand">
  <svg class="logo" viewBox="0 0 56 56" role="img" aria-label="CalenDeal logo">
    <rect x="3" y="7" width="50" height="46" rx="12" fill="#fff" stroke="{INK}" stroke-width="3"/>
    <path d="M3 19a12 12 0 0 1 12-12h26a12 12 0 0 1 12 12v3H3z" fill="{BLUE}" stroke="{INK}" stroke-width="3"/>
    <rect x="15" y="2" width="5" height="11" rx="2.5" fill="{INK}"/><rect x="36" y="2" width="5" height="11" rx="2.5" fill="{INK}"/>
    <circle cx="28" cy="37" r="10" fill="{SUN}" stroke="{INK}" stroke-width="3"/>
    <text x="28" y="41.5" text-anchor="middle" font-family="Inter, sans-serif" font-weight="800" font-size="13" fill="{INK}">%</text>
  </svg>
  <div><h1>Calen<span>Deal</span></h1><p>Save on what you already buy. Deals that fit you, on your calendar.</p></div>
</div>"""


# ---------- data ----------

def today() -> date | None:
    t = os.getenv("CALENDEAL_TODAY")
    return date.fromisoformat(t) if t else None


def load_pool() -> tuple[list[Deal], str]:
    from calendeal import snapshot

    try:
        deals = snapshot.load("latest")
        return deals, f"{len(deals)} deals from snapshot {snapshot.resolve('latest').stem}"
    except SystemExit:
        from calendeal.sources import fetch_all

        names = os.getenv("CALENDEAL_APP_SOURCES", "sample,slickdeals,dealnews,local_search").split(",")
        deals = fetch_all(names)
        return deals, f"{len(deals)} deals from live sources ({', '.join(names)})"


POOL, POOL_NOTE = load_pool()
# The team-facing details (source, model) go to the server log; users see status_note() instead.
print(f"[calendeal] {POOL_NOTE} · LLM: {llm.model_name() if llm.available() else 'off (no key; search only)'}")


def status_note() -> str:
    """Short line under the header: how many deals and how fresh. Only mentions the AI if it's off."""
    m = re.search(r"snapshot (\d{4}-\d{2}-\d{2})", POOL_NOTE)
    fresh = f"updated {date.fromisoformat(m.group(1)):%b} {date.fromisoformat(m.group(1)).day}" if m else "live"
    off = "" if llm.available() else " · search-only mode"
    return f"{len(POOL)} deals · {fresh}{off}"


def busy(label: str):
    """Button look while something runs: says what's happening and can't be clicked twice."""
    return lambda: gr.update(value=label, interactive=False)


def idle(label: str):
    return lambda: gr.update(value=label, interactive=True)


# ---------- rendering ----------

SAVE_PCT_RE = re.compile(r"(\d{1,2})%\s*off", re.I)


def _ends(d: Deal) -> tuple[str, bool]:
    """Short 'ends' label for a card, and whether it's ending soon (today/tomorrow)."""
    t = today() or date.today()
    if d.start > t:
        return f"Starts {d.start:%a %b} {d.start.day}", False
    days = (d.end - t).days
    if days <= 0:
        return "Ends today", True
    if days == 1:
        return "Ends tomorrow", True
    return f"Ends {d.end:%a %b} {d.end.day}", False


def card(d: Deal, google: bool = False) -> str:
    """One deal. google=True adds an "Add to Google Calendar" link (works on phones, unlike subscribing)."""
    e = html.escape
    ends, soon = _ends(d)
    if d.when:  # planned for a time they're free (D27)
        ends, soon = "🕕 " + scheduling.label(d.when), False
    pcts = [int(p) for p in SAVE_PCT_RE.findall(d.title)]
    save = f'<div class="save" aria-hidden="true">{max(pcts)}%<small>OFF</small></div>' if pcts else ""
    tags = "".join(f'<span class="tag">{e(t)}</span>' for t in (d.category or "deal", d.channel) if t)
    code = f'<span class="code">{e(d.promo_code)}</span>' if d.promo_code else ""
    link = f'<a class="go" href="{e(d.url)}" target="_blank" rel="noopener">Get deal →</a>' if d.url else ""
    warn = '<span class="warn">⚠ Link not safety-checked yet</span>' if d.url and d.link_safe is None else ""
    why = f'<div class="why"><b>Why you:</b> {e(d.reason)}</div>' if d.reason else ""
    desc = f'<p class="desc">{e(d.description[:180])}</p>' if d.description else ""
    if google:
        link += (f'<a class="gcal" href="{e(feed.google_event_link(d))}" target="_blank" rel="noopener">'
                 "+ Google Calendar</a>")
    return (f'<div class="deal"><div class="top"><span class="store">{e(d.store)}</span>'
            f'<span class="ends{" soon" if soon else ""}">{ends}</span></div>{save}'
            f'<h4>{e(d.title)}</h4>{desc}{why}<div class="foot">{code}{tags}{link}</div>{warn}</div>')


def cards(deals: list[Deal], empty: str, google: bool = False) -> str:
    return "".join(card(d, google) for d in deals) if deals else f'<div class="empty">{empty}</div>'


def choice_label(d: Deal) -> str:
    return f"{d.title} @ {d.store} ({_ends(d)[0]})"   # same "Ends ..." text as the card (QA onboarding-picks-4)


def about_md(p: UserProfile) -> str:
    rows = [
        ("Categories", ", ".join(CATEGORY_LABELS.get(c, c) for c in p.categories) or "all"),
        ("Interests", ", ".join(p.interests) or "—"),
        ("Favorite stores", ", ".join(p.stores) or "—"),
        ("Brand loyal", ", ".join(f"{b} {k}" for k, b in p.brand_loyal.items()) or "any brand is fine"),
        ("Never show", ", ".join(p.avoid) or "—"),
        ("Where", f"{p.location or '—'} (within {p.radius_miles} mi)" + (" · prefers online" if p.prefers_online else "")),
        ("Calendar", f"{'adds automatically' if p.hitl_mode == 'auto' else 'asks you first'}, up to {p.max_deals_per_week}/week"),
    ]
    if scheduling.is_set(p):
        days = ", ".join(DAY_LABELS[d] for d in p.free_days) or "any day"
        times = ", ".join(t for t in p.free_times) or "any time"
        rows.append(("Free for in-person deals", f"{days} · {times} (in-person deals get a time on your calendar)"))
    if p.sms_reminders and reminders.configured():
        when = " and ".join(reminders.KINDS[k] for k in p.remind_when if k in reminders.KINDS) or "—"
        rows.append(("Text reminders", f"on, to {reminders.mask(p.phone)} ({when})"))
    if p.notes:
        rows.append(("Notes", p.notes))
    return "#### What we learned about you\n" + "\n".join(f"- **{k}:** {v}" for k, v in rows) + \
        "\n\n_Change any of this on the **Start** tab._"


# ---------- intake ----------

def parse_list(s: str) -> list[str]:
    return [x.strip() for x in (s or "").replace("\n", ",").split(",") if x.strip()]


def parse_brands(s: str) -> dict[str, str]:
    out = {}
    for item in parse_list(s):
        if ":" in item:
            product, brand = item.split(":", 1)
            if product.strip() and brand.strip():
                out[product.strip().lower()] = brand.strip()
    return out


REMIND_LABELS = {"start": "The morning a deal starts", "ending": "The day before it ends"}
DAY_LABELS = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}
TIME_LABELS = {"morning": "Morning (9–12)", "afternoon": "Afternoon (12–5)", "evening": "Evening (5–9)"}
FORM_SIZE = 17  # fields in the Start form (see `form` in build_ui)


def profile_to_form(p: UserProfile):
    return (
        p.name, [CATEGORY_LABELS[c] for c in p.categories if c in CATEGORY_LABELS], ", ".join(p.interests),
        ", ".join(p.stores), ", ".join(f"{k}: {v}" for k, v in p.brand_loyal.items()), ", ".join(p.avoid),
        p.notes, p.location, p.radius_miles, p.prefers_online,
        "Ask me first" if p.hitl_mode == "approve" else "Add automatically", p.max_deals_per_week,
        # The phone number is never put back in the form (anyone can load a saved profile from the
        # dropdown). Leaving the box empty on save keeps the saved number.
        p.sms_reminders, "", [REMIND_LABELS[k] for k in p.remind_when if k in REMIND_LABELS],
        [DAY_LABELS[d] for d in p.free_days if d in DAY_LABELS], [TIME_LABELS[t] for t in p.free_times if t in TIME_LABELS],
    )


def profile_choices() -> list[tuple[str, str]]:
    """(label, value) for the Start dropdown: demo profiles only. Listing saved users would show every
    student's name and let anyone load their profile (QA onboarding-picks-7)."""
    return [(label, stem) for stem, label in START_DEMOS.items()]


def load_existing(choice: str):
    """Fill the form from a demo profile. Anything else (e.g. a saved student's slug) is ignored."""
    if choice not in START_DEMOS:
        return [gr.update()] * FORM_SIZE
    return profile_to_form(UserProfile.load(DEMO_PROFILES[choice]))


# ---------- core actions ----------

def build_session(p: UserProfile) -> dict:
    session = {"profile": p, "agent": CalenDealAgent(p, list(POOL), today=today()), "picks": []}
    return session


def monitoring_view(session: dict):
    """Draw the saved goals. Read-only: deal checks run only from check_monitoring, a new goal, or the cron job."""
    if not session:
        return '<div class="empty">Fill out <b>Start</b> first to save deal goals.</div>', gr.update(choices=[]), gr.update(choices=[])
    p = session["profile"]
    saved_goals = store.goals(p.name)
    as_of = today() or date.today()
    all_matches = []
    sections = []
    for goal in saved_goals:
        goal_end = monitoring.goal_end(goal) or date.min  # a bad row shows no matches instead of crashing
        status = ("Expired" if goal_end < as_of else "Stopped" if not goal.get("active", True) else "Watching")
        matches = []
        for row in goal.get("matches", []):
            deal = Deal.from_dict(row["deal"])
            if row.get("qualified") is True and deal.end >= as_of and deal.start <= goal_end:
                matches.append(deal)
        matches = matches[:monitoring.MAX_MATCHES_PER_GOAL]
        all_matches.extend(matches)
        has_pending_review = any("qualified" not in row for row in goal.get("matches", []))
        empty_note = ("Older findings are waiting for the next relevance review." if has_pending_review else
                      "No confirmed matches yet. CalenDeal will show direct fits here after a deal check.")
        cards_html = cards(matches, empty_note)
        sections.append(
            f'<section class="goal"><h3>{html.escape(goal["query"])}</h3>'
            f'<p class="meta">{status} · through {html.escape(str(goal.get("expires_on", "?")))} · '
            f'{len(matches)} match(es) · last checked {html.escape(goal.get("checked_on") or "not checked")}</p>'
            f'{cards_html}</section>'
        )
    session["monitor_deals"] = list({d.deal_id: d for d in all_matches}.values())
    summary = "<div class='empty'>No deal goals yet. Tell CalenDeal what to watch for, or set one up below.</div>"
    if sections:
        summary = "".join(sections)
    on_cal = {d.deal_id for d in store.calendar(p.name)}
    deal_options = [(choice_label(d) + (" (on your calendar)" if d.deal_id in on_cal else ""), d.deal_id)
                    for d in session["monitor_deals"]]
    goal_options = [(f'{g["query"]} (through {g.get("expires_on", "?")})', g["id"])
                    for g in saved_goals if g.get("active", True) and (monitoring.goal_end(g) or date.min) >= as_of]
    return summary, gr.update(choices=deal_options, value=[]), gr.update(choices=goal_options, value=None)


def create_goal_ui(session: dict, query: str, days: int):
    if not session:
        raise gr.Error("Fill out the Start tab first.")
    try:
        monitoring.create(session["profile"].name, query, int(days), today())
    except ValueError as e:
        raise gr.Error(str(e)) from e
    p = session["profile"]
    monitoring.check_user(p.name, p, POOL, today())  # the new goal's one check against this snapshot
    view, deals, goals = monitoring_view(session)
    return "", view, deals, goals, f"Saved. Checked against the current {len(POOL)} deal(s)."


def refresh_monitoring(session: dict):
    """Opening the tab: show saved goals, no deal check."""
    view, deals, goals = monitoring_view(session)
    return view, deals, goals, "" if session else "Fill out the Start tab first."


def check_monitoring(session: dict):
    """The 'Check current deals' button: look for new matches in deals not checked before."""
    if not session:
        return refresh_monitoring(session)
    p = session["profile"]
    results = monitoring.check_user(p.name, p, POOL, today())
    new = sum(len(r["new_matches"]) for r in results)
    view, deals, goals = monitoring_view(session)
    return view, deals, goals, (f"Found {new} new match(es)." if new else
                                "No new matches. Matches only change when new deals come in.")


def search_now(session: dict):
    """Start the GitHub Actions monitoring run (fresh deals for every active goal), with a cooldown."""
    if not session:
        return "Fill out the Start tab first."
    if not store.goals(session["profile"].name):
        return "Save a deal goal first, then I can search for it."
    return monitor_dispatch.start()[1]


def add_with_note(p: UserProfile, gate, extra: str = "") -> tuple[list[Deal], str]:
    """Add the deals that passed the link check; the note says what was added and why the rest weren't.

    `extra` goes right after the "Added N" sentence (This week's subscribe hint).
    """
    on_cal = {d.deal_id for d in store.calendar(p.name)}
    removed = store.dismissed(p.name)
    already = [d for d in gate.allowed if d.deal_id in on_cal]
    earlier = [d for d in gate.allowed if d.deal_id in removed and d.deal_id not in on_cal]
    added = store.add(p.name, gate.allowed, limit=p.max_deals_per_week, today=today())
    full = len(gate.allowed) - len(already) - len(earlier) - len(added)
    note = f"Added {len(added)} deal(s) to your calendar." + extra
    if already:
        note += f" {len(already)} {'was' if len(already) == 1 else 'were'} already on your calendar."
    if earlier:
        note += f" {len(earlier)} not added because you removed {'it' if len(earlier) == 1 else 'them'} before."
    if full:
        note += f" {full} not added: your calendar is full (limit {p.max_deals_per_week}). Remove some to make room."
    return added, note + blocked_note(gate.blocked)


def add_monitor_matches(session: dict, ids: list[str]):
    if not session:
        raise gr.Error("Fill out the Start tab first.")
    selected = set(ids or [])
    deals = [d for d in session.get("monitor_deals", []) if d.deal_id in selected]
    gate = check_before_add(deals)
    _, note = add_with_note(session["profile"], gate)
    view, choices, goals = monitoring_view(session)
    return view, choices, goals, note, *calendar_view(session)


def stop_goal_ui(session: dict, goal_id: str):
    if not session or not goal_id:
        return (*monitoring_view(session), "Select an active goal first.")
    stopped = monitoring.stop(session["profile"].name, goal_id)
    return (*monitoring_view(session), "Stopped monitoring." if stopped else "That goal is no longer active.")


def find_deals(session: dict):
    session["picks"] = matcher.match(POOL, session["profile"], today=today())
    if session.get("agent"):
        session["agent"].remember(session["picks"])  # so a chat add of a pick keeps its "Why you"
    return week_view(session)


def week_view(session: dict):
    """Draw This week from the picks already in the session (no new search)."""
    p: UserProfile = session["profile"]
    picks = session["picks"]
    added_note = ""
    if p.hitl_mode == "auto":
        gate = check_before_add(picks)  # VirusTotal right before anything goes on the calendar
        added = store.add(p.name, gate.allowed, limit=p.max_deals_per_week, today=today())
        added_note = (f"✅ Added {len(added)} new deal(s) to your CalenDeal calendar automatically. "
                      "They show up on your phone once you've subscribed above." + blocked_note(gate.blocked))
        choices = gr.update(choices=[], value=[], visible=False)
        add_btn = gr.update(visible=False)
    else:
        on_cal = {d.deal_id for d in store.calendar(p.name)}
        opts = [(choice_label(d), d.deal_id) for d in picks if d.deal_id not in on_cal]
        choices = gr.update(choices=opts, value=[v for _, v in opts], visible=bool(opts))
        add_btn = gr.update(visible=bool(opts))
        added_note = ""  # the hint is the checklist's info text; the note is only for "✅ Added ..." results
    return cards(picks, "No deals matched yet. Try more categories or interests."), choices, add_btn, added_note


def reminder_settings(name: str, sms_on: bool, phone: str, when: list[str]) -> tuple[bool, str, list[str]]:
    """Validate the text-reminder fields. An empty phone box keeps the number already saved."""
    kinds = [k for k, label in REMIND_LABELS.items() if label in (when or [])] or ["start"]
    if not sms_on:
        return False, "", kinds
    if (phone or "").strip():
        number = reminders.normalize_phone(phone)
        if not number:
            raise gr.Error("That phone number doesn't look right. Use a US number like 801-555-0100.")
        return True, number, kinds
    saved = store.load_profile(name)
    if saved and saved.phone:
        return True, saved.phone, kinds
    raise gr.Error("Add your phone number to get text reminders, or turn them off.")


def save_and_find(name, cats, interests, stores, brands, avoid, notes, location, radius, online, mode, limit,
                  sms_on=False, phone="", when=None, free_days=None, free_times=None, request: gr.Request = None):
    if not (name or "").strip():
        raise gr.Error("Add your name first.")
    sms_on, phone, kinds = reminder_settings(name.strip(), bool(sms_on), phone, when)
    p = UserProfile(
        name=name.strip(), categories=[LABEL_TO_CAT[c] for c in cats or []], interests=parse_list(interests),
        stores=parse_list(stores), brand_loyal=parse_brands(brands), avoid=parse_list(avoid), notes=notes or "",
        location=location or "", radius_miles=int(radius), prefers_online=bool(online),
        hitl_mode="approve" if mode == "Ask me first" else "auto", max_deals_per_week=int(limit),
        sms_reminders=sms_on, phone=phone, remind_when=kinds,
        free_days=[k for k, v in DAY_LABELS.items() if v in (free_days or [])],
        free_times=[k for k, v in TIME_LABELS.items() if v in (free_times or [])],
    )
    if not p.text().strip():
        # Nothing to match on: every deal scores 0 and none show up (QA onboarding-picks-6). Nothing is saved.
        raise gr.Error('Tell us at least one thing: tap what you spend on, or fill in "Anything specific?" or "Favorite stores".')
    store.save_profile(p)
    session = build_session(p)
    session["base_url"] = feed.public_base(dict(request.headers) if request is not None else None)
    picks_html, choices, add_btn, note = find_deals(session)
    return (session, about_md(p), picks_html, choices, add_btn, note, *calendar_view(session),
            [], gr.update(visible=False), gr.Tabs(selected="week"))


def blocked_note(blocked: list[Deal]) -> str:
    if not blocked:
        return ""
    return (f" 🛡️ Not added, the link was flagged as unsafe by VirusTotal: "
            f"{', '.join(html.escape(d.title) for d in blocked)}.")


def add_selected(session: dict, ids: list[str]):
    if not session:
        raise gr.Error("Fill out the Start tab first.")
    p = session["profile"]
    chosen = [d for d in session["picks"] if d.deal_id in set(ids or [])]
    gate = check_before_add(chosen)  # VirusTotal right before anything goes on the calendar
    _, note = add_with_note(p, gate, extra=(
        " If you've subscribed (top of this page), they'll show up on your phone on their own: "
        "Apple checks about hourly, Google can take a few hours."))
    note = "✅ " + note
    picks_html, choices, add_btn, _ = week_view(session)  # same picks, no new search, so it's instant
    return (picks_html, choices, add_btn, note, *calendar_view(session))


def _copy_btn(lk: dict) -> str:
    """Copy-link button. If copying fails (no clipboard in in-app browsers or on http, or permission denied),
    the link appears in a selectable box right under it (QA calendar-linking-1). The box must stay the
    button's next sibling."""
    e = html.escape
    return (
        '<button type="button" class="subbtn alt" data-url="' + e(lk["url"]) + '" onclick="'
        "var b=this,f=b.nextElementSibling,t=b.textContent,"
        "ok=function(){f.hidden=true;b.textContent='✅ Link copied'},"
        "no=function(){f.hidden=false;var i=f.querySelector('input');i.focus();i.select();b.textContent=t};"
        "try{navigator.clipboard.writeText(b.dataset.url).then(ok,no)}catch(x){no()}"
        '">📋 Copy my calendar link</button>'
        '<div class="copyfail" hidden role="alert">'
        "<p><b>Couldn't copy automatically.</b> Tap the link below, choose <b>Select all</b>, then <b>Copy</b>.</p>"
        f'<input class="linkbox" readonly aria-label="Your calendar link" value="{e(lk["url"])}" onfocus="this.select()">'
        "</div>")


def google_phone_block(lk: dict, open_: bool) -> str:
    """Google Calendar on a phone (D25): Google's phone app can't subscribe, so send yourself the link and finish
    on a computer. Steps in the order you do them (QA calendar-linking-2). open_ is True on the Calendar tab."""
    e = html.escape
    email_btn = f'<a class="subbtn alt" href="{e(lk["email"])}">✉️ Email the link to myself</a>'
    return (
        f'<details class="gdet phone-only"{" open" if open_ else ""}>'
        '<summary class="subbtn alt">Google Calendar</summary>'
        '<div class="gbody">'
        '<p class="meta">Google\'s phone app can\'t add a calendar from a link, so you finish on a computer '
        "(about a minute). After that, deals show up in the Google Calendar app by themselves.</p>"
        '<ol class="gsteps">'
        "<li><b>Send yourself the link.</b>"
        f"{email_btn}{_copy_btn(lk)}</li>"
        "<li>On a computer, open <b>Google Calendar</b>, then <b>Settings</b> &rarr; <b>Add calendar</b> &rarr; <b>From URL</b>.</li>"
        "<li>Paste the link and click <b>Add calendar</b>.</li>"
        "</ol>"
        '<p class="meta">In a hurry? Every deal on the <b>Calendar</b> tab has a <b>+ Google Calendar</b> '
        "button that adds just that deal from your phone (it won't update later).</p>"
        "</div></details>")


def subscribe_box(session: dict, compact: bool = False) -> str:
    """One-tap subscribe links (calendeal/feed.py). Subscribing once keeps the calendar up to date.

    compact=True is the short "step 1" card at the top of This week, so people subscribe before adding deals.
    """
    if not session:
        return "" if compact else '<div class="empty">Fill out <b>Start</b> to get your calendar link.</div>'
    e = html.escape
    lk = feed.links(session["profile"].name, session.get("base_url") or feed.public_base())
    if compact:
        # Apple stays one tap; the Google phone steps fold into a button-sized toggle (QA onboarding-picks-5)
        google = (f'<a class="subbtn desktop-only" href="{e(lk["google"])}" target="_blank" rel="noopener">Google Calendar</a>'
                  if lk["public"] else "")
        return ('<div class="sub step"><span class="stepno">1</span><b>Connect your calendar first</b>'
                '<p class="meta">One time, then every deal you add lands on your calendar by itself. Google Calendar has one extra step.</p>'
                f'<div class="subrow"><a class="subbtn apple" href="{e(lk["apple"])}">🍎 Apple Calendar<small>iPhone · Mac</small></a>{google}</div>'
                f'{google_phone_block(lk, False) if lk["public"] else ""}'
                '<p class="meta">Other apps, or not sure? See the <b>Calendar</b> tab.</p></div>')
    google_phone = google_phone_block(lk, True)
    local_note = "" if lk["public"] else (
        '<p class="meta">This copy of the app is running on a computer, not online: Apple Calendar on this '
        "computer can subscribe now; Google Calendar needs the app online (e.g. Render) first.</p>")
    google_desktop = (
        f'<div class="desktop-only"><a class="subbtn" href="{e(lk["google"])}" target="_blank" rel="noopener">Add to Google Calendar</a>'
        f'<p class="meta">If Google says "Unable to add calendar", open <a href="{e(lk["google_add_by_url"])}" '
        'target="_blank" rel="noopener">Google Calendar → Add calendar → From URL</a> and paste the link below. '
        f"It then syncs to your phone on its own.</p></div>{google_phone}"
        if lk["public"] else
        '<span class="subbtn off" title="Google fetches the calendar from its own servers, which can\'t reach this computer">'
        "Add to Google Calendar (works once the app is online)</span>")
    return (
        '<div class="sub"><b>Get these deals on your phone\'s calendar</b>'
        '<p class="meta">Subscribe once. After that, whatever you or the agent add or remove shows up on its own '
        "(Apple checks about hourly; Google can take a few hours).</p>"
        f'<a class="subbtn apple" href="{e(lk["apple"])}">🍎 Subscribe in Apple Calendar<small>iPhone · Mac</small></a>'
        f"{google_desktop}"
        f'<p class="meta">Other apps (Outlook, etc.): add a calendar "from URL" and paste<br><code>{e(lk["url"])}</code></p>'
        '<p class="meta">Keep this link private: anyone who has it can see your deals.</p>'
        f"{local_note}</div>"
    )


def calendar_view(session: dict):
    if not session:
        return cards([], "Nothing yet."), gr.update(choices=[]), None, subscribe_box(session)
    p = session["profile"]
    deals = sorted(store.calendar(p.name), key=lambda d: d.start)
    return (
        cards(deals, "Nothing on your CalenDeal calendar yet.", google=True),
        gr.update(choices=[(choice_label(d), d.deal_id) for d in deals], value=[]),
        str(store.ics_path(p.name)),
        subscribe_box(session),
    )


def remove_selected(session: dict, ids: list[str]):
    if not session:
        raise gr.Error("Fill out the Start tab first.")
    for i in ids or []:
        store.remove(session["profile"].name, i)
    return calendar_view(session)


# ---------- chat ----------

def chat_examples() -> list[str]:
    """Example chips for the Chat tab. With no AI key chat can only search, so no calendar actions."""
    if llm.available():
        return ["What are my best deals this week?", "Any deals on detergent?",
                "Add the pizza deal to my calendar", "What's on my calendar?",
                "Look for oil change deals near me"]
    return ["Movie ticket deals?", "Any winter jacket deals?", "Running shoes on sale?",
            "Look for oil change deals near me"]


def chat(session: dict, message: str, history: list):
    if not session:
        raise gr.Error("Fill out the Start tab first.")
    if not (message or "").strip():
        return history, "", gr.update(), gr.update()
    out = session["agent"].chat(message)
    history = (history or []) + [{"role": "user", "content": message}, {"role": "assistant", "content": out["reply"]}]
    return (history, "", *pending_view(out))


def pending_view(out: dict):
    if out.get("pending"):
        return gr.update(value=cards(out["pending"], ""), visible=True), gr.update(visible=True)
    return gr.update(value="", visible=False), gr.update(visible=False)


def decide(session: dict, approve: bool, history: list):
    out = session["agent"].decide(approve)
    history = (history or []) + [{"role": "assistant", "content": out["reply"]}]
    return (history, *pending_view(out), *calendar_view(session))


# ---------- layout ----------

def build() -> gr.Blocks:
    with gr.Blocks(title="CalenDeal", delete_cache=(86400, 86400)) as demo:  # Gradio clears its file cache daily
        session = gr.State(None)
        gr.HTML(BRAND)
        gr.Markdown(f"<small>{status_note()}</small>", elem_classes="status")

        with gr.Tabs() as tabs:
            with gr.Tab("Start", id="start"):
                existing = gr.Dropdown(choices=profile_choices(), label="Load a demo profile",
                                       value=None, allow_custom_value=False)
                name = gr.Textbox(label="Your name", placeholder="Emma")
                cats = gr.CheckboxGroup(choices=list(CATEGORY_LABELS.values()), label="What do you spend on? Tap all that apply")
                interests = gr.Textbox(label="Anything specific?", placeholder="pizza, running shoes, oil change, Christmas gifts")
                with gr.Accordion("More details (optional)", open=False):
                    stores_in = gr.Textbox(label="Favorite stores", placeholder="Maverik, Old Navy")
                    brands = gr.Textbox(label="Brands you always buy (product: brand)", placeholder="detergent: Tide, toothpaste: Crest")
                    avoid = gr.Textbox(label="Never show me", placeholder="alcohol, gym memberships")
                    notes = gr.Textbox(label="Notes for the agent", lines=2, placeholder="Looking for Black Friday TV deals")
                    online = gr.Checkbox(label="I mostly shop online")
                location = gr.Textbox(label="City or ZIP", value="Provo, UT")
                radius = gr.Slider(1, 50, value=15, step=1, label="How far will you go? (miles)")
                mode = gr.Radio(["Ask me first", "Add automatically"], value="Ask me first", label="Adding to your calendar")
                limit = gr.Slider(1, MAX_DEALS_CAP, value=8, step=1, label="Most deals per week")
                with gr.Accordion("When are you free for in-person deals? (optional)", open=False):
                    gr.Markdown("<small>Eating out, movies, in-store sales: CalenDeal puts them on your calendar at a "
                                "time that works, instead of all day. Online deals stay all-day. We never look at "
                                "your own calendar, only what you pick here.</small>")
                    free_days = gr.CheckboxGroup(list(DAY_LABELS.values()), label="Days")
                    free_times = gr.CheckboxGroup(list(TIME_LABELS.values()), label="Times")
                # Hidden unless this server can send texts (Twilio set up): no promises we can't keep, and no
                # phone numbers collected for nothing (D24). The send script and its dry run still work.
                with gr.Accordion("Text reminders (optional)", open=False, visible=reminders.configured()):
                    sms_on = gr.Checkbox(label="Text me reminders about deals on my CalenDeal calendar")
                    phone = gr.Textbox(label="Your mobile number", placeholder="801-555-0100",
                                       info="Leave empty to keep a number you saved before.")
                    when = gr.CheckboxGroup(list(REMIND_LABELS.values()), value=[REMIND_LABELS["start"]],
                                            label="When")
                    gr.Markdown(f"<small>Only you get these texts, only about deals on your CalenDeal calendar, "
                                f"at most {reminders.MAX_PER_DAY} a day. Msg & data rates may apply. "
                                "Reply STOP to opt out anytime.</small>")
                go = gr.Button("Save & find my deals", variant="primary")

            with gr.Tab("This week", id="week"):
                week_sub = gr.HTML()
                about = gr.Markdown("Fill out **Start** first.")
                picks_html = gr.HTML(elem_id="picks")
                pick_choices = gr.CheckboxGroup(label="Ready to add to my calendar", info="All checked. Tap to un-select any you don't want.",
                                                visible=False, elem_id="pick-choices")
                add_btn = gr.Button("Add checked deals to my calendar", variant="primary", visible=False)
                week_note = gr.Markdown()
                refresh = gr.Button("Refresh picks")

            with gr.Tab("Calendar", id="cal"):
                subscribe_html = gr.HTML(subscribe_box(None))
                cal_html = gr.HTML(elem_id="calendar-deals")
                remove_choices = gr.CheckboxGroup(label="Remove from calendar", elem_id="remove-choices")
                remove_btn = gr.Button("Remove selected")
                with gr.Accordion("One-time download instead (.ics file)", open=False):
                    gr.Markdown("Imports a copy that won't update. Subscribing above is better.")
                    ics_file = gr.File(label="Your CalenDeal calendar (.ics)", interactive=False)

            with gr.Tab("Monitoring", id="monitor") as monitor_tab:
                gr.Markdown("Save a goal and CalenDeal will keep checking new deal snapshots until it expires.")
                with gr.Row():
                    goal_query = gr.Textbox(label="What should I watch for?", placeholder="sushi, a grill, running shoes")
                    goal_days = gr.Slider(1, monitoring.MAX_GOAL_DAYS, value=7, step=1, label="Keep watching (days)")
                with gr.Row():
                    goal_create = gr.Button("Save deal goal", variant="primary")
                    goal_refresh = gr.Button("Check current deals")
                # Only shown when the server has GITHUB_ACTIONS_TOKEN (calendeal/monitor_dispatch.py).
                goal_search_now = gr.Button("Search for new deals now", visible=monitor_dispatch.configured(),
                                            elem_id="goal-search-now")
                goal_note = gr.Markdown()
                goals_html = gr.HTML('<div class="empty">Fill out <b>Start</b> first.</div>')
                monitor_matches = gr.CheckboxGroup(label="Add matching deals to my calendar", visible=True, elem_id="monitor-matches")
                monitor_add = gr.Button("Add selected matches", variant="primary")
                monitor_add_note = gr.Markdown(elem_id="monitor-add-note")  # right under the button, so phones see it
                with gr.Row():
                    active_goals = gr.Dropdown(label="Stop a goal", choices=[])
                    goal_stop = gr.Button("Stop monitoring")

            with gr.Tab("Chat", id="chat"):
                bot = gr.Chatbot(height=420, label="CalenDeal agent")
                pending_html = gr.HTML(visible=False)
                with gr.Row(visible=False) as approve_row:
                    yes = gr.Button("✅ Approve", variant="primary")
                    no = gr.Button("✖ No thanks")
                msg = gr.Textbox(placeholder="Any cheap pizza deals this weekend?", show_label=False)
                gr.Examples(chat_examples(), inputs=msg)

        form = [name, cats, interests, stores_in, brands, avoid, notes, location, radius, online, mode, limit,
                sms_on, phone, when, free_days, free_times]
        existing.change(load_existing, existing, form)
        # The button resets on success and on failure (a gr.Error like "Add your name first." stops
        # a plain .then chain, which left it stuck on "Finding your deals…": QA onboarding-picks-1).
        saved = go.click(busy("Finding your deals…"), None, go, queue=False).then(
            save_and_find, form,
            [session, about, picks_html, pick_choices, add_btn, week_note, cal_html, remove_choices, ics_file, subscribe_html,
             bot, approve_row, tabs])
        saved.failure(idle("Save & find my deals"), None, go, queue=False)
        saved.success(lambda s: subscribe_box(s, compact=True), session, week_sub).then(
            idle("Save & find my deals"), None, go)
        added = add_btn.click(busy("Adding…"), None, add_btn, queue=False).then(
            add_selected, [session, pick_choices],
            [picks_html, pick_choices, add_btn, week_note, cal_html, remove_choices, ics_file, subscribe_html])
        added.failure(idle("Add checked deals to my calendar"), None, add_btn, queue=False)
        added.success(idle("Add checked deals to my calendar"), None, add_btn)
        refreshed = refresh.click(busy("Refreshing picks…"), None, refresh, queue=False).then(
            lambda s: find_deals(s) if s else (gr.update(),) * 4, session,
            [picks_html, pick_choices, add_btn, week_note])
        refreshed.failure(idle("Refresh picks"), None, refresh, queue=False)
        refreshed.success(idle("Refresh picks"), None, refresh)
        remove_btn.click(remove_selected, [session, remove_choices], [cal_html, remove_choices, ics_file, subscribe_html])
        goal_create.click(create_goal_ui, [session, goal_query, goal_days],
                          [goal_query, goals_html, monitor_matches, active_goals, goal_note])
        goal_search_now.click(search_now, session, goal_note)
        goal_refresh.click(check_monitoring, session, [goals_html, monitor_matches, active_goals, goal_note])
        monitor_tab.select(refresh_monitoring, session, [goals_html, monitor_matches, active_goals, goal_note])
        monitor_add.click(add_monitor_matches, [session, monitor_matches],
                          [goals_html, monitor_matches, active_goals, monitor_add_note,
                           cal_html, remove_choices, ics_file, subscribe_html])
        goal_stop.click(stop_goal_ui, [session, active_goals], [goals_html, monitor_matches, active_goals, goal_note])
        msg.submit(chat, [session, msg, bot], [bot, msg, pending_html, approve_row])
        yes.click(lambda s, h: decide(s, True, h), [session, bot],
                  [bot, pending_html, approve_row, cal_html, remove_choices, ics_file, subscribe_html])
        no.click(lambda s, h: decide(s, False, h), [session, bot],
                 [bot, pending_html, approve_row, cal_html, remove_choices, ics_file, subscribe_html])
    return demo


def make_api():
    """One app for both the Gradio UI and the calendar subscribe feeds (/feed/<token>.ics)."""
    from fastapi import FastAPI

    api = feed.add_routes(FastAPI())  # feed route first: the Gradio mount at "/" catches everything else
    # No allowed_paths: nothing in data/ is served as a static file (user data lives in data/users/).
    # The .ics download is a per-user temp copy outside data/users that Gradio caches and serves itself.
    return gr.mount_gradio_app(api, build(), path="/", theme=THEME, css=CSS)


def serve() -> None:
    import uvicorn

    uvicorn.run(make_api(), host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "7860")))


if __name__ == "__main__":
    serve()
