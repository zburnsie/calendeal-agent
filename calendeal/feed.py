"""Private calendar subscribe links: how deals get onto a user's Apple or Google calendar (decision D20).

Each user gets an unguessable token (stored in data/users/<user>/feed_token). The app serves their
CalenDeal calendar at

    <app url>/feed/<token>.ics

and the Calendar tab shows one-tap links to subscribe:
  - Apple Calendar (iPhone, Mac): the webcal:// version of the URL opens "Subscribe to calendar".
  - Google Calendar: calendar.google.com/calendar/r?cid=<https url> opens "Add calendar".

The feed is rebuilt from the user's calendar on every request, so whatever the agent adds or removes
shows up the next time their calendar app refreshes (Apple: we ask for hourly; Google decides itself,
often every few hours). Google can only subscribe once the app is online at a public URL, not on
localhost.

Anyone with the link can read that calendar, so treat it like a private share link.
"""
from __future__ import annotations

import os
from urllib.parse import quote

from fastapi import FastAPI, Response

from calendeal import store
from calendeal.ics import build_ics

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
        "public": not any(h in base for h in ("127.0.0.1", "localhost", "0.0.0.0")),
    }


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
