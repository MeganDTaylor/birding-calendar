"""
Birding events calendar builder.

Collects upcoming events from several birding / nature organizations in
Northern Virginia and writes them into one iCalendar file (birding-events.ics)
that any calendar app (Google, Outlook, Apple) can import or subscribe to.

Uses only the Python standard library.  Run:   python birding_calendar.py
"""

import datetime as dt
import hashlib
import html
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request

# ---------------------------------------------------------------- settings --

OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "birding-events.ics")
CALENDAR_NAME = "Birding Events (NoVA)"
DAYS_AHEAD = 365

# Virginia State Parks: every event at these parks is included.
# (The value is the park ID that dcr.virginia.gov uses in its event filter.)
STATE_PARKS = {
    "Mason Neck State Park": "2013-10-18-21-10-41-00018",
    "Leesylvania State Park": "2013-10-18-21-10-41-00017",
}
# Bird-related events at these OTHER nearby state parks are also included (only
# when the title or description mentions one of the keywords below).
# Set NEARBY_PARKS to [] to turn this off, or to ["*"] for every park in Virginia.
NEARBY_PARKS = ["Widewater", "Caledon", "Sky Meadows", "Sweet Run", "Westmoreland",
                "Lake Anna", "Shenandoah River", "Culpeper Battlefields", "Bears Den"]
STATEWIDE_KEYWORDS =["bird", "birding", "eagle", "owl", "hawk", "raptor", "warbler",
                      "waterfowl", "duck", "swan", "heron", "osprey", "migration",
                      "christmas bird count", "hummingbird", "woodpecker", "bluebird",
                      "nest box", "falcon", "vulture"]
BIRD_RE = re.compile(r"\b(" + "|".join(map(re.escape, STATEWIDE_KEYWORDS)) + r")", re.I)

# National Park Service units (park codes) pulled from the NPS events API.
# Every event at these parks is included:
#   prwi = Prince William Forest Park
NPS_PARKS = ["prwi"]
# Only bird-related events at these nearby parks are included:
#   gwmp = George Washington Memorial Parkway (Great Falls, Dyke Marsh, Turkey Run, Theodore Roosevelt Island)
#   mana = Manassas Battlefield   choh = C&O Canal   wotr = Wolf Trap   rocr = Rock Creek Park
#   fowa = Fort Washington        pisc = Piscataway Park   nace = National Capital Parks-East
NPS_BIRDING_PARKS = ["gwmp", "mana", "choh", "wotr", "rocr", "fowa", "pisc", "nace"]

# Fairfax County Park Authority (Huntley Meadows, Riverbend, Hidden Oaks, Ellanor C. Lawrence, ...):
# bird-related events at any Fairfax County park.
FAIRFAX_PARKS = True
# Free key from https://www.nps.gov/subjects/developer/get-started.htm ;
# "DEMO_KEY" works but is heavily rate-limited.
NPS_API_KEY = os.environ.get("NPS_API_KEY") or "DEMO_KEY"

# Fish & Wildlife Service refuge pages scanned for linked events.
FWS_REFUGES = {"Occoquan Bay National Wildlife Refuge": "https://www.fws.gov/refuge/occoquan-bay"}

# Northern Virginia Bird Alliance (their events page uses an Elfsight widget).
NVBA_WIDGET = "70d9ea5b-07d8-4941-a85f-dbc9dc2fe471"
NVBA_PAGE = "https://www.nvbirdalliance.org/nvba-classes-events"

# National Audubon events: in-person, Virginia (3703 = Virginia on audubon.org)
AUDUBON_URL = "https://www.audubon.org/events?category=in-person&state=3703"

# ------------------------------------------------------------------ helpers --

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36 birding-calendar/1.0")
TODAY = dt.date.today()
HORIZON = TODAY + dt.timedelta(days=DAYS_AHEAD)
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# dcr.virginia.gov resets TLS 1.3 handshakes, so talk TLS 1.2 to it.
_TLS12 = ssl.create_default_context()
_TLS12.maximum_version = ssl.TLSVersion.TLSv1_2
TLS12_HOSTS = {"www.dcr.virginia.gov"}


def fetch(url, headers=None, tries=6):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
    h.update(headers or {})
    ctx = _TLS12 if urllib.parse.urlparse(url).hostname in TLS12_HOSTS else None
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=40, context=ctx) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise last


def strip_tags(s):
    s = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", s or "", flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def parse_clock(s):
    """'1:00 p.m.' / '7:00 AM' / '13:30' -> datetime.time"""
    s = s.strip().lower().replace(".", "").replace("\xa0", " ")
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap == "pm" and h != 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return dt.time(h % 24, mi)


def month_num(s):
    return MONTHS.get(s.strip(". ").lower()[:3])


class Event:
    def __init__(self, source, title, start, end=None, all_day=False, location="",
                 url="", description="", uid_hint=""):
        self.source, self.title, self.start, self.end = source, title.strip(), start, end
        self.all_day, self.location, self.url = all_day, location.strip(), url
        # The link to the original event always goes first, so it shows in every calendar app.
        description = description.strip()
        if url:
            description = "Event page: " + url + ("\n\n" + description if description else "")
        self.description = description
        key = f"{source}|{uid_hint or url or title}|{start}"
        self.uid = hashlib.sha1(key.encode()).hexdigest()[:24] + "@birding-calendar"

    @property
    def day(self):
        return self.start if isinstance(self.start, dt.date) and not isinstance(
            self.start, dt.datetime) else self.start.date()


# ------------------------------------------------------------------ sources --

def src_nvba():
    url = ("https://core.service.elfsight.com/p/boot/?page="
           + urllib.parse.quote(NVBA_PAGE, safe="") + "&w=" + NVBA_WIDGET)
    data = json.loads(fetch(url, {"Referer": NVBA_PAGE}))
    s = data["data"]["widgets"][NVBA_WIDGET]["data"]["settings"]
    locs = {l["id"]: l for l in s.get("locations", [])}
    types = {t["id"]: t["name"] for t in s.get("eventTypes", [])}
    hosts = {h["id"]: h["name"] for h in s.get("hosts", [])}
    out = []
    for e in s["events"]:
        try:
            sd = dt.date.fromisoformat(e["start"]["date"])
            ed = dt.date.fromisoformat((e.get("end") or {}).get("date") or e["start"]["date"])
            all_day = e.get("isAllDay") or e["start"].get("type") == "date"
            if all_day:
                start, end = sd, ed + dt.timedelta(days=1)
            else:
                start = dt.datetime.combine(sd, parse_clock(e["start"].get("time") or "0:00"))
                et = (e.get("end") or {}).get("time")
                end = dt.datetime.combine(ed, parse_clock(et)) if et else start + dt.timedelta(hours=1)
            loc = "; ".join(filter(None, (", ".join(filter(None, (locs[i].get("name"), locs[i].get("address"))))
                                          for i in e.get("location", []) if i in locs)))
            link = next((a["link"]["value"] for a in e.get("actions", [])
                         if a.get("link", {}).get("value")), NVBA_PAGE)
            bits = []
            if e.get("eventType"):
                bits.append("Type: " + ", ".join(types.get(t, "") for t in e["eventType"] if t in types))
            if e.get("host"):
                bits.append("Hosted by: " + ", ".join(hosts.get(h, "") for h in e["host"] if h in hosts))
            if e.get("actionsCaption"):
                bits.append(e["actionsCaption"])
            bits.append(strip_tags(e.get("description", "")))
            if link != NVBA_PAGE:
                bits.append("Listed on: " + NVBA_PAGE)
            ev = Event("NVBA", "NVBA: " + e["name"], start, end, all_day, loc, link,
                       "\n".join(b for b in bits if b), e.get("id"))
            ev.rrule = elfsight_rrule(e)
            out.append(ev)
        except Exception as x:  # noqa: BLE001
            print(f"  NVBA: skipped '{e.get('name')}': {x}", file=sys.stderr)
    return out


def elfsight_rrule(e):
    period = e.get("repeatPeriod", "noRepeat")
    if period == "noRepeat":
        return None
    freq = {"daily": "DAILY", "weekly": "WEEKLY", "monthly": "MONTHLY", "yearly": "YEARLY"}.get(
        e.get("repeatFrequency") if period == "custom" else period)
    if not freq:
        return None
    rule = f"FREQ={freq};INTERVAL={int(e.get('repeatInterval') or 1)}"
    days = e.get("repeatWeeklyOnDays") or []
    if freq == "WEEKLY" and days:
        rule += ";BYDAY=" + ",".join(d[:2].upper() for d in days)
    if e.get("repeatEnds") == "onDate" and e.get("repeatEndsDate"):
        rule += ";UNTIL=" + e["repeatEndsDate"][:10].replace("-", "") + "T235959Z"
    elif e.get("repeatEnds") == "afterOccurrences":
        rule += f";COUNT={int(e.get('repeatEndsOccurrences') or 1)}"
    return rule


DCR_BASE = "https://www.dcr.virginia.gov/state-parks/"
DCR_DATE = re.compile(
    r"(?P<m1>[A-Za-z]+)\.? (?P<d1>\d{1,2}), (?P<y1>\d{4})\.?\s*(?P<t1>\d{1,2}:\d{2} [ap]\.m\.)?"
    r"(?:\s*-\s*(?:(?P<m2>[A-Za-z]+)\.? (?P<d2>\d{1,2}), (?P<y2>\d{4})\.?\s*)?(?P<t2>\d{1,2}:\d{2} [ap]\.m\.)?)?")


def parse_dcr_page(page):
    out = []
    for block in re.split(r'<div class="an_event_wrapper">', page)[1:]:
        name = re.search(r'an_event_name"><a href="([^"]+)">(.*?)</a>', block, re.S)
        date = re.search(r'an_event_date">(.*?)</div>', block, re.S)
        park = re.search(r'an_event_park">(.*?)<span class="an_event_location">(.*?)</span>', block, re.S)
        desc = re.search(r'an_event_description">(.*?)</div><div class="an_event_read_more', block, re.S)
        if not (name and date):
            continue
        dtext = strip_tags(date.group(1)).replace("\n", " ")
        m = DCR_DATE.search(dtext)
        if not m:
            continue
        d1 = dt.date(int(m["y1"]), month_num(m["m1"]), int(m["d1"]))
        d2 = dt.date(int(m["y2"]), month_num(m["m2"]), int(m["d2"])) if m["m2"] else d1
        out.append(dict(
            url=urllib.parse.urljoin(DCR_BASE, html.unescape(name.group(1))),
            title=strip_tags(name.group(2)), d1=d1, d2=d2,
            t1=parse_clock(m["t1"]) if m["t1"] else None, t2=parse_clock(m["t2"]) if m["t2"] else None,
            park=strip_tags(park.group(1)) if park else "", where=strip_tags(park.group(2)) if park else "",
            desc=strip_tags(desc.group(1)) if desc else ""))
    return out


def dcr_listing(params):
    rows, page_no = [], 1
    while page_no <= 30:
        q = dict(params, start=TODAY.strftime("%m/%d/%Y"), end=HORIZON.strftime("%m/%d/%Y"))
        if page_no > 1:
            q["cp"] = page_no
        page = fetch(DCR_BASE + "events?" + urllib.parse.urlencode(q))
        got = parse_dcr_page(page)
        rows += got
        if not got or f"cp={page_no + 1}" not in page:
            break
        page_no += 1
        time.sleep(1)
    return rows


def dcr_to_event(r):
    if (r["d2"] - r["d1"]).days > 3:      # long-running exhibits, multi-month programs
        return None
    loc = ", ".join(filter(None, (r["where"], r["park"]))) + ", VA"
    if r["t1"]:
        start = dt.datetime.combine(r["d1"], r["t1"])
        end = dt.datetime.combine(r["d2"], r["t2"]) if r["t2"] else start + dt.timedelta(hours=1)
        if end <= start:
            end = start + dt.timedelta(hours=1)
        all_day = False
    else:
        start, end, all_day = r["d1"], r["d2"] + dt.timedelta(days=1), True
    short = r["park"].replace(" State Park", "")
    return Event("VA State Parks", f"{short}: {r['title']}", start, end, all_day, loc, r["url"],
                 r["desc"], r["url"])


def src_state_parks():
    out, seen = [], set()
    for park, pid in STATE_PARKS.items():
        for r in dcr_listing({"park": pid}):
            ev = dcr_to_event(r)
            if ev and r["url"] not in seen:
                seen.add(r["url"])
                out.append(ev)
    if STATEWIDE_KEYWORDS and NEARBY_PARKS:
        for r in dcr_listing({}):
            if r["url"] in seen or not BIRD_RE.search(r["title"] + " " + r["desc"]):
                continue
            if "*" not in NEARBY_PARKS and not any(p.lower() in r["park"].lower() for p in NEARBY_PARKS):
                continue
            ev = dcr_to_event(r)
            if ev:
                seen.add(r["url"])
                out.append(ev)
    return out


NPS_SHORT = {"prwi": "Prince William Forest", "gwmp": "GW Parkway", "mana": "Manassas Battlefield",
             "choh": "C&O Canal", "wotr": "Wolf Trap", "rocr": "Rock Creek", "fowa": "Fort Washington",
             "pisc": "Piscataway", "nace": "Natl Capital Parks-East"}


def src_nps():
    out = []
    all_parks = list(dict.fromkeys(NPS_PARKS + NPS_BIRDING_PARKS))
    if all_parks:   # one request for all parks (the free API key allows only so many per hour)
        page = 1
        while True:
            q = urllib.parse.urlencode({"parkCode": ",".join(all_parks), "pageSize": 200, "pageNumber": page,
                                        "dateStart": TODAY.isoformat(), "dateEnd": HORIZON.isoformat(),
                                        "api_key": NPS_API_KEY})
            d = json.loads(fetch("https://developer.nps.gov/api/v1/events?" + q, tries=2))
            for e in d.get("data", []):
                code = (e.get("sitecode") or "").lower()
                text = " ".join([e.get("title", ""), e.get("description", ""), " ".join(e.get("tags") or [])])
                if code not in NPS_PARKS and not BIRD_RE.search(text):
                    continue
                cancelled = set(e.get("cancelleddatelist") or [])
                t = (e.get("times") or [{}])[0]
                # The NPS event page; the park's own calendar and any registration link are listed too.
                info = "https://www.nps.gov/planyourvisit/event-details.htm?id=" + urllib.parse.quote(e.get("id", ""))
                extra = [f"Park calendar: https://www.nps.gov/{code}/planyourvisit/calendar.htm"]
                for k, label in (("infourl", "More info"), ("regresurl", "Registration")):
                    if e.get(k):
                        extra.append(f"{label}: {e[k]}")
                desc = "\n".join(filter(None, (strip_tags(e.get("description")), e.get("feeinfo"),
                                               strip_tags(e.get("regresinfo")), "\n".join(extra))))
                for day in sorted(set(e.get("dates") or [e.get("date")])):
                    if not day or day in cancelled:
                        continue
                    d0 = dt.date.fromisoformat(day)
                    if not (TODAY <= d0 <= HORIZON):
                        continue
                    if e.get("isallday") == "true" or not t.get("timestart"):
                        start, end, allday = d0, d0 + dt.timedelta(days=1), True
                    else:
                        start = dt.datetime.combine(d0, parse_clock(t["timestart"]))
                        end = dt.datetime.combine(d0, parse_clock(t["timeend"])) if t.get("timeend") else start + dt.timedelta(hours=1)
                        allday = False
                    short = NPS_SHORT.get(code, e.get("parkfullname") or code)
                    out.append(Event("NPS", f"{short}: {e['title']}", start, end, allday,
                                     e.get("location") or e.get("parkfullname", ""), info, desc,
                                     f"{e.get('id')}-{day}"))
            if page * 200 >= int(d.get("total") or 0):
                break
            page += 1
    return out


def src_fws():
    """FWS refuge pages link to their events at /event/...; read each one."""
    out = []
    for name, url in FWS_REFUGES.items():
        page = fetch(url)
        links = sorted(set(re.findall(r'href="(/event/[^"#?]+)"', page)))
        for path in links:
            ev_url = "https://www.fws.gov" + path
            try:
                ep = fetch(ev_url)
            except Exception as x:  # noqa: BLE001
                print(f"  FWS: could not read {ev_url}: {x}", file=sys.stderr)
                continue
            title = re.search(r"<h1[^>]*>(.*?)</h1>", ep, re.S)
            stamps = re.findall(r'datetime="(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z?)"', ep)
            if not (title and stamps):
                continue

            def to_local(s):
                t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
                if t.tzinfo:   # convert UTC to Eastern (approximate DST rule: Mar-Nov)
                    off = 4 if 3 <= t.month <= 10 or (t.month == 11 and t.day < 7) else 5
                    t = (t - dt.timedelta(hours=off)).replace(tzinfo=None)
                return t
            start = to_local(stamps[0])
            end = to_local(stamps[1]) if len(stamps) > 1 else start + dt.timedelta(hours=1)
            if start.date() < TODAY:
                continue
            out.append(Event("FWS", f"Occoquan Bay NWR: {strip_tags(title.group(1))}", start, end, False,
                             name, ev_url, "", ev_url))
    return out


def src_audubon():
    out, page_no = [], 0
    while page_no < 20:
        url = AUDUBON_URL + (f"&page={page_no}" if page_no else "")
        page = fetch(url)
        cards = re.split(r'<div data-component-id="nas_events:event-card"', page)[1:]
        if not cards:
            break
        for c in cards:
            link = re.search(r'<a href="([^"]+)" class="card-link"', c)
            title = re.search(r'event-card-item-title">(.*?)</div>', c, re.S)
            mon = re.search(r'event-month"><span>(\w+)', c)
            day = re.search(r'event-day"><span>(\d+)', c)
            tm = re.search(r'event-time">(.*?)</div>', c, re.S)
            center = re.search(r'event-card-item-center">(.*?)</div>', c, re.S)
            where = re.search(r'event-card-item-location[^>]*>(.*?)</div>', c, re.S)
            if not (link and title and mon and day):
                continue
            m = month_num(mon.group(1))
            year = TODAY.year + (1 if m < TODAY.month - 1 else 0)   # cards show no year
            d0 = dt.date(year, m, int(day.group(1)))
            times = re.findall(r"\d{1,2}:\d{2}\s*[AaPp]\.?[Mm]", strip_tags(tm.group(1)) if tm else "")
            if times:
                start = dt.datetime.combine(d0, parse_clock(times[0]))
                end = dt.datetime.combine(d0, parse_clock(times[1])) if len(times) > 1 else start + dt.timedelta(hours=1)
                allday = False
            else:
                start, end, allday = d0, d0 + dt.timedelta(days=1), True
            href = html.unescape(link.group(1))
            href = urllib.parse.urljoin("https://www.audubon.org/", href)
            org = strip_tags(center.group(1)) if center else "Audubon"
            out.append(Event("Audubon", f"Audubon: {strip_tags(title.group(1))}", start, end, allday,
                             strip_tags(where.group(1)) if where else "", href,
                             org, href))
        if f"page={page_no + 1}" not in page:
            break
        page_no += 1
        time.sleep(1)
    return out


FAIRFAX_BASE = "https://www.fairfaxcounty.gov"


def src_fairfax():
    """Fairfax County Park Authority calendar: list pages, then each bird-related event's own page."""
    if not FAIRFAX_PARKS:
        return []
    candidates = {}
    for page_no in range(0, 40):
        page = fetch(f"{FAIRFAX_BASE}/parks/park-events-calendar?park-events-calendar=&page={page_no}")
        rows = re.findall(r'calendar-title"><a href="(/parks/[^"]+)"[^>]*>(.*?)</a>.*?'
                          r'calendar-description">(.*?)</div>', page, re.S)
        if not rows:
            break
        for href, title, snippet in rows:
            m = re.search(r"/(\d{2})(\d{2})(\d{2})$", href)
            if m and BIRD_RE.search(strip_tags(title) + " " + strip_tags(snippet)):
                day = dt.date(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)))
                if TODAY <= day <= HORIZON:
                    summary = re.sub(r"^\d{1,2}:\d{2}\s*[AP]M,\s*", "", strip_tags(snippet)).rstrip("?").strip()
                    candidates[href] = (strip_tags(title), summary)
        if f"page={page_no + 1}" not in page:
            break
        time.sleep(1)
    out = []
    for href, (title, summary) in candidates.items():
        url = FAIRFAX_BASE + href
        try:
            ep = fetch(url)
        except Exception as x:  # noqa: BLE001
            print(f"  Fairfax: could not read {url}: {x}", file=sys.stderr)
            continue
        time.sleep(1)
        s = re.search(r'class="hidden startDate">\s*([\d\-T:]+)', ep)
        e = re.search(r'class="hidden endDate">\s*([\d\-T:]+)', ep)
        if not s:
            continue
        start = dt.datetime.fromisoformat(s.group(1))
        end = dt.datetime.fromisoformat(e.group(1)) if e else start + dt.timedelta(hours=1)
        # The county sometimes types "am" for "pm" (e.g. "4:15 am to 6:15 pm").
        if start.hour < 6 and (end - start) > dt.timedelta(hours=8) and start + dt.timedelta(hours=12) < end:
            start += dt.timedelta(hours=12)
        if end <= start or (end - start).days > 1:
            end = start + dt.timedelta(hours=1)
        loc = re.search(r'event_location_address">(.*?)</div>\s*</div>', ep, re.S)
        loc = ", ".join(x.strip() for x in strip_tags(loc.group(1)).split("\n") if x.strip()) if loc else ""
        loc = loc.replace(" Location,", ",")
        park = re.search(r'<a href="/parks/[^"]+">([^<]+)</a>\s*</li>\s*<li\s+class="active', ep)
        park = park.group(1).strip() if park else "Fairfax County Parks"
        price = re.search(r'event_cost value">(.*?)</div>', ep, re.S)
        desc = "\n".join(filter(None, ((summary + "...") if summary else "",
                                       ("Price: " + strip_tags(price.group(1))) if price else "")))
        out.append(Event("Fairfax County Parks", f"{park.replace(' Park', '')}: {title}", start, end, False,
                         loc or park, url, desc, url))
    return out


SOURCES = [
    ("Northern Virginia Bird Alliance", src_nvba),
    ("Virginia State Parks", src_state_parks),
    ("National Park Service", src_nps),
    ("Fairfax County Parks", src_fairfax),
    ("Fish & Wildlife Service", src_fws),
    ("National Audubon (Virginia)", src_audubon),
]

# ------------------------------------------------------------------- output --

VTIMEZONE = """BEGIN:VTIMEZONE
TZID:America/New_York
BEGIN:DAYLIGHT
TZOFFSETFROM:-0500
TZOFFSETTO:-0400
TZNAME:EDT
DTSTART:19700308T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:-0400
TZOFFSETTO:-0500
TZNAME:EST
DTSTART:19701101T020000
RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU
END:STANDARD
END:VTIMEZONE"""


def esc(s):
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def fold(line):
    b = line.encode("utf-8")
    if len(b) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += e
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def fmt(v):
    if isinstance(v, dt.datetime):
        return ";TZID=America/New_York:" + v.strftime("%Y%m%dT%H%M%S")
    return ";VALUE=DATE:" + v.strftime("%Y%m%d")


def write_ics(events, path):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//birding-calendar//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:" + esc(CALENDAR_NAME), "X-WR-TIMEZONE:America/New_York",
             "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H"]
    lines += VTIMEZONE.split("\n")
    for e in events:
        lines += ["BEGIN:VEVENT", "UID:" + e.uid, "DTSTAMP:" + now,
                  "DTSTART" + fmt(e.start), "DTEND" + fmt(e.end or e.start),
                  "SUMMARY:" + esc(e.title), "CATEGORIES:" + esc(e.source)]
        if getattr(e, "rrule", None):
            lines.append("RRULE:" + e.rrule)
        if e.location:
            lines.append("LOCATION:" + esc(e.location))
        if e.url:
            lines.append("URL:" + e.url)
        if e.description:
            lines.append("DESCRIPTION:" + esc(e.description[:3000]))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(fold(l) for l in lines) + "\r\n")


def main():
    events, failed = [], []
    for label, fn in SOURCES:
        try:
            got = fn()
            # keep only upcoming events (recurring NVBA events are kept as long as the series is live)
            got = [e for e in got if TODAY <= e.day <= HORIZON or getattr(e, "rrule", None)]
            print(f"{label}: {len(got)} upcoming events")
            events += got
        except Exception as x:  # noqa: BLE001
            failed.append(label)
            print(f"{label}: FAILED ({x})", file=sys.stderr)
    if len(failed) == len(SOURCES):
        sys.exit("Every source failed; leaving the existing calendar file untouched.")
    events.sort(key=lambda e: (e.day, e.title))
    write_ics(events, OUTPUT_FILE)
    print(f"\nWrote {len(events)} events to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
