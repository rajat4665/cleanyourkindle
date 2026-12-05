"""Data for the lock-screen slides: calendar events (ICS) and news headlines (RSS/Atom).

Everything here runs on the computer, never on the Kindle. Sources are URLs or local files:
  - Google Calendar: Settings > your calendar > "Secret address in iCal format"
  - Apple iCloud:    Calendar > share > Public Calendar link (webcal://…)
  - Outlook:         Settings > Calendar > Shared calendars > Publish > ICS link
"""
from __future__ import annotations

import datetime as dt
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

UA = {"User-Agent": "cleanyourkindle"}


def fetch(src: str, timeout: int = 20) -> bytes:
    """Read a URL (http, https, webcal) or a local file."""
    if src.startswith("webcal://"):
        src = "https://" + src[len("webcal://"):]
    if src.startswith(("http://", "https://")):
        with urllib.request.urlopen(urllib.request.Request(src, headers=UA), timeout=timeout) as r:
            return r.read()
    return Path(src).expanduser().read_bytes()


# ------------------------------------------------------------------ calendar
@dataclass(frozen=True)
class Event:
    start: dt.datetime        # local, naive
    end: dt.datetime
    all_day: bool
    title: str
    location: str = ""


def _local(v, tz) -> tuple[dt.datetime, bool]:
    """ICS date/datetime -> (local naive datetime, is_all_day)."""
    if isinstance(v, dt.datetime):
        if v.tzinfo is not None:
            v = v.astimezone(tz).replace(tzinfo=None)
        return v, False
    return dt.datetime.combine(v, dt.time()), True


def events(sources: list[str] | str, start: dt.datetime, days: int = 7) -> list[Event]:
    """Events (recurring ones expanded) overlapping [start, start + days), sorted, deduplicated."""
    import icalendar
    import recurring_ical_events

    if isinstance(sources, str):
        sources = [sources]
    tz = dt.datetime.now().astimezone().tzinfo
    end = start + dt.timedelta(days=days)
    out: set[Event] = set()
    for src in sources:
        cal = icalendar.Calendar.from_ical(fetch(src))
        for ev in recurring_ical_events.of(cal).between(start, end):
            if str(ev.get("STATUS", "")).upper() == "CANCELLED":
                continue
            s, all_day = _local(ev.decoded("DTSTART"), tz)
            if "DTEND" in ev:
                e, _ = _local(ev.decoded("DTEND"), tz)
            else:
                e = s + (dt.timedelta(days=1) if all_day else dt.timedelta(0))
            out.add(Event(s, e, all_day, str(ev.get("SUMMARY", "(no title)")).strip(),
                          str(ev.get("LOCATION", "")).strip()))
    return sorted(out, key=lambda x: (x.start.date(), not x.all_day, x.start, x.title))


# ---------------------------------------------------------------------- news
@dataclass(frozen=True)
class Headline:
    title: str
    source: str


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def headlines(feeds: list[str] | str, limit: int = 6) -> list[Headline]:
    """Newest-first headlines from RSS 2.0 or Atom feeds, round-robin across feeds."""
    if isinstance(feeds, str):
        feeds = [feeds]
    per_feed: list[list[Headline]] = []
    for url in feeds:
        root = ET.fromstring(fetch(url))
        chan_title = ""
        items: list[Headline] = []
        for el in root.iter():
            tag = _strip_ns(el.tag)
            if tag == "title" and not chan_title and not items:
                chan_title = (el.text or "").strip()
            if tag in ("item", "entry"):
                t = next((c.text for c in el if _strip_ns(c.tag) == "title"), "") or ""
                t = " ".join(t.split())
                if t:
                    items.append(Headline(t, chan_title))
        per_feed.append(items)
    out: list[Headline] = []
    i = 0
    while len(out) < limit and any(i < len(f) for f in per_feed):
        out += [f[i] for f in per_feed if i < len(f)]
        i += 1
    return out[:limit]
