#!/usr/bin/env python3
"""Builds _data/sport_week.yml: the big live sport on Irish TV and streaming
services for the next seven days (Friday to Thursday).

Run by .github/workflows/weekly-sport-guide.yml every Thursday. It opens a pull
request, so nothing goes live until you've checked it and merged.

The listings then get the same claims check as draft posts (fact_check.py):
every line is checked against the Irish Times guide and official sources, and
flagged lines and missing big events go back for correction, up to
SPORT_MAX_CHECKS checks. Lines still wrong after the last check are taken out.
The PR shows the check's results above the social drafts.

Uses Claude with web search and web fetch. The main source is the Irish Times
weekly TV guide (published Sundays, Monday to Sunday), which covers Friday to
Sunday; the days after that come from broadcaster schedules, GAA/IRFU/FAI
fixture lists and club announcements. Needs the ANTHROPIC_API_KEY repo secret (already used by the daily
post workflow).

Usage:
    python scripts/generate_sport_week.py              # week starting next Friday (this Friday if run on a Friday or Saturday)
    python scripts/generate_sport_week.py 2026-10-02   # week starting on that date
"""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_facts  # noqa: E402

OUT = Path("_data/sport_week.yml")

# The same claims check the draft posts get (scripts/fact_check.py): check,
# send the flagged lines back for correction, check again. Lines still wrong
# after the last check are taken out; unconfirmed ones stay, flagged in the PR.
SPORT_MAX_CHECKS = 3
TZ_NOTE = "Irish time (Europe/Dublin)"

SPORTS = ["GAA", "Rugby", "Football", "Golf", "Racing", "Boxing", "Cricket",
          "Tennis", "Motorsport", "Athletics", "Cycling", "Other"]

HEADER = """# "Sport on TV this week" data, shown on /sport-on-tv/.
# Written every Thursday by scripts/generate_sport_week.py (GitHub Action
# "Weekly Sport Guide"), which opens a pull request for you to check.
# Leave events empty to show the "coming soon" message.
"""


class _WeekDumper(yaml.SafeDumper):
    """Quotes every HH:MM time. PyYAML only quotes times from 10:00 up, and
    Jekyll's YAML reads an unquoted 04:00 as a number (the page showed
    "240.0" for the 2026 Las Vegas Grand Prix)."""


def _represent_str(dumper, s):
    style = "'" if re.fullmatch(r"\d{1,2}:\d{2}", s) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", s, style=style)


_WeekDumper.add_representer(str, _represent_str)


def dump_week(data):
    """The text of _data/sport_week.yml. Use this for hand edits too."""
    return HEADER + yaml.dump(data, Dumper=_WeekDumper, sort_keys=False, allow_unicode=True, width=200)


def week_range(argv):
    if len(argv) > 1:
        start = dt.date.fromisoformat(argv[1])
    else:
        today = dt.date.today()
        if today.weekday() in (4, 5):
            # Friday or Saturday: GitHub started Thursday's scheduled run late
            # (on 4 Dec 2026 it ran 23 hours late). Cover the week that began
            # this Friday, not the one after it.
            start = today - dt.timedelta(days=today.weekday() - 4)
        else:
            start = today + dt.timedelta(days=(4 - today.weekday()) % 7)
    return start, start + dt.timedelta(days=6)


IRISH_TIMES_GUIDE = ("https://www.irishtimes.com/sport/{d:%Y/%m/%d}/three-sporting-events-"
                     "to-watch-this-week-your-handy-guide-to-sport-on-television/")


def irish_times_guides(start):
    """URLs of the Irish Times weekly TV guides that can cover this week.

    The guide is published each Sunday and lists Monday to Sunday. The one
    from the Sunday before `start` covers Friday to Sunday; the next one
    (Monday onwards) usually isn't published yet when this runs on Thursday."""
    sunday = start - dt.timedelta(days=(start.weekday() + 1) % 7)
    return [IRISH_TIMES_GUIDE.format(d=sunday),
            IRISH_TIMES_GUIDE.format(d=sunday + dt.timedelta(days=7))]


def build_prompt(start, end):
    guide_now, guide_next = irish_times_guides(start)
    return f"""You are compiling a weekly "Sport on TV" listing for an Irish website
about LEGAL streaming. Find the notable live sport that viewers in the Republic
of Ireland can watch between {start:%A %d %B %Y} and {end:%A %d %B %Y}
inclusive, and where to watch each one legally.

MAIN SOURCE: the Irish Times weekly guide "Three sporting events to watch this
week: Your handy guide to sport on television". It lists every day's live sport
with Irish times and the channels Irish viewers get.
1. First, use web_fetch on this week's guide: {guide_now}
   Also try next week's guide, which may not be published yet: {guide_next}
   If a URL fails, web_search for the guide's title on irishtimes.com and fetch
   the right week's article.
2. For every day the guide covers, take each event's date, time and channel
   from the guide, and use the guide's URL as its "source". Only change a
   detail if an official source fetched in this run (the broadcaster, the
   governing body or the club) says otherwise.
3. Pick the events Irish viewers care most about from the guide. Leave out
   minor items (highlights shows, snooker sessions, US sports, lower-league
   English football) unless the week is quiet.
4. For days the guide doesn't cover (usually Monday onwards), research with web
   search and web fetch: broadcaster schedules (RTÉ, Virgin Media Television,
   TG4, Premier Sports, Sky Sports, TNT Sports), GAA/IRFU/FAI fixture lists,
   club announcements for cup and European games. Midweek cup and European
   matches are easy to miss, so check them.
   To read a page on fai.ie, irishrugby.ie, gaa.ie, rte.ie,
   virginmediatelevision.ie, virginmedia.ie or tg4.ie, use fetch_official_page
   if web_fetch fails or the page looks empty.
5. DAZN (boxing and Serie A), which the Irish Times guide rarely lists:
   - Boxing: the week's headline fight night on DAZN, if there is one, from
     the Irish Times guide or the promoter's own site (Matchroom, Queensberry,
     Top Rank, Golden Boy and others), which names DAZN as the broadcaster.
     Don't fetch dazn.com pages (DAZN's affiliate terms forbid scraping its
     sites). Only big cards (world titles, Irish fighters, pay-per-views); at
     most two a week.
   - Serie A: at most two of the week's biggest games (for example games
     between top-six clubs), with the date and kick-off from Lega Serie A
     (legaseriea.it; its times are Italian time, so take off one hour for Irish
     time). Our checked facts say DAZN shows every Serie A game in Ireland, so
     use "DAZN" as the broadcaster and the Lega Serie A page as the source.
     Leave out Saturday games kicking off between 14:45 and 17:15 Irish time:
     they fall in the blackout and can't be shown live in full.
   - For any DAZN event, "watch" must start with "DAZN" (e.g. "DAZN" or
     "DAZN (pay-per-view)"), and "free" is false.

Cover, where there is anything on: GAA (football, hurling, camogie, ladies
football, club championships), Ireland rugby internationals, URC games with
Leinster/Munster/Ulster/Connacht, Champions Cup, Ireland football
internationals, League of Ireland, Premier League, Champions League, Europa
League, major golf with Irish players, major horse racing meetings, big boxing
nights with Irish fighters, and any other major event Irish viewers care about.
Aim for 10-25 of the most important events, not every match.

Rules:
- Only list an event if you found a current source for its date AND for the
  broadcaster/streaming service showing it in Ireland. Irish rights often differ
  from the UK: check Irish sources (RTÉ, Virgin Media Television, TG4, Premier
  Sports, Sky Sports, TNT Sports, GAA+, LOITV, NOW, Prime Video, DAZN).
- If you can confirm the event and date but not the Irish broadcaster, leave it out.
- Times are {TZ_NOTE}, 24-hour HH:MM. Use "TBC" if the time isn't confirmed.
- "free" is true only when the event is on a free-to-air channel or free app
  (RTÉ, Virgin Media One/Two, TG4, RTÉ Player, Virgin Media Play, TG4 Player).
- Never mention VPNs, unofficial streams or anything unlicensed.
- "sport" must be one of: {", ".join(SPORTS)}.
- Use each competition's name exactly as the source gives it this year.
  Competitions get renamed (Ireland's November rugby in 2026 is the Nations
  Championship, not the Autumn Nations Series), so never fill a name in from
  memory.
- Always include Ireland's senior internationals in the window (men's and
  women's football and rugby): check the FAI and IRFU fixture lists for every
  day, including the days after Sunday.

OUR CHECKED FACTS (checked on the rights holders' own pages; they win):
{site_facts.facts_for_prompt()}

Return ONLY a JSON object between <json> and </json> tags, no commentary:
<json>
{{"events": [
  {{"date": "YYYY-MM-DD", "time": "HH:MM", "sport": "GAA",
    "event": "Kilkenny v Galway", "competition": "Leinster Senior Hurling Championship",
    "watch": "RTÉ 2 and RTÉ Player", "free": true,
    "source": "https://... the page confirming the broadcaster"}}
]}}
</json>"""


def call_claude(prompt):
    """Run the research conversation (following pause_turn) and return all its text."""
    tools = [
        {"type": "web_search_20250305", "name": "web_search", "max_uses": 15},
        # DAZN's affiliate terms forbid scraping its sites: never fetch dazn.com.
        {"type": "web_fetch_20250910", "name": "web_fetch", "max_uses": 10,
         "max_content_tokens": 30000, "blocked_domains": ["dazn.com"]},
    ]
    from fact_check import OFFICIAL_FETCH_TOOL, answer_official_fetches
    from generate_social import MODEL, post_messages
    tools.append(OFFICIAL_FETCH_TOOL)
    messages = [{"role": "user", "content": prompt}]
    text = []
    for _ in range(12):
        data = post_messages({"model": MODEL, "max_tokens": 16000,
                              "tools": tools, "messages": messages}, "sport listings", cache=True)
        content = data.get("content", [])
        text += [b.get("text", "") for b in content if b.get("type") == "text"]
        for b in content:
            if b.get("type") == "web_fetch_tool_result":
                url = ((b.get("content") or {}).get("url")) or "?"
                print(f"Fetched: {url}")

        stop_reason = data.get("stop_reason")
        if stop_reason == "max_tokens":
            print(
                "WARNING: response hit max_tokens before finishing -- the model "
                "likely got cut off mid-research, before writing the final JSON. "
                "If this keeps happening, raise max_tokens further or reduce "
                "web_search / web_fetch max_uses."
            )
        if stop_reason == "tool_use":
            # fetch_official_page: this script reads the official page itself.
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content": answer_official_fetches(content)})
            continue
        if stop_reason != "pause_turn":
            break
        # Long research turns pause; send the reply back so it can carry on.
        messages.append({"role": "assistant", "content": content})

    return "".join(text)
 

def parse_events(raw, start, end, fatal=True):
    m = re.search(r"<json>\s*(\{.*\})\s*</json>", raw, re.S) or re.search(r"(\{\s*\"events\".*\})", raw, re.S)
    if not m:
        if not fatal:
            raise ValueError("no JSON in the reply")
        sys.exit("No JSON found in the response:\n" + raw[:2000])
    events = json.loads(m.group(1)).get("events", [])

    clean, dropped = [], []
    for e in events:
        try:
            d = dt.date.fromisoformat(str(e["date"]))
        except (KeyError, ValueError):
            dropped.append((e, "bad date"))
            continue
        if not start <= d <= end:
            dropped.append((e, "outside the week"))
            continue
        missing = [k for k in ("event", "competition", "watch", "source") if not str(e.get(k, "")).strip()]
        if missing:
            dropped.append((e, "missing " + ", ".join(missing)))
            continue
        if not str(e["source"]).startswith("http"):
            dropped.append((e, "source is not a link"))
            continue
        text = " ".join(str(v) for v in e.values()).lower()
        if "vpn" in text or "iptv" in text:
            dropped.append((e, "mentions VPN/IPTV"))
            continue
        time = str(e.get("time", "TBC")).strip()
        if not re.fullmatch(r"\d{2}:\d{2}", time):
            time = "TBC"
        sport = e.get("sport") if e.get("sport") in SPORTS else "Other"
        clean.append({
            "date": d,
            "time": time,
            "sport": sport,
            "event": str(e["event"]).strip(),
            "competition": str(e["competition"]).strip(),
            "watch": str(e["watch"]).strip(),
            "free": bool(e.get("free")),
            "source": str(e["source"]).strip(),
        })

    clean.sort(key=lambda x: (x["date"], x["time"] if x["time"] != "TBC" else "99:99"))
    for e, why in dropped:
        print(f"Dropped ({why}): {e}")
    return clean


def revise_prompt(events, flagged, missing, start, end):
    from fact_check import listing_lines, _claim_lines_sport
    return f"""You compiled the "Sport on TV" listings below for an Irish website about
LEGAL streaming ({start:%A %d %B %Y} to {end:%A %d %B %Y}, Irish time). A fact
check flagged some lines and found big events that are missing.

Fix them, using web search and web fetch on the Irish Times weekly TV guide,
the broadcasters' own schedules and the governing bodies' fixture pages (use
fetch_official_page for fai.ie, irishrugby.ie, gaa.ie, rte.ie,
virginmediatelevision.ie, virginmedia.ie and tg4.ie if web_fetch fails):
- A line marked wrong: correct it as the note says, if a source you fetch
  confirms the correction; otherwise leave the line out.
- A line marked unconfirmed: confirm it and keep it, correct it, or leave it
  out if no official source or Irish Times guide supports it.
- A missing event: add it if you can confirm its date and Irish channel.
- Keep every other line exactly as it is, with its source.
Use competition names exactly as the source gives them. Never mention VPNs,
unofficial streams or anything unlicensed. "free" is true only for RTÉ, Virgin
Media One/Two, TG4 and their free apps. "sport" is one of: {", ".join(SPORTS)}.

FLAGGED:
{_claim_lines_sport(flagged)}

MISSING:
{chr(10).join(f"- {m['date']} {m['time']} {m['event']} ({m['competition']}) on {m['watch']} -- {m['source']}" for m in missing) or "(none)"}

CURRENT LISTINGS:
{listing_lines(events)}

OUR CHECKED FACTS:
{site_facts.facts_for_prompt()}

Return the whole corrected list ONLY as a JSON object between <json> and
</json> tags, in the same format as before:
<json>
{{"events": [
  {{"date": "YYYY-MM-DD", "time": "HH:MM", "sport": "GAA",
    "event": "Kilkenny v Galway", "competition": "Leinster Senior Hurling Championship",
    "watch": "RTÉ 2 and RTÉ Player", "free": true,
    "source": "https://... the page confirming the broadcaster"}}
]}}
</json>"""


def build_social(week_label, events):
    """X, WhatsApp and match-day drafts. Failure is non-fatal: {} means none."""
    try:
        from generate_social import generate_sport_social
        return generate_sport_social(week_label, events)
    except Exception as exc:
        print(f"Sport social generation skipped: {exc}")
        return {}


def run_sport_check(events, social, start, end):
    """One sport check, tried twice. None if both attempts fail."""
    from fact_check import check_sport_week
    for attempt in (1, 2):
        try:
            result = check_sport_week(events, social, start, end, irish_times_guides(start))
            if result["claims"]:
                return result
            reason = "no claims came back"
        except Exception as exc:
            reason = " ".join(str(exc).split())[:150]
        print(f"Sport check attempt {attempt} failed: {reason}")
    return None


def check_and_correct(events, week_label, start, end):
    """Check, correct and check again (SPORT_MAX_CHECKS times at most).
    Returns (events, social, PR section markdown)."""
    from fact_check import format_markdown
    basis = ("Checked against the Irish Times weekly TV guide, the broadcasters' own "
             "schedules and the governing bodies' fixture pages.")
    social = build_social(week_label, events)
    result, first, checks = None, None, 0
    # The listing, drafts and result of the last check that ran. If a later
    # check fails, the PR shows these rather than nothing: on 19 Nov 2026 the
    # API credit ran out after check 2 and its result (4 wrong) was thrown away.
    checked = None
    for check_no in range(1, SPORT_MAX_CHECKS + 1):
        result = run_sport_check(events, social, start, end)
        if result is None:
            break
        checks = check_no
        checked = (events, social, result)
        first = first or result["counts"]
        flagged = [c for c in result["claims"] if c["status"] != "ok"]
        print(f"Check {check_no}: {result['summary']} {len(result['missing'])} missing.")
        if (not flagged and not result["missing"]) or check_no == SPORT_MAX_CHECKS:
            break
        # A failed correction leaves the list as this check saw it, so stop
        # here: checking the same list again would only cost more.
        try:
            raw = call_claude(revise_prompt(events, flagged, result["missing"], start, end))
            revised = parse_events(raw, start, end, fatal=False)
        except Exception as exc:
            print(f"Correction {check_no} failed: {exc}")
            break
        if len(revised) < 3:
            print(f"Correction {check_no} left only {len(revised)} events; keeping the previous list.")
            break
        events = revised
        social = build_social(week_label, events)
        print(f"Correction {check_no} done: {len(events)} events.")

    if checked is None:
        section = ("### 🔎 Fact check\n\n> ⚠️ **The fact check couldn't run this week.** "
                   "Check every date, time, channel and competition name by hand (click each source link).")
        return events, social, section
    fell_back = result is None
    if fell_back:
        print(f"Check {checks + 1} couldn't run; using the listings check {checks} saw.")
    events, social, result = checked

    # Never publish a line the last check found wrong.
    wrong_items = {c["item"] for c in result["claims"] if c["where"] == "listing" and c["status"] == "wrong"}
    removed = [e for i, e in enumerate(events, 1) if i in wrong_items]
    if removed:
        events = [e for i, e in enumerate(events, 1) if i not in wrong_items]
        for e in removed:
            print(f"Removed (still wrong after {checks} checks): {e['event']}")
        social = build_social(week_label, events)
    claims = [c for c in result["claims"] if not (c["where"] == "listing" and c["status"] == "wrong")]

    note = (f"Checked {checks} time{'s' if checks > 1 else ''}"
            + (f"; the first check found {first['wrong']} wrong and {first['unconfirmed']} unconfirmed."
               if checks > 1 else "."))
    if fell_back:
        note += (f" Corrections made after check {checks} couldn't be checked again, so they were "
                 f"dropped: these are the listings check {checks} saw.")
    section = format_markdown(claims, note, basis)
    if removed:
        section += ("\n\n**Taken out (still wrong after the last check):**\n"
                    + "\n".join(f"- {e['date']} {e['time']} {e['event']} ({e['competition']}), {e['watch']}"
                                 for e in removed))
    if result["missing"]:
        section += ("\n\n**Possibly missing (add by hand if right):**\n"
                    + "\n".join(f"- {m['date']} {m['time']} {m['event']} ({m['competition']}), "
                                 f"{m['watch']}: {m['source']}" for m in result["missing"]))
    if removed:
        section += ("\n\nThe social drafts below were written after the corrections, so they "
                    "weren't checked again: compare them with the listings.")
    return events, social, section


def _print_usage():
    from generate_social import usage_summary
    summary = usage_summary()
    if summary:
        print("\n" + summary)


def main():
    import atexit
    atexit.register(_print_usage)   # the log shows the run's API use even if it stops early
    start, end = week_range(sys.argv)
    print(f"Building sport listings for {start} to {end}")
    raw = call_claude(build_prompt(start, end))
    events = parse_events(raw, start, end)
    if len(events) < 3:
        sys.exit(f"Only {len(events)} usable events found; not overwriting {OUT}. Response was:\n{raw[:3000]}")

    week_label = f"{start:%-d %b} to {end:%-d %b %Y}"
    events, social, fact_section = check_and_correct(events, week_label, start, end)
    if len(events) < 3:
        sys.exit(f"Only {len(events)} events left after the fact check; not overwriting {OUT}.")

    data = {
        "week_start": start,
        "week_end": end,
        "generated": dt.date.today(),
        "events": events,
    }
    OUT.write_text(dump_week(data), encoding="utf-8")
    print(f"Wrote {len(events)} events to {OUT}")

    from generate_social import usage_summary, write_multiline_output
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write(f"week_label={week_label}\n")
            fh.write(f"event_count={len(events)}\n")
    write_multiline_output(gh_out, "fact_check", fact_section)
    if not gh_out:
        print(fact_section)
    for key in ("x_post", "whatsapp_msg", "matchday_msg", "matchday_day"):
        write_multiline_output(gh_out, key, social.get(key, ""))
    write_multiline_output(gh_out, "api_usage", usage_summary())


if __name__ == "__main__":
    main()
