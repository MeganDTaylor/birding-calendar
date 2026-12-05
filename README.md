# Birding Events Calendar

Collects upcoming events from these sources into one calendar file, `birding-events.ics`:

| Source | What's included |
|---|---|
| Northern Virginia Bird Alliance | Every event on their Classes & Events page |
| Virginia State Parks | Every event at Mason Neck and Leesylvania, plus bird-related events at nearby parks (Widewater, Sky Meadows, Sweet Run, and others) |
| Prince William Forest Park | Every event from the National Park Service events system |
| Other National Park sites nearby | Bird-related events at GW Parkway (Great Falls, Dyke Marsh, Turkey Run), Manassas, C&O Canal, Wolf Trap, Rock Creek, and others |
| Fairfax County Parks | Bird-related events at any county park (Huntley Meadows, Riverbend, Burke Lake, Hidden Oaks, and others) |
| Occoquan Bay NWR | Events linked from the refuge's page on fws.gov |
| National Audubon | In-person Virginia events on audubon.org |

Event titles begin with the park or group, for example "Mason Neck: Eagle Watch" or "GW Parkway: Bird Walk at Great Falls Park". Every event's description starts with "Event page:" and a link to the original listing.

## Run it on your own computer
```
python birding_calendar.py
```
This writes `birding-events.ics`. Double-click that file, or import it into your calendar app, to add the events once. An imported file is a snapshot and does not update.

## Keep it updated automatically (subscribe)
The `.github/workflows/update-calendar.yml` file has GitHub refresh the calendar twice a day for free. Put this folder in a **public** GitHub repository, then subscribe your calendar to:

```
https://raw.githubusercontent.com/<your-github-name>/<repo-name>/main/birding-events.ics
```

In **Google Calendar**, go to Settings, then Add calendar, then From URL, and paste the address above. Google checks for changes every few hours.

## Settings
These are at the top of `birding_calendar.py`:
- `STATE_PARKS`: parks where every event is included.
- `NEARBY_PARKS` / `STATEWIDE_KEYWORDS`: other parks, included only for bird-related events.
- `NPS_PARKS`: National Park Service park codes. `gwmp` adds George Washington Memorial Parkway, which includes the weekly Great Falls bird walks.
- `NPS_API_KEY`: get a free key at https://www.nps.gov/subjects/developer/get-started.htm. On GitHub, store it under Settings, then Secrets and variables, then Actions, as a secret named `NPS_API_KEY`. Without a key, the program uses the shared, rate-limited "DEMO_KEY".
