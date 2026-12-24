"""Sports calendars of NEXORA. Reads three open sources and writes one small text file for each league.
A file is replaced only when the new one passes every check, so a broken source never reaches the TV."""
import csv, datetime as dt, io, json, os, re, sys, urllib.request
from zoneinfo import ZoneInfo

import fights

RAW = "https://raw.githubusercontent.com/"
SOURCES = {
    "nba": RAW + "ismayc/nba-schedule/main/src/data/schedule.js",
    "nfl": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv",
    "nhl": RAW + "nightlydata-official/nhl-analytics-open-data/main/data/schedule.csv",
}
TEAMS = {
    "nba": "ATL BOS BKN CHA CHI CLE DAL DEN DET GS HOU IND LAC LAL MEM MIA MIL MIN NO NY OKC ORL PHI PHX POR SAC SA TOR UTAH WSH".split(),
    "nfl": "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split(),
    "nhl": "ANA BOS BUF CGY CAR CHI COL CBJ DAL DET EDM FLA LAK MIN MTL NSH NJD NYI NYR OTT PHI PIT SJS SEA STL TBL TOR UTA VAN VGK WSH WPG".split(),
}
FEWEST = {"nba": 1100, "nfl": 250, "nhl": 1200}
# The channels that NEXORA can recognise in a playlist.
NETWORKS = set("ABC|ESPN|NBC|NBCSN|Peacock|Prime Video|NBA TV|NBA League Pass|KJZZ-TV|Spectrum Sports Net|ClipperVision|BlazerVision|MNMT|Suns Live".split("|"))
NATIONAL = {"ABC", "ESPN", "NBC", "NBCSN", "Peacock", "Prime Video", "NBA TV"}
UTC = dt.timezone.utc
EAST = ZoneInfo("America/New_York")


def minutes(moment):
    return int(moment.timestamp()) // 60


def utc(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def networks(names):
    kept = [n for n in names if n in NETWORKS]
    # A game that no national network has is on League Pass, though the source does not always say so.
    if not NATIONAL & set(kept) and "NBA League Pass" not in kept:
        kept.append("NBA League Pass")
    return ",".join(kept)


def nba(text):
    body = text[re.search(r"GAMES\s*=\s*\[", text).end():]
    body = body[:re.search(r"\n\s*\]", body).start()].rstrip().rstrip(",")
    games = json.loads("[" + body + "]")
    for g in games:
        if g.get("home") in TEAMS["nba"] and g.get("away") in TEAMS["nba"] and g.get("tip"):
            yield minutes(utc(g["tip"])), g["away"], g["home"], networks(g.get("broadcast") or [])


def nfl(text):
    rows = list(csv.DictReader(io.StringIO(text)))
    seasons = {}
    for r in rows:
        seasons.setdefault(int(r["season"]), []).append(r)
    season = seasons[max(s for s, games in seasons.items() if len(games) >= FEWEST["nfl"])]
    # The last week is published with one same hour for every game until the league decides them.
    weeks = {}
    for r in season:
        weeks.setdefault(r["week"], []).append((r["gameday"], r["gametime"]))
    undecided = {w for w, at in weeks.items() if len(at) >= 14 and len(set(at)) == 1}
    for r in season:
        if r["home_team"] in TEAMS["nfl"] and r["away_team"] in TEAMS["nfl"]:
            clock = r["gametime"] or "13:00"
            at = dt.datetime.fromisoformat(r["gameday"] + "T" + clock).replace(tzinfo=EAST)
            yield minutes(at), "nfl." + r["away_team"], "nfl." + r["home_team"], "" if r["gametime"] and r["week"] not in undecided else "TBD"


def nhl(text):
    for r in csv.DictReader(io.StringIO(text)):
        if r["game_type"] in ("2", "3") and r["home"] in TEAMS["nhl"] and r["away"] in TEAMS["nhl"] and r["start_utc"]:
            yield minutes(utc(r["start_utc"])), "nhl." + r["away"], "nhl." + r["home"], ""


READERS = {"nba": nba, "nfl": nfl, "nhl": nhl}


def lines_of(text):
    return [l for l in text.splitlines() if l and not l.startswith("#")]


def build(league, text, now):
    games = sorted(set(READERS[league](text)))
    if len(games) < FEWEST[league]:
        raise ValueError(f"only {len(games)} games")
    if len({t for g in games for t in g[1:3]}) != len(TEAMS[league]):
        raise ValueError("a team is missing")
    if any(g[1] == g[2] for g in games) or games[-1][0] - games[0][0] > 330 * 1440:
        raise ValueError("impossible games")
    return [f"{a}|{b}|{c}|{d}" for a, b, c, d in games]


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "NEXORA-calendars"})
    with urllib.request.urlopen(request, timeout=60) as answer:
        return answer.read(20_000_000).decode("utf-8")


def main():
    now = dt.datetime.now(UTC)
    failed = []
    for league, url in SOURCES.items():
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calendars", league + ".txt")
        try:
            lines = build(league, fetch(url), now)
            old = lines_of(open(path, encoding="utf-8").read()) if os.path.exists(path) else []
            if lines == old:
                print(league, "unchanged", len(lines))
                continue
            with open(path, "w", encoding="utf-8", newline="\n") as out:
                out.write(f"#nexora 1 {league} {len(lines)} {minutes(now)}\n" + "\n".join(lines) + "\n")
            print(league, "updated", len(lines))
        except Exception as problem:  # the last good file stays
            failed.append(league)
            print(league, "kept as it was:", problem)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calendars", "fights.txt")
    try:
        lines = fights.collect(now.date(), "--offline" not in sys.argv)
        old = lines_of(open(path, encoding="utf-8").read()) if os.path.exists(path) else []
        # Wikipedia may be out for a while: pictures already found are not lost for that.
        if sum("upload.wikimedia.org" in l for l in lines) < sum("upload.wikimedia.org" in l for l in old) // 2:
            print("fights kept as it was: too few pictures")
        elif lines != old:
            with open(path, "w", encoding="utf-8", newline="\n") as out:
                out.write(f"#nexora 1 fights {len(lines)} {minutes(now)}\n" + "\n".join(lines) + "\n")
            print("fights updated", len(lines))
        else:
            print("fights unchanged", len(lines))
    except Exception as problem:
        print("fights kept as it was:", problem)
    sys.exit(1 if len(failed) == len(SOURCES) else 0)


if __name__ == "__main__":
    main()
