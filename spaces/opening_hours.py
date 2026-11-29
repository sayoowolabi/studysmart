"""
Opening hours in OpenStreetMap's format (the opening_hours tag), and whether a place is open.

parse() understands the forms that cover nearly all Dublin study spaces:
  24/7
  Mo-Fr 08:00-18:00; Sa 10:00-16:00        rules separated by ; or by a comma before a day
  Mo,We-Fr 09:00-13:00,14:00-17:30          lists, ranges and several time ranges a day
  Su off                                    a closed day
  18:00-02:00                               past midnight, and no days means every day
Anything else (months, public holiday dates, sunrise, "by appointment" and so on) returns
None, which means unknown. A place is never treated as closed because its hours could
not be read.

Times are minutes after midnight, so 08:30 is 510 and 24:00 is 1440. A period that runs
past midnight is split into two, one on each day.
"""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DUBLIN = ZoneInfo("Europe/Dublin")
DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
MINUTES_PER_DAY = 1440

TIME = r"(\d\d):(\d\d)"
TIME_RANGE = re.compile(rf"^{TIME}\s*-\s*{TIME}$")
# PH and SH are public and school holidays.
DAY_TOKEN = r"(?:Mo|Tu|We|Th|Fr|Sa|Su|PH|SH)"
# A rule starts with optional days (for example "Mo-Fr", "Sa,Su" or "Mo,PH") and then times or "off".
RULE = re.compile(rf"^(?P<days>{DAY_TOKEN}(?:-{DAY_TOKEN})?(?:\s*,\s*{DAY_TOKEN}(?:-{DAY_TOKEN})?)*)?\s*(?P<times>.+)$")
# A comma starts a new rule when it follows a time or "off" and comes before a day, as in
# "Mo-Fr 08:00-18:00, Sa 09:00-17:00". In "Sa, Su 10:00-17:00" the comma only lists days.
RULE_SEPARATOR = re.compile(rf"\s*;\s*|(?:(?<=\d)|(?<=off)|(?<=Off)|(?<=closed))\s*,\s*(?={DAY_TOKEN}\b)")


def parse(text):
    """Returns a sorted list of (weekday, opens, closes) with Monday as 0, or None if unknown."""
    text = (text or "").strip()
    if not text:
        return None
    if text == "24/7":
        return [(day, 0, MINUTES_PER_DAY) for day in range(7)]
    week = {}  # weekday -> list of (opens, closes). A later rule replaces earlier rules for its days.
    for rule in filter(None, RULE_SEPARATOR.split(text)):
        match = RULE.match(rule.strip())
        if not match:
            return None
        days = parse_days(match["days"])
        times = parse_times(match["times"].strip())
        if days is None or times is None:
            return None
        for day in days:
            week[day] = times
    periods = []
    for day, times in week.items():
        for opens, closes in times:
            if closes > opens:
                periods.append((day, opens, closes))
            else:
                # Runs past midnight, for example 18:00-02:00.
                periods.append((day, opens, MINUTES_PER_DAY))
                if closes > 0:
                    periods.append(((day + 1) % 7, 0, closes))
    return sorted(periods)


def parse_days(text):
    """The weekdays a rule covers. No days means every day. Public and school holidays (PH, SH) are ignored."""
    if text is None:
        return list(range(7))
    days = []
    for part in re.split(r"\s*,\s*", text):
        if part in ("PH", "SH"):
            continue  # Holiday dates are not known here, so these rules are left out.
        first, _, last = part.partition("-")
        if {first, last} & {"PH", "SH"}:
            return None
        start, end = DAYS.index(first), DAYS.index(last or first)
        # A range can wrap round the week, as in Fr-Mo.
        days.extend((start + step) % 7 for step in range((end - start) % 7 + 1))
    return days  # Empty for a rule about holidays only, such as "PH off".


def parse_times(text):
    """A list of (opens, closes) in minutes, an empty list for a closed day, or None if not understood."""
    if text.casefold() in ("off", "closed"):
        return []
    times = []
    for part in re.split(r"\s*,\s*", text):
        match = TIME_RANGE.match(part)
        if not match:
            return None
        oh, om, ch, cm = (int(value) for value in match.groups())
        if oh > 24 or ch > 24 or om > 59 or cm > 59 or (oh == 24 and om) or (ch == 24 and cm):
            return None
        times.append((oh * 60 + om, ch * 60 + cm))
    return times


def dublin_now():
    """The current time in Dublin. Tests replace this to fix the clock."""
    return datetime.now(DUBLIN)


def status(periods, known, now=None):
    """
    Whether a place is open at a moment, from its periods. Returns a dict with
      open       True, False, or None when the hours are unknown
      closes_at  when it next closes (if open), or None when it never closes (24/7)
      opens_at   when it next opens (if closed), or None if it does not open in the next week
    Times are timezone-aware datetimes in Dublin time.
    """
    if not known:
        return {"open": None, "closes_at": None, "opens_at": None}
    now = (now or dublin_now()).astimezone(DUBLIN)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # Every period of the next eight days as real datetimes, joined where one ends as the next begins.
    spans = []
    for offset in range(8):
        day = (now.weekday() + offset) % 7
        for weekday, opens, closes in periods:
            if weekday == day:
                start = local_time(midnight, offset, opens)
                end = local_time(midnight, offset, closes)
                if spans and spans[-1][1] == start:
                    spans[-1] = (spans[-1][0], end)
                else:
                    spans.append((start, end))
    spans.sort()
    current = next((span for span in spans if span[0] <= now < span[1]), None)
    if current:
        # A span still open at the end of the eight days never closes (for example 24/7).
        never_closes = current[1] >= local_time(midnight, 8, 0)
        return {"open": True, "closes_at": None if never_closes else current[1], "opens_at": None}
    upcoming = next((span[0] for span in spans if span[0] > now and span[0] <= now + timedelta(days=7)), None)
    return {"open": False, "closes_at": None, "opens_at": upcoming}


def local_time(midnight, days_ahead, minutes):
    """Midnight plus a number of days and minutes, as a Dublin wall-clock time (correct across clock changes)."""
    date = (midnight + timedelta(days=days_ahead)).date()
    naive = datetime(date.year, date.month, date.day) + timedelta(minutes=minutes)
    return naive.replace(tzinfo=DUBLIN)
