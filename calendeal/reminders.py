"""Opt-in text reminders for deals on a user's CalenDeal calendar (Tier 2.12, D24).

Who gets a text: only users who turned on "Text me reminders" and gave their own phone number.
What: one short text per deal, the morning it starts and/or the day before it ends (the user picks).
How: `python scripts/send_reminders.py` (dry run by default; `--send` really texts). Not the agent:
the agent has no messaging tool, so it still can't contact anyone (GUARDRAILS.md).

Sending uses Twilio's REST API (no SDK). Keys go in .env, never in git:
    TWILIO_ACCOUNT_SID=AC...
    TWILIO_AUTH_TOKEN=...
    TWILIO_FROM_NUMBER=+1...        # the Twilio number texts come from
A Twilio trial account can only text numbers verified in the Twilio console, and adds
"Sent from your Twilio trial account" to each text. That's enough for the class demo; texting any US
number needs a paid account and carrier (A2P 10DLC) registration. Twilio handles STOP / START replies.

Guardrails: opt-in only, at most MAX_PER_DAY texts per user per day, never the same reminder twice,
only for deals on that user's own calendar that haven't ended. Phone numbers are masked in all output.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from calendeal import store
from calendeal.models import Deal, UserProfile
from calendeal.tracing import step

KINDS = {"start": "the morning it starts", "ending": "the day before it ends"}
MAX_PER_DAY = 3
SMS_LIMIT = 300  # characters; long texts get split into several billed segments
TWILIO_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"


# ---------- phone numbers ----------

def normalize_phone(raw: str) -> str | None:
    """US numbers to E.164 ('+18015550100'). Returns None if it doesn't look like a phone number."""
    raw = (raw or "").strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return None


def mask(phone: str) -> str:
    """'+18015550100' → '•••0100', for anything printed or traced."""
    digits = re.sub(r"\D", "", phone or "")
    return f"•••{digits[-4:]}" if len(digits) >= 4 else "•••"


# ---------- what's due ----------

def reminder_key(deal: Deal, kind: str, day: date) -> str:
    return f"{deal.deal_id}:{kind}:{day.isoformat()}"


def due(profile: UserProfile, deals: list[Deal], today: date) -> list[tuple[Deal, str]]:
    """(deal, kind) reminders that should go out today, soonest-ending first."""
    out = []
    for d in sorted(deals, key=lambda x: x.end):
        if d.is_expired(today):
            continue
        if "start" in profile.remind_when and d.start == today:
            out.append((d, "start"))
        elif "ending" in profile.remind_when and d.end != d.start and d.end - timedelta(days=1) == today:
            out.append((d, "ending"))
    return out


def message(deal: Deal, kind: str) -> str:
    when = "starts today" if kind == "start" else f"ends tomorrow ({deal.end:%a %b %d})"
    parts = [f"CalenDeal: {deal.title} @ {deal.store} {when}."]
    if deal.promo_code:
        parts.append(f"Code {deal.promo_code}.")
    if deal.url:
        parts.append(deal.url)
    parts.append("Reply STOP to opt out.")
    text = " ".join(parts)
    if len(text) > SMS_LIMIT:  # keep the opt-out line; shorten the rest
        tail = " Reply STOP to opt out."
        text = text[: SMS_LIMIT - len(tail) - 1].rstrip() + "…" + tail
    return text


# ---------- senders ----------

class Sender(Protocol):
    def send(self, to: str, body: str) -> str: ...


class PrintSender:
    """Dry run: shows what would be sent. Sends nothing, costs nothing."""

    dry_run = True

    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, body: str) -> str:
        self.sent.append((to, body))
        print(f"  [dry run] to {mask(to)}: {body}")
        return "dry-run"


def configured() -> bool:
    """Can this server actually send texts? The app only offers reminders when it can (D24): a Twilio
    trial can't send our own message text (error 572006), so without a paid account the option stays hidden."""
    return all(os.getenv(k, "").strip() for k in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER"))


class TwilioSender:
    dry_run = False

    def __init__(self, sid: str | None = None, token: str | None = None, from_number: str | None = None):
        self.sid = (sid or os.getenv("TWILIO_ACCOUNT_SID", "")).strip()
        self.token = (token or os.getenv("TWILIO_AUTH_TOKEN", "")).strip()
        self.from_number = normalize_phone(from_number or os.getenv("TWILIO_FROM_NUMBER", "")) or ""
        missing = [n for n, v in (("TWILIO_ACCOUNT_SID", self.sid), ("TWILIO_AUTH_TOKEN", self.token),
                                  ("TWILIO_FROM_NUMBER", self.from_number)) if not v]
        if missing:
            raise RuntimeError(f"Missing in .env: {', '.join(missing)}")

    def send(self, to: str, body: str) -> str:
        import requests

        r = requests.post(TWILIO_URL.format(sid=self.sid), auth=(self.sid, self.token),
                          data={"To": to, "From": self.from_number, "Body": body}, timeout=20)
        if r.status_code >= 400:
            try:
                err = r.json()
                detail = f"Twilio error {err.get('code')}: {err.get('more_info', '')}"
            except ValueError:
                detail = f"HTTP {r.status_code}"
            raise RuntimeError(detail)  # no message text: Twilio's can include the phone number
        return r.json().get("sid", "")


# ---------- the daily run ----------

@dataclass
class Result:
    user: str
    to: str        # masked
    deal: str
    kind: str
    status: str    # "sent", "dry run", "failed: …"


@step("send reminders")
def run(today: date, sender: Sender, users: list[str] | None = None) -> list[Result]:
    """Send today's reminders to every opted-in user (or just `users`)."""
    results: list[Result] = []
    dry = getattr(sender, "dry_run", False)
    for user in users or store.list_users():
        p = store.load_profile(user)
        if p is None or not p.sms_reminders:
            continue
        to = normalize_phone(p.phone)
        if not to:
            print(f"[warn] {p.name}: reminders are on but the phone number isn't valid; skipped")
            continue
        already = store.sent_reminders(p.name)
        sent_today = sum(1 for k in already if k.endswith(today.isoformat()))
        for deal, kind in due(p, store.calendar(p.name), today):
            key = reminder_key(deal, kind, today)
            if key in already:
                continue
            if sent_today >= MAX_PER_DAY:
                results.append(Result(p.name, mask(to), deal.title, kind, f"skipped: {MAX_PER_DAY}/day limit"))
                continue
            try:
                sender.send(to, message(deal, kind))
                status = "dry run" if dry else "sent"
                if not dry:
                    store.mark_reminder_sent(p.name, key)
            except Exception as e:  # one failed text shouldn't stop the others
                status = f"failed: {e}"
            sent_today += 1  # failed tries count too, so a broken account can't burn through every deal
            results.append(Result(p.name, mask(to), deal.title, kind, status))
    return results
