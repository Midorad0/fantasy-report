"""Einmalig: Wie hinterlegt ESPN All-Star-Woche, Playoffs und Saisonende?"""
import datetime as dt, json, os, re, requests
from collections import defaultdict
import report
lid, s2, swid = report.zugang()
ck = {"espn_s2": s2, "SWID": swid}
B = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba"
def hol(url, params=None, filt=None):
    h = {"x-fantasy-filter": json.dumps(filt)} if filt else {}
    r = requests.get(url, params=params, headers=h, cookies=ck, timeout=30)
    try: return r.status_code, r.json()
    except ValueError: return r.status_code, None
def form(x, t=0):
    if isinstance(x, dict): return {k: form(v, t + 1) if t < 2 else type(v).__name__ for k, v in list(x.items())[:40]}
    if isinstance(x, list): return [len(x), form(x[0], t + 1) if x else None]
    return x if not isinstance(x, str) or len(x) < 60 else x[:60]
print("ZEIT", dt.datetime.now(dt.timezone.utc))
for name, url, p in (("saison", f"{B}/seasons/2027", None), ("spielstand", f"{B}/seasons/2027", {"view": "kona_game_state"}), ("spiel", B, {"view": "kona_game_state"}),
                     ("plattform", f"{B}/seasons/2027", {"view": "chui_default_platformsettings"})):
    s, d = hol(url, p); print("FORM", name, s, json.dumps(form(d))[:1800])
for saison in (2027, 2026, 2025):
    L = f"{B}/seasons/{saison}/segments/0/leagues/{lid}"
    s, d = hol(L, {"view": ["mMatchupScore", "mSettings", "mStatus"]})
    if s != 200: print("SAISON", saison, s); continue
    st, se = d["status"], d["settings"]["scheduleSettings"]
    print("SAISON", saison, "heute", d["scoringPeriodId"], json.dumps({k: v for k, v in st.items() if k not in ("teamsJoined", "waiverProcessStatus")})[:600])
    print("PLAN", json.dumps({k: v for k, v in se.items() if k != "divisions"}))
    s, pro = hol(f"{B}/seasons/{saison}", {"view": "proTeamSchedules_wl"})
    datum = {}
    for t in pro["settings"]["proTeams"]:
        for tag, sp in (t.get("proGamesByScoringPeriod") or {}).items(): datum[int(tag)] = report.Liga.datum_us(sp[0]["date"])
    tage = defaultdict(set); art = defaultdict(lambda: defaultdict(int))
    for m in d["schedule"]:
        mp = m["matchupPeriodId"]
        for o in ("home", "away"):
            for t in (m.get(o) or {}).get("pointsByScoringPeriod") or {}: tage[mp].add(int(t))
        art[mp][m.get("playoffTierType"), m.get("winner"), bool(m.get("home")), bool(m.get("away"))] += 1
    for mp in sorted(art):
        t = sorted(tage[mp]); v = [x for x in t if x in datum]
        print("MATCHUP", saison, mp, (t[0], t[-1], len(t), str(datum[v[0]]), str(datum[v[-1]])) if v else None, {str(k): n for k, n in art[mp].items()})
L = f"{B}/seasons/2027/segments/0/leagues/{lid}"
for tag in (68, 75, 118, 119, 122, 123, 126, 128, 131, 133, 140, 147, 154, 161):
    s, d = hol(L, {"view": "mMatchupScore", "scoringPeriodId": tag}, {"schedule": {"filterCurrentMatchupPeriod": {"value": True}}})
    print("TAG", tag, s, sorted({m["matchupPeriodId"] for m in (d or {}).get("schedule", [])})[:6], (d or {}).get("scoringPeriodId"))
