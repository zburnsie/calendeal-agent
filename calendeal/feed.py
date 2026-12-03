"""Private calendar subscribe links: how deals get onto a user's Apple or Google calendar (decision D20).

Each user gets an unguessable token (stored in data/users/<user>/feed_token). The app serves their
CalenDeal calendar at

    <app url>/feed/<token>.ics

and the Calendar tab shows one-tap links to subscribe:
  - Apple Calendar (iPhone, Mac): the webcal:// version of the URL opens "Subscribe to calendar".
  - Google Calendar on a computer: calendar.google.com/calendar/r?cid=<https url> opens "Add calendar".
  - Google Calendar on a phone: there is no way to subscribe. The Android app swallows the cid link and
    shows nothing; the iPhone app ignores it and the mobile site has no "Add calendar". So on phones we
    offer (a) copy / email the link to finish once on a computer, then it syncs to the phone by itself,
    and (b) a per-deal "Add to Google" link (google_event_link) that opens Google's new-event screen,
    which does work in the phone app.

The feed is rebuilt from the user's calendar on every request, so whatever the agent adds or removes
shows up the next time their calendar app refreshes (Apple: we ask for hourly; Google decides itself,
often every few hours). Google can only subscribe once the app is online at a public URL, not on
localhost.

Anyone with the link can read that calendar, so treat it like a private share link.
"""
from __future__ import annotations

import os
from datetime import timedelta
from urllib.parse import quote, urlencode

from fastapi import FastAPI, Response

from calendeal import scheduling, store
from calendeal.ics import build_ics, describe
from calendeal.models import Deal

GOOGLE_ADD_BY_URL = "https://calendar.google.com/calendar/u/0/r/settings/addbyurl"

FEED_PATH = "/feed/{token}.ics"


def public_base(headers: dict | None = None) -> str:
    """The app's public URL: CALENDEAL_PUBLIC_URL if set, else worked out from the request, else localhost."""
    env = (os.getenv("CALENDEAL_PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip()  # Render sets the latter
    if env:
        return env.rstrip("/")
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    host = headers.get("x-forwarded-host") or headers.get("host")
    if host:
        proto = (headers.get("x-forwarded-proto") or "http").split(",")[0].strip()
        return f"{proto}://{host}"
    return f"http://127.0.0.1:{os.getenv('PORT', '7860')}"


def links(user: str, base: str) -> dict:
    """The subscribe URLs for one user."""
    https_url = f"{base.rstrip('/')}/feed/{store.feed_token(user)}.ics"
    webcal = "webcal://" + https_url.split("://", 1)[1]
    return {
        "url": https_url,
        "apple": webcal,
        # Google fetches the feed from its own servers, so this only works for a public URL (not localhost).
        # Give it the plain http(s) URL rather than webcal://, so it doesn't have to guess the scheme.
        "google": "https://calendar.google.com/calendar/r?cid=" + quote(https_url, safe=""),
        # Fallback on a computer if the cid link errors: Google's own "From URL" page; paste the link.
        "google_add_by_url": GOOGLE_ADD_BY_URL,
        # Phones can't subscribe in Google, so let people send the link to themselves to finish on a computer.
        "email": "mailto:?" + urlencode({
            "subject": "My CalenDeal calendar link",
            "body": ("Open this on a computer to add CalenDeal to Google Calendar (one time):\n\n"
                     f"1. Go to {GOOGLE_ADD_BY_URL}\n2. Paste this link and click Add calendar:\n{https_url}\n\n"
                     "After that it shows up in the Google Calendar app on your phone by itself."),
        }, quote_via=quote),
        "public": not any(h in base for h in ("127.0.0.1", "localhost", "0.0.0.0")),
    }


def google_event_link(deal: Deal) -> str:
    """Google's "new event" link for one deal (all-day, start to end). Unlike subscribing, this works on
    phones too: Android opens the Calendar app's event screen, iPhone opens Google's mobile event page.
    It's a one-time copy, so later changes in CalenDeal don't follow it."""
    title = f"{deal.title} · {deal.store}" + (f" · code {deal.promo_code}" if deal.promo_code else "")
    params = {
        "action": "TEMPLATE",
        "text": title,
        "dates": f"{deal.start:%Y%m%d}/{deal.end + timedelta(days=1):%Y%m%d}",  # all-day end is exclusive
        "details": describe(deal),
    }
    when = scheduling.parse(deal.when)
    if when is not None:  # planned for a time they're free (D27): a 1-hour event in Mountain Time
        params["dates"] = f"{when:%Y%m%dT%H%M%S}/{when + scheduling.LENGTH:%Y%m%dT%H%M%S}"
        params["ctz"] = os.getenv("CALENDEAL_TIMEZONE", "America/Denver")
    if deal.location:
        params["location"] = deal.location
    return "https://calendar.google.com/calendar/render?" + urlencode(params, quote_via=quote)


def add_routes(app: FastAPI) -> FastAPI:
    """Add GET /feed/<token>.ics. Call before mounting Gradio at "/" (that mount catches everything else)."""

    # HEAD too: some calendar services and link checkers ask for headers before fetching
    @app.api_route(FEED_PATH, methods=["GET", "HEAD"], include_in_schema=False)
    def calendar_feed(token: str) -> Response:
        user = store.user_for_token(token)
        if user is None:
            return Response("Calendar not found.", status_code=404, media_type="text/plain")
        profile = store.load_profile(user)
        name = f"CalenDeal · {profile.name}" if profile else "CalenDeal"
        return Response(
            build_ics(store.calendar(user), calendar_name=name, placeholder=True),
            media_type="text/calendar; charset=utf-8",
            headers={"Cache-Control": "no-cache", "Content-Disposition": 'inline; filename="calendeal.ics"'},
        )

    return app
