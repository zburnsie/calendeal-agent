"""Write picked deals to an .ics calendar that Apple Calendar, Google Calendar, and Outlook all accept.

- Import the file once, or host it at a URL and *subscribe*: when we regenerate the file
  (new week, or a deal the user swiped away), every subscribed calendar updates.
- All-day events across the deal window, a reminder before start, the promo code and link in the notes.
- UID = deal_id, so re-imports update events instead of duplicating them.

No extra dependency: the format is simple enough to write by hand (RFC 5545).
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from calendeal.models import Deal

PRODID = "-//CalenDeal Agent//EN"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Lines longer than 75 octets must be folded (CRLF + space)."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > 75:
            out.append(cur.decode())
            cur = b" "
        cur += b
    out.append(cur.decode())
    return "\r\n".join(out)


def describe(deal: Deal) -> str:
    """Event notes: where, why you, promo code, details, link, end date."""
    lines = [f"{deal.store} · {deal.channel}"]
    if deal.reason:
        lines.append(f"Why you: {deal.reason}")
    if deal.promo_code:
        lines.append(f"Promo code: {deal.promo_code}")
    if deal.description:
        lines.append(deal.description)
    if deal.url:
        lines.append(deal.url)
    if deal.link_safe is None and deal.url:
        lines.append("(link not known to VirusTotal yet; it wasn't flagged)")
    if deal.when:
        lines.append(f"Planned for a time you said you're free. The deal runs {deal.start:%a %b %d}–{deal.end:%a %b %d}; "
                     "ask CalenDeal chat to move it.")
    else:
        lines.append(f"Ends {deal.end:%a %b %d}")
    return "\n".join(lines)


# Timed events (an in-person deal scheduled for a time you're free, D27) need the zone's rules in the
# file. US Mountain Time; used only when CALENDEAL_TIMEZONE is America/Denver (the default).
DENVER = [
    "BEGIN:VTIMEZONE", "TZID:America/Denver",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0700", "TZOFFSETTO:-0600", "TZNAME:MDT",
    "DTSTART:19700308T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
    "BEGIN:STANDARD", "TZOFFSETFROM:-0600", "TZOFFSETTO:-0700", "TZNAME:MST",
    "DTSTART:19701101T020000", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD",
    "END:VTIMEZONE",
]
TIMED_REMINDER_MINUTES = 60  # an hour before you go (all-day events use CALENDEAL_REMINDER_MINUTES)


def _times(deal: Deal, tz: str) -> tuple[list[str], bool]:
    """DTSTART/DTEND lines, and whether the event is timed."""
    from calendeal.scheduling import LENGTH, parse

    t = parse(deal.when)
    if t is None:
        return [f"DTSTART;VALUE=DATE:{deal.start:%Y%m%d}",
                f"DTEND;VALUE=DATE:{deal.end + timedelta(days=1):%Y%m%d}"], False  # all-day end is exclusive
    zone = f";TZID={tz}" if tz == "America/Denver" else ""  # other zones: floating local time
    return [f"DTSTART{zone}:{t:%Y%m%dT%H%M%S}", f"DTEND{zone}:{t + LENGTH:%Y%m%dT%H%M%S}"], True


def to_vevent(deal: Deal, reminder_minutes: int, stamp: str, tz: str = "America/Denver") -> list[str]:
    summary = f"{deal.title} · {deal.store}"
    if deal.promo_code:
        summary += f" · code {deal.promo_code}"
    times, timed = _times(deal, tz)
    lines = [
        "BEGIN:VEVENT",
        f"UID:{deal.deal_id}@calendeal",
        f"DTSTAMP:{stamp}",
        *times,
        f"SUMMARY:{_esc(summary)}",
        f"DESCRIPTION:{_esc(describe(deal))}",
        # all-day deal windows don't block free/busy; a planned outing does
        "TRANSP:OPAQUE" if timed else "TRANSP:TRANSPARENT",
        f"CATEGORIES:{_esc(deal.category or 'deal')}",
    ]
    if deal.location:
        lines.append(f"LOCATION:{_esc(deal.location)}")
    if deal.url:
        lines.append(f"URL:{deal.url}")
    lines += [
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_esc(summary)}",
        f"TRIGGER:-PT{TIMED_REMINDER_MINUTES if timed else reminder_minutes}M",
        "END:VALARM",
        "END:VEVENT",
    ]
    return lines


def placeholder_event(stamp: str, today: date | None = None) -> list[str]:
    """One all-day "you're connected" event for an empty subscribe feed.

    A calendar file needs at least one item (RFC 5545), and Google Calendar refuses to subscribe to one
    without ("Unable to add calendar"). People subscribe before adding deals, so the feed is often empty.
    It disappears as soon as a real deal is added.
    """
    day = today or date.today()
    return [
        "BEGIN:VEVENT",
        "UID:connected@calendeal",
        f"DTSTAMP:{stamp}",
        f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
        f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
        "SUMMARY:CalenDeal is connected",
        "DESCRIPTION:Deals you add in CalenDeal will show up on this calendar. This note goes away once you add one.",
        "TRANSP:TRANSPARENT",
        "END:VEVENT",
    ]


def build_ics(deals: list[Deal], calendar_name: str | None = None, placeholder: bool = False) -> str:
    """The calendar file. placeholder=True adds a "you're connected" event when there are no deals (subscribe feed)."""
    name = calendar_name or os.getenv("CALENDEAL_CALENDAR_NAME", "CalenDeal Agent")
    tz = os.getenv("CALENDEAL_TIMEZONE", "America/Denver")
    minutes = int(os.getenv("CALENDEAL_REMINDER_MINUTES", "720"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_esc(name)}",
        f"X-WR-TIMEZONE:{tz}",
        "X-WR-CALDESC:Deals picked for you by the CalenDeal Agent. Hide this calendar to hide all deals.",
        # how often subscribed calendars should re-check the feed (Apple honors this; Google sets its own pace)
        "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
        "X-PUBLISHED-TTL:PT1H",
    ]
    if tz == "America/Denver" and any(d.when for d in deals):
        lines += DENVER
    for d in deals:
        lines += to_vevent(d, minutes, stamp, tz)
    if placeholder and not deals:
        lines += placeholder_event(stamp)
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n"


def write_ics(deals: list[Deal], path: str | Path, calendar_name: str | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_ics(deals, calendar_name), encoding="utf-8", newline="")
    return path
