"""Einmalig: Wie teilt ESPN die Wochen ein?"""
import datetime as dt, json, requests
import report
lid, s2, swid = report.zugang()
B = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/fba"
z = lambda ms: str(dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc))
d = requests.get(f"{B}/seasons/2027", params={"view": "chui_default_platformsettings"}, timeout=30).json()
for s in d["segments"]:
    print("SEGMENT", json.dumps({k: v for k, v in s.items() if k != "periodTypes"}))
    for p in s["periodTypes"]: print("PERIODE", json.dumps(p)[:4500])
for p in d["scoringPeriods"][:2] + d["scoringPeriods"][66:70] + d["scoringPeriods"][-9:]: print("TAG", p["id"], z(p["startDate"]), z(p["endDate"]), p["statsOfficial"])
r = requests.get(f"{B}/seasons/2027/segments/0/leagues/{lid}", params={"view": "mStatus"}, cookies={"espn_s2": s2, "SWID": swid}, timeout=30).json()
st = r["status"]; print("STATUS", {k: (z(v["date"]) if isinstance(v, dict) and v.get("date") else v) for k, v in st.items() if k in ("lastUpdateInfo", "standingsUpdateDate", "waiverLastExecutionDate", "waiverNextExecutionDate", "latestScoringPeriod", "transactionScoringPeriod", "currentMatchupPeriod")})
