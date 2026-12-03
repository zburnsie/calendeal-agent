"""When to go: fit in-person deals into the times the user said they're free (decision D27).

The user picks days and times of day on the Start tab ("When are you free for in-person deals?").
We never read their real calendar (D20, GUARDRAILS.md). Instead:

  options(deal, profile, calendar)  every slot that fits: inside the deal's dates, on a day and time
                                    they're free, on the days/hours the deal itself names ("Tuesdays",
                                    "2-5 pm"), and not on a slot another outing already took
  assign(deals, profile, calendar)  give each in-person deal the first free slot (used by every add path,
                                    so This week, Monitoring, and the agent all schedule the same way)

Online deals, and everyone who hasn't set free times, keep all-day events like before. The chat agent
can look at the options (find_times tool), pick one, and move a deal later (reschedule tool).
Deal hours are read from free text, so they're a best effort: a deal that says nothing is assumed open
during normal hours.
"""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime, timedelta

from calendeal.models import Deal, UserProfile

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# time of day → (first hour, end hour, the hour we suggest)
WINDOWS = {"morning": (9, 12, 10), "afternoon": (12, 17, 12), "evening": (17, 21, 18)}
LENGTH = timedelta(hours=1)
MAX_OPTIONS = 6

# "Tuesdays", "every Wednesday", "Tue": a deal that only runs on some days. "Black Friday" and
# "Cyber Monday" are sale names, not days.
_DAY_RE = re.compile(r"(?<!black )(?<!cyber )\b(" + "|".join(DAY_NAMES) + r")s?\b", re.I)
# "2-5 pm", "2–5pm", "11am-2pm", "4 to 6 PM": the hours a deal runs (happy hour, lunch special)
_HOURS_RE = re.compile(r"\b(\d{1,2})(?::\d\d)?\s*(am|pm)?\s*(?:-|–|—|to)\s*(\d{1,2})(?::\d\d)?\s*(am|pm)\b", re.I)


def is_set(profile: UserProfile) -> bool:
    """Has the user told us when they're free? If not, deals stay all-day."""
    return bool(profile.free_days or profile.free_times)


def in_person(deal: Deal) -> bool:
    """Eating out, events, in-store shopping: things you go to. Online-only deals stay all-day."""
    return "in store" in (deal.channel or "").lower() or "in person" in (deal.channel or "").lower()


def deal_days(deal: Deal) -> set[int]:
    """Weekdays (0 = Monday) the deal names, e.g. {1} for "$5 Tuesdays". Empty = any day."""
    return {DAY_NAMES.index(m.lower()) for m in _DAY_RE.findall(f"{deal.title} {deal.description}")}


def _24h(hour: int, ampm: str | None) -> int:
    hour %= 12
    return hour + 12 if (ampm or "").lower() == "pm" else hour


def deal_hours(deal: Deal) -> tuple[int, int] | None:
    """(start hour, end hour) the deal names, e.g. (14, 17) for "happy hour 2-5 pm". None = not said."""
    m = _HOURS_RE.search(f"{deal.title} {deal.description}")
    if not m:
        return None
    end_ampm = m.group(4)
    start = _24h(int(m.group(1)), m.group(2) or end_ampm)
    end = _24h(int(m.group(3)), end_ampm)
    if start >= end and not m.group(2):  # "11-2 pm" means 11 am to 2 pm
        start = _24h(int(m.group(1)), "am")
    return (start, end) if start < end else None


def parse(when: str) -> datetime | None:
    try:
        return datetime.fromisoformat(when) if when else None
    except ValueError:
        return None


def label(when: str) -> str:
    """'Tue Dec 8, 6 pm' for people."""
    t = parse(when)
    if t is None:
        return ""
    hour = t.strftime("%I").lstrip("0") + (t.strftime(":%M") if t.minute else "") + (" am" if t.hour < 12 else " pm")
    return f"{t:%a %b} {t.day}, {hour}"


def window_of(t: datetime) -> str:
    return next((w for w, (a, b, _) in WINDOWS.items() if a <= t.hour < b), "evening")


def options(deal: Deal, profile: UserProfile, calendar: list[Deal] = (), today: date | None = None,
            now: datetime | None = None, limit: int = MAX_OPTIONS) -> list[str]:
    """Free slots for this deal, soonest first, as "YYYY-MM-DDTHH:MM". [] = it doesn't fit (or online)."""
    if not (is_set(profile) and in_person(deal)):
        return []
    if now is None:  # a real day: nothing earlier than right now. A demo/test date: the whole day is open.
        now = datetime.now() if today is None else datetime.combine(today, datetime.min.time())
    today = today or date.today()
    days = {DAYS.index(d) for d in profile.free_days if d in DAYS} or set(range(7))
    windows = [w for w in WINDOWS if w in profile.free_times] or list(WINDOWS)
    only_days, hours = deal_days(deal), deal_hours(deal)
    taken = {(t.date(), window_of(t)) for d in calendar
             if d.deal_id != deal.deal_id and (t := parse(d.when)) is not None}
    out = []
    day = max(deal.start, today)
    while day <= deal.end and len(out) < limit:
        if day.weekday() in days and (not only_days or day.weekday() in only_days):
            for w in windows:
                first, last, pick = WINDOWS[w]
                if hours:  # only the part of this window when the deal runs
                    first, last = max(first, hours[0]), min(last, hours[1])
                    if first >= last:
                        continue
                    pick = min(max(pick, first), last - 1)
                start = datetime.combine(day, datetime.min.time()).replace(hour=pick)
                if start > now and (day, w) not in taken:
                    out.append(start.strftime("%Y-%m-%dT%H:%M"))
                    if len(out) >= limit:
                        break
        day += timedelta(days=1)
    return out


def fits(deal: Deal, when: str, today: date | None = None) -> bool:
    """Is this a time we may put the deal at? Inside the deal's dates, on the days and hours the deal
    itself runs ("$5 Tuesdays" only on a Tuesday), not in the past, waking hours. (The user may ask for
    a time outside their usual free times; that's their call. The deal's own days are not.)"""
    t = parse(when)
    if t is None or not in_person(deal):
        return False
    if not (deal.start <= t.date() <= deal.end and t.date() >= (today or date.today()) and 6 <= t.hour <= 22):
        return False
    only, hours = deal_days(deal), deal_hours(deal)
    if only and t.weekday() not in only:
        return False
    return not hours or hours[0] <= t.hour < hours[1]


def when_it_runs(deal: Deal) -> str:
    """'Dec 1–Dec 7, Tuesdays only, 2–5 pm' for messages."""
    out = f"{deal.start:%a %b %d}–{deal.end:%a %b %d}"
    if deal_days(deal):
        out += ", " + "/".join(DAY_NAMES[i].title() + "s" for i in sorted(deal_days(deal))) + " only"
    if deal_hours(deal):
        a, b = deal_hours(deal)
        out += f", {a % 12 or 12}{'am' if a < 12 else 'pm'}–{b % 12 or 12}{'am' if b < 12 else 'pm'}"
    return out


def why_no_time(deal: Deal, profile: UserProfile, calendar: list[Deal] = (), today: date | None = None,
                now: datetime | None = None) -> str:
    """Plain-words reason options() found nothing, so the agent can say it ("the only Tuesday in this
    deal's dates, Tue Dec 1, has already passed") instead of a vague "doesn't fit your schedule"."""
    today = today or date.today()
    if deal.end < today:
        return "the deal has ended"
    days = {DAYS.index(d) for d in profile.free_days if d in DAYS} or set(range(7))
    only = deal_days(deal)
    usable = days & only if only else days
    left = [deal.start + timedelta(n) for n in range((deal.end - deal.start).days + 1)]
    upcoming = [d for d in left if d >= today]
    if only and not (days & only):
        names = "/".join(DAY_NAMES[i].title() + "s" for i in sorted(only))
        return f"it only runs on {names}, and they aren't free that day"
    past = [d for d in left if d < today and d.weekday() in usable]
    if not any(d.weekday() in usable for d in upcoming):
        if past:
            gone = ", ".join(f"{d:%a %b} {d.day}" for d in past)
            return (f"the only day in the deal's dates that works for them ({gone}) has already passed; "
                    f"the deal ends {deal.end:%a %b} {deal.end.day}")
        return f"none of their free days fall between {deal.start:%a %b} {deal.start.day} and {deal.end:%a %b} {deal.end.day}"
    hours = deal_hours(deal)
    if hours:
        return f"it only runs {when_it_runs(deal).split(', ')[-1]}, outside the times they're free"
    return "their free times on those days are already taken by other planned outings (or have passed today)"


def clash(deal: Deal, when: str, calendar: list[Deal]) -> list[Deal]:
    """Other planned outings in the same part of the same day."""
    t = parse(when)
    if t is None:
        return []
    return [d for d in calendar if d.deal_id != deal.deal_id and (o := parse(d.when)) is not None
            and o.date() == t.date() and window_of(o) == window_of(t)]


def assign(deals: list[Deal], profile: UserProfile | None, calendar: list[Deal] = (),
           today: date | None = None, now: datetime | None = None) -> list[Deal]:
    """Copies of the deals with a time for each in-person one that fits, spreading outings out.
    Deals that already have a valid time keep it."""
    if profile is None or not is_set(profile):
        return list(deals)
    placed = list(calendar)
    out = []
    for d in deals:
        if not (d.when and fits(d, d.when, today)):
            slots = options(d, profile, placed, today=today, now=now, limit=1)
            d = replace(d, when=slots[0] if slots else "")
        placed.append(d)
        out.append(d)
    return out
