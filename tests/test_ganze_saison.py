"""
Spielt eine ganze Saison durch: jeden Montag und Dienstag ein Lauf, wie auf GitHub.

Prüft, dass jede Woche pünktlich dazukommt, alte Wochen unverändert bleiben und
All-Star-Pause, Playoffs, Saisonende und Sommerpause nichts durcheinanderbringen.
Mit einem Ordner als Argument bleiben die Daten für einen Blick auf die Website liegen.
"""

import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.update(LEAGUE_ID="1", PAUSE="0", SEASON="2027")
import beispiel_espn as b  # noqa: E402
import report  # noqa: E402

report.DATEN = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
ORDNER = report.DATEN / "2027"
AUSFALL = {dt.date(2026, 11, 9), dt.date(2027, 1, 4), dt.date(2027, 1, 5)}  # hier läuft nichts


def dateien():
    return {p.name: json.loads(p.read_text()) for p in sorted(ORDNER.glob("*.json"))} if ORDNER.exists() else {}


def lauf(heute):
    b.HEUTE = heute
    welt = b.BeispielESPN()
    report.EspnFantasyRequests = lambda *a, **k: welt
    report.verletzungsliste = welt.verletzungsliste
    report.main()
    return welt


montag, erwartet = dt.date(2026, 10, 26), 0
while montag <= dt.date(2027, 4, 12):
    for tag in (montag, montag + dt.timedelta(1)):
        if tag in AUSFALL:
            continue
        vorher = dateien()
        welt = lauf(tag)
        nachher, index = dateien(), json.loads((report.DATEN / "index.json").read_text())
        # Fertig ist jedes Matchup, dessen letzter Tag vorbei ist
        soll = sum(1 for mp in range(1, 23) if max(t for t in range(1, b.ENDE + 1) if welt._woche(t) == mp) < welt.heute)
        nr = [w["nr"] for w in index["wochen"]]
        assert nr == list(range(1, soll + 1)), (tag, nr, soll)
        if not nr:
            continue
        w, stand = nachher[f"woche-{soll:02d}.json"], nachher[f"stand-{soll:02d}.json"]
        neu = set(nachher) - set(vorher)
        for name, inhalt in vorher.items():
            if name[6:8] != f"{soll:02d}":
                assert inhalt == nachher[name], f"{tag}: {name} wurde nachträglich verändert"
        bis = dt.date.fromisoformat(w["bis"])
        if (tag - bis).days <= 3:
            assert bis.weekday() == 6, (tag, bis)
            assert stand["ausfaelle"] is not None, f"{tag}: keine Verletzungsliste gesichert"
        assert w["power"]["stand"] == w["bis"] and len(w["power"]["liste"]) == 10
        assert len(w["tabelle"]) == 10 and sum(z["ist"] for z in w["tabelle"]) == 5 * min(soll, 19)
        assert w["playoffs"] == (soll > 19)
        assert all(t["datum"] <= w["bis"] for t in w["trades"])
        assert len(w["trades"]) == sum(t <= (bis - b.START).days + 1 for t, _ in welt.trades), (tag, len(w["trades"]))
        V = w["vorschau"]
        assert bool(V and V["duelle"]) == (soll < 22), (tag, V)
        if V:
            assert V["nr"] == soll + 1 and dt.date.fromisoformat(V["von"]) == bis + dt.timedelta(1), (tag, V["von"], bis)
            if f"woche-{soll:02d}.json" in vorher:
                assert V["duelle"] == vorher[f"woche-{soll:02d}.json"]["vorschau"]["duelle"], "Tipps wurden nachträglich geändert"
        P = w["playoffs_chancen"]
        assert bool(P) == (soll <= 19)
        if P:
            assert abs(sum(z["playoffs"] for z in P["liste"]) - 6) < 0.01 and abs(sum(z["titel"] for z in P["liste"]) - 1) < 0.01
            assert P["restwochen"] == 19 - soll
        # Team-Seiten und Tipp-Rückblick passen zu Tabelle und Matchups
        for z in w["tabelle"]:
            v = w["verlauf"][str(z["id"])]
            assert len(v) == soll and sum(x.get("ergebnis", 0) > 0 for x in v[:19]) == z["ist"], (tag, z["id"])
            assert 12 <= len(w["kader"][str(z["id"])]) <= 15
        assert bool(w["tipps"]) == (soll > 1)
        if soll > 1:
            assert len(w["tipps"]["duelle"]) == len(w["matchups"])
            davor = nachher[f"woche-{soll - 1:02d}.json"]["vorschau"]["bilanz"]["richtig"]
            if V:
                assert V["bilanz"]["richtig"] == davor + sum(d["richtig"] for d in w["tipps"]["duelle"])
        assert ("post" in w) == (soll > 19)
        if soll > 19:
            post = w["post"]
            assert post["runde"] == ("Viertelfinale", "Halbfinale", "Finale")[soll - 20] == index["wochen"][-1]["runde"]
            status = [t["status"] for t in post["teams"]]
            assert status.count("trost") == 4 and status.count("titel") == (4, 2, 0)[soll - 20], status
            assert [m["name"] for m in w["matchups"]] == (
                ["Viertelfinale"] * 2 + ["Consolation Ladder"] * 2, ["Halbfinale"] * 2 + ["Platzierungsspiel"] + ["Consolation Ladder"] * 2,
                ["Finale", "Spiel um Platz 3", "Spiel um Platz 5"] + ["Consolation Ladder"] * 2)[soll - 20]
            if soll == 22:
                assert sorted(t["platz"] for t in post["teams"]) == list(range(1, 11))
                assert next(t for t in post["teams"] if t["platz"] == 1)["status"] == "meister"
        if soll == 19:
            assert V["runde"] == "Viertelfinale" and len(V["frei"]) == 2 and len(V["duelle"]) == 4
        if neu:
            print(f"{tag}: Woche {soll} ({w['von']} bis {w['bis']}), {len(w['matchups'])} Matchups, "
                  f"Vorschau auf {V['nr'] if V else 'nichts'}, Tipps {V['bilanz'] if V else ''}")
    montag += dt.timedelta(7)

# Sommerpause: ESPN kennt die neue Saison noch nicht, dann gibt es sie, aber ohne fertige Woche
vorher = dateien(), (report.DATEN / "index.json").read_text()


def unbekannt(*a, **k):
    raise report.ESPNInvalidLeague


os.environ["SEASON"] = "2028"
report.EspnFantasyRequests = unbekannt
report.main()
b.HEUTE = dt.date(2026, 10, 23)
neue = b.BeispielESPN()
report.EspnFantasyRequests = lambda *a, **k: neue
report.main()
assert vorher == (dateien(), (report.DATEN / "index.json").read_text())
print("In Ordnung: Die ganze Saison läuft durch, alte Wochen bleiben, wie sie waren.")
