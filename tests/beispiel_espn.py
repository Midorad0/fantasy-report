"""
Spielt ESPN: erfindet eine Liga und antwortet im selben Format wie die echte Schnittstelle.

  python tests/beispiel_espn.py              Beispieldaten für die Website erzeugen (Punkte-Liga)
  python tests/beispiel_espn.py kategorien   dasselbe als Kategorien-Liga

Alle Teams, Spieler und Zahlen sind ausgedacht.
"""

import datetime as dt
import json
import os
import random
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ.setdefault("PAUSE", "0")
import report  # noqa: E402

ET = ZoneInfo("America/New_York")
START = dt.date(2026, 10, 20)
HEUTE = dt.date(2026, 12, 21)
SAISON, TAGE, ENDE = 2027, 174, 167  # ENDE: letzter Tag des Fantasy-Finales
OHNE_SPIELE = {15, 38, 51, 53, 66, *range(123, 129)}  # wie in echt, hinten die All-Star-Pause
REGULAER, PLAYOFF_TEAMS = 19, 6

TEAMS = [("Airball United", "AIR"), ("Brettcenter", "BRE"), ("Bankwärmer 05", "BNK"), ("Crunchtime Clowns", "CLO"),
         ("Rebound Rentner", "REN"), ("Zonenverteidiger", "ZON"), ("Freiwurf Fiasko", "FIA"), ("Pick and Stroll", "PNS"),
         ("Korbflechter", "KOR"), ("Ohne Abwehr", "OHN")]
VOR = ["Malik", "Tarek", "Jonas", "Ivo", "Deshon", "Emeka", "Luka", "Rasmus", "Cedric", "Amadou", "Terrell", "Niko",
       "Quincy", "Bastian", "Marquis", "Oskar"]
NACH = ["Quill", "Ashgrove", "Szabo", "Lindqvist", "Fairweather", "Castellan", "Petrovski", "Redfern", "Vandermeer",
        "Osterholt", "Kowal", "Thornbury"]


def ms(datum, stunde=19):
    return int(dt.datetime(datum.year, datum.month, datum.day, stunde, tzinfo=ET).timestamp() * 1000)


class BeispielESPN:
    """Ersetzt EspnFantasyRequests."""

    def __init__(self, sport=None, year=SAISON, league_id=1, cookies=None, logger=None, kategorien=False, tage_melden=True):
        self.r = random.Random(23)
        self.kategorien, self.tage_melden = kategorien, tage_melden
        self.heute = min((HEUTE - START).days + 1, TAGE + 1)
        self.trades_bis = self.heute
        self._welt()

    # ---- Welt erfinden

    def _welt(self):
        r = self.r
        self.spielplan = {t: {} for t in range(1, 31)}
        for tag in range(1, TAGE + 1):
            wochentag = (START + dt.timedelta(tag - 1)).weekday()
            clubs = list(range(1, 31))
            r.shuffle(clubs)
            anzahl = 0 if tag in OHNE_SPIELE else [8, 6, 9, 5, 9, 7, 7][wochentag]
            frei = [c for c in clubs if tag - 1 not in self.spielplan[c] or r.random() < 0.25]
            for i in range(0, min(anzahl * 2, len(frei) // 2 * 2), 2):
                spiel = {"awayProTeamId": frei[i], "homeProTeamId": frei[i + 1], "scoringPeriodId": tag,
                         "date": ms(START + dt.timedelta(tag - 1))}
                self.spielplan[frei[i]][tag] = self.spielplan[frei[i + 1]][tag] = spiel

        namen = [f"{v} {n}" for v in VOR for n in NACH]
        r.shuffle(namen)
        self.spieler = {}
        for i, name in enumerate(namen):
            pid = 1000 + i
            self.spieler[pid] = {"name": name, "club": r.randint(1, 30), "staerke": 14 + 38 * (1 - i / len(namen)) ** 1.7,
                                 "raus": set(), "form": {}}
            if r.random() < 0.3:
                von = r.randint(5, 55)
                self.spieler[pid]["raus"] = set(range(von, von + r.randint(4, 14)))

        # Snake-Draft mit 13 Runden
        self.kader = {t: [] for t in range(1, 11)}
        ids = list(self.spieler)
        for runde in range(13):
            for i in range(10):
                team = i + 1 if runde % 2 == 0 else 10 - i
                self.kader[team].append(ids[runde * 10 + i])

        k = self.kader
        self.trades = [
            (12, [(4, 7, k[4][3]), (7, 4, k[7][4])]),
            (24, [(2, 9, k[2][0]), (9, 2, k[9][1]), (9, 2, k[9][2])]),
            (30, [(4, 8, k[7][4]), (8, 4, k[8][8])]),  # derselbe Spieler wandert weiter
            (38, [(1, 6, k[1][2]), (6, 1, k[6][2])]),
            (44, [(8, 2, k[7][4]), (2, 8, k[2][9])]),
            (47, [(3, 8, k[3][5]), (8, 3, k[8][4])]),
            (58, [(5, 10, k[5][1]), (10, 5, k[10][2])]),
            (62, [(3, 9, k[3][4]), (9, 3, k[9][3])]),
            (97, [(1, 4, k[1][5]), (4, 1, k[4][6])]),  # an einem Sonntag
            (120, [(6, 10, k[6][5]), (10, 3, k[10][6]), (3, 6, k[3][7])]),  # drei Teams
        ]
        # Teams unterschiedlich stark machen, sonst entscheidet nur die Zahl der Spiele
        for team, plus in {1: 0, 2: 2, 3: 3, 4: -1, 5: -3, 6: 0, 7: 2, 8: 2, 9: -2, 10: 1}.items():
            for pid in k[team]:
                self.spieler[pid]["staerke"] += plus
        # Damit bei den Trades etwas passiert: ein Ausfall, ein Aufsteiger
        self.spieler[k[1][2]]["raus"] = set()
        self.spieler[k[6][2]]["raus"] = set(range(38, 200))
        self.spieler[k[9][3]]["raus"] = set(range(1, 200))  # spielt die ganze Saison nicht, nur Prognose
        self.spieler[k[9][2]]["form"] = {t: 9 for t in range(25, 200)}
        self.spieler[k[7][4]]["form"] = {t: -18 for t in range(12, 200)}

        self.leistung = {}
        for pid, p in self.spieler.items():
            for tag in range(1, self.heute):
                if tag in self.spielplan[p["club"]] and tag not in p["raus"]:
                    self.leistung[pid, tag] = self._statline(p, tag)

        self.kader_tag = {}
        kader = {t: list(x) for t, x in self.kader.items()}
        for tag in range(1, self.heute + 1):
            for t_tag, wege in self.trades:
                if t_tag == tag - 1:
                    for von, nach, pid in wege:
                        kader[von].remove(pid)
                        kader[nach].append(pid)
            self.kader_tag[tag] = {t: list(x) for t, x in kader.items()}

        paare = []
        for runde in range(9):
            fest, rest = 1, list(range(2, 11))
            rest = rest[runde:] + rest[:runde]
            liste = [fest] + rest
            paare.append([(liste[i], liste[9 - i]) for i in range(5)])
        self.paare = paare * 3
        self.aufstellung, self.endstand = {}, {}
        self._schedule()

    def _statline(self, p, tag):
        r = random.Random(f"{p['name']}{tag}")
        ziel = max(4, r.gauss(p["staerke"] + p["form"].get(tag, 0), p["staerke"] * 0.3))
        f = ziel / 40
        reb, ast = round(8 * f * r.uniform(0.5, 1.5)), round(5 * f * r.uniform(0.4, 1.6))
        stl, blk, to = r.choice([0, 0, 1, 1, 2, 3]), r.choice([0, 0, 0, 1, 1, 2]), r.choice([0, 1, 1, 2, 2, 3, 4])
        dreier = r.choice([0, 1, 1, 2, 2, 3, 4])
        pts = max(2, round(ziel - 1.2 * reb - 1.5 * ast - 3 * stl - 3 * blk + to))
        ftm = min(r.choice([0, 1, 2, 3, 4, 6]), pts)
        fgm = max(1, round((pts - ftm - dreier) / 2))
        pts = fgm * 2 + dreier + ftm
        s = {"0": pts, "1": blk, "2": stl, "3": ast, "6": reb, "11": to, "13": fgm, "14": fgm + r.randint(2, 10),
             "15": ftm, "16": ftm + r.choice([0, 0, 1, 2]), "17": dreier, "40": round(22 + 14 * f), "42": 1}
        return {k: float(v) for k, v in s.items()}

    @staticmethod
    def punkte(s):
        return round(s["0"] + 1.2 * s["6"] + 1.5 * s["3"] + 3 * s["2"] + 3 * s["1"] - s["11"], 1)

    @staticmethod
    def espn_woche(tag):
        """ESPNs Wochen: Montag bis Sonntag, rund um die All-Star-Pause (Woche 18) doppelt so lang."""
        woche = ((START + dt.timedelta(tag - 1)).toordinal() - 1) // 7 - (START.toordinal() - 1) // 7 + 1
        return woche - (woche > 18)

    def _woche(self, tag):
        """Matchup, zu dem der Tag gehört: Das Finale geht über zwei Wochen, danach zählt ESPN nicht weiter."""
        return min(self.espn_woche(tag), 22)

    def _slots(self, team, tag):
        """Die zehn besten mit Spiel dürfen ran, manche Manager vergessen das auch mal."""
        if (team, tag) in self.aufstellung:
            return self.aufstellung[team, tag]
        z = random.Random(team * 1000 + tag)
        kader = self.kader_tag[tag][team]
        hat = [p for p in kader if tag in self.spielplan[self.spieler[p]["club"]]]
        hat.sort(key=lambda p: -self.spieler[p]["staerke"])
        if z.random() < {5: 0.35, 7: 0.25}.get(team, 0.06) and len(hat) > 1:
            hat = hat[2:] + hat[:2]
            start = hat[:-2]
        else:
            start = hat[:10]
        self.aufstellung[team, tag] = {p: (i if p in start else 12) for i, p in enumerate(kader)}
        for i, p in enumerate(start):
            self.aufstellung[team, tag][p] = i
        return self.aufstellung[team, tag]

    def _stat(self, pid, tag):
        s = self.leistung.get((pid, tag))
        eintrag = {"externalId": f"4018{tag:05d}", "id": f"054018{tag:05d}", "scoringPeriodId": tag, "seasonId": SAISON,
                   "statSourceId": 0, "statSplitTypeId": 5, "stats": s or {}}
        if not self.kategorien:
            eintrag["appliedTotal"] = self.punkte(s) if s else 0.0
        return eintrag

    def _summe(self, stats):
        z = {}
        for s in stats:
            for k, v in s.items():
                z[k] = z.get(k, 0) + v
        z["19"] = z["13"] / z["14"] if z.get("14") else 0
        z["20"] = z["15"] / z["16"] if z.get("16") else 0
        return z

    def _seite(self, team, woche, tag=None):
        tage = [t for t in range(1, min(self.heute, ENDE + 1)) if self._woche(t) == woche]
        gestartet, je_tag = {}, {}
        for t in tage:
            for pid, slot in self._slots(team, t).items():
                if slot != 12 and (pid, t) in self.leistung:
                    gestartet.setdefault(pid, []).append(self.leistung[pid, t])
                    je_tag[t] = round(je_tag.get(t, 0) + self.punkte(self.leistung[pid, t]), 1)
        summe = self._summe([s for x in gestartet.values() for s in x])
        seite = {"teamId": team, "gamesPlayed": 0, "totalPoints": 0.0 if self.kategorien else round(sum(je_tag.values()), 1),
                 "cumulativeScore": {"wins": 0, "losses": 0, "ties": 0, "statBySlot": None, "scoreByStat": None}, "_summe": summe}
        if self.tage_melden:
            seite["pointsByScoringPeriod"] = {str(t): 0.0 if self.kategorien else p for t, p in je_tag.items()}
        if tag:
            seite["rosterForCurrentScoringPeriod"] = {"entries": [
                self._eintrag(pid, slot, [self._stat(pid, tag)] if tag in self.spielplan[self.spieler[pid]["club"]] else [])
                for pid, slot in self._slots(team, tag).items()]}
            seite["rosterForMatchupPeriod"] = {"entries": [
                self._eintrag(pid, 0, [{"id": "05null", "scoringPeriodId": 0, "seasonId": SAISON, "statSourceId": 0,
                                        "statSplitTypeId": 5, "stats": self._summe(x)}]) for pid, x in gestartet.items()]}
        return seite

    def _eintrag(self, pid, slot, stats):
        p = self.spieler[pid]
        return {"playerId": pid, "lineupSlotId": slot, "playerPoolEntry": {"id": pid, "player": {
            "id": pid, "fullName": p["name"], "proTeamId": p["club"], "defaultPositionId": 1, "stats": stats,
            "injuryStatus": "OUT" if self.heute in p["raus"] else "ACTIVE"}}}

    def _match(self, i, woche, paar, tag=None, art="NONE"):
        heim = self._seite(paar[0], woche, tag)
        if paar[1] is None:  # Freilos
            heim.pop("_summe")
            return {"id": i, "matchupPeriodId": woche, "home": heim, "playoffTierType": art, "winner": "UNDECIDED"}
        gast = self._seite(paar[1], woche, tag)
        if self.kategorien:
            h = g = u = 0
            for seite in (heim, gast):
                seite["cumulativeScore"]["scoreByStat"] = {}
            for k in ("0", "6", "3", "2", "1", "17", "19", "20", "11", "13"):
                x, y = heim["_summe"].get(k, 0), gast["_summe"].get(k, 0)
                sieg = (x < y) if k == "11" else (x > y)
                erg = (None, None) if k == "13" else ("TIE", "TIE") if x == y else ("WIN", "LOSS") if sieg else ("LOSS", "WIN")
                h, g, u = h + (erg[0] == "WIN"), g + (erg[1] == "WIN"), u + (erg[0] == "TIE")
                heim["cumulativeScore"]["scoreByStat"][k] = {"score": x, "result": erg[0]}
                gast["cumulativeScore"]["scoreByStat"][k] = {"score": y, "result": erg[1]}
            heim["cumulativeScore"].update(wins=h, losses=g, ties=u)
            gast["cumulativeScore"].update(wins=g, losses=h, ties=u)
            a, b = h, g
        else:
            a, b = heim["totalPoints"], gast["totalPoints"]
        heim.pop("_summe"), gast.pop("_summe")
        fertig = woche < self._woche(self.heute) or self.heute > ENDE
        return {"id": i, "matchupPeriodId": woche, "home": heim, "away": gast, "playoffTierType": art,
                "winner": "UNDECIDED" if not fertig else "HOME" if a > b else "AWAY" if b > a else "TIE"}

    def _schedule(self):
        self.schedule = [self._match(w * 10 + i, w, paar)
                         for w in range(1, REGULAER + 1) for i, paar in enumerate(self.paare[(w - 1) % 27])]
        jetzt, haupt, trost = self._woche(self.heute), "WINNERS_BRACKET", "LOSERS_CONSOLATION_LADDER"
        if jetzt <= REGULAER:
            return
        # Playoffs: sechs Teams, die ersten beiden haben ein Freilos. Die Paarungen stehen erst nach der Vorrunde fest.
        f = self._folge()[1]
        sieger = lambda m: m["home"]["teamId"] if m["winner"] == "HOME" else m["away"]["teamId"]
        verlierer = lambda m: m["away"]["teamId"] if m["winner"] == "HOME" else m["home"]["teamId"]
        a = [self._match(200 + i, 20, p, art=t) for i, (p, t) in enumerate(
            [((f[0], None), haupt), ((f[1], None), haupt), ((f[2], f[5]), haupt), ((f[3], f[4]), haupt),
             ((f[6], f[9]), trost), ((f[7], f[8]), trost)])]
        self.schedule += a
        if jetzt > 20:
            platz = "WINNERS_CONSOLATION_LADDER"
            b = [self._match(210 + i, 21, p, art=t) for i, (p, t) in enumerate(
                [((f[0], sieger(a[3])), haupt), ((f[1], sieger(a[2])), haupt),
                 ((verlierer(a[2]), verlierer(a[3])), platz),
                 ((sieger(a[4]), sieger(a[5])), trost), ((verlierer(a[4]), verlierer(a[5])), trost)])]
            self.schedule += b
        if jetzt > 21:
            self.schedule += [self._match(220 + i, 22, p, art=t) for i, (p, t) in enumerate(
                [((sieger(b[0]), sieger(b[1])), haupt), ((verlierer(b[0]), verlierer(b[1])), platz),
                 ((verlierer(a[2]), verlierer(a[3])), platz),
                 ((sieger(b[4]), verlierer(b[3])), trost), ((sieger(b[3]), verlierer(b[4])), trost)])]
        if self.heute > ENDE:  # Endstand, wie ESPN ihn nach dem Finale einträgt
            letzte = self.schedule[-5:]
            self.endstand = {t: i for i, t in enumerate([x for m in letzte for x in (sieger(m), verlierer(m))], 1)}

    # ---- Antworten

    def _folge(self):
        """Tabelle der regulären Saison, die Sieger der beiden Divisionen zuerst."""
        rekord = {t: [0, 0, 0, 0.0] for t in range(1, 11)}
        for m in self.schedule:
            if m["matchupPeriodId"] > REGULAER:
                continue
            h, g = m["home"]["teamId"], m["away"]["teamId"]
            if m["winner"] in ("HOME", "AWAY"):
                s, v = (h, g) if m["winner"] == "HOME" else (g, h)
                rekord[s][0] += 1
                rekord[v][1] += 1
            rekord[h][3] += m["home"]["totalPoints"]
            rekord[g][3] += m["away"]["totalPoints"]
        folge = sorted(rekord, key=lambda t: (-rekord[t][0], -rekord[t][3]))
        erste = [next(t for t in folge if t % 2 == d) for d in (0, 1)]
        return rekord, sorted(folge, key=lambda t: t not in erste)

    def get_league(self):
        rekord, folge = self._folge()
        return {
            "id": 1, "seasonId": SAISON, "scoringPeriodId": self.heute, "schedule": self.schedule,
            "status": {"currentMatchupPeriod": self._woche(self.heute), "firstScoringPeriod": 1, "finalScoringPeriod": ENDE},
            "settings": {
                "name": "Beispiel-Liga",
                "scheduleSettings": {"matchupPeriods": {str(w): [w] if w < 22 else [22, 23] for w in range(1, 23)}, "periodTypeId": 2,
                                     "divisions": [{"id": 0, "name": "Halle West"}, {"id": 1, "name": "Halle Ost"}],
                                     "matchupPeriodCount": REGULAER, "playoffTeamCount": PLAYOFF_TEAMS,
                                     "playoffMatchupPeriodLengthByRound": {"1": 1, "2": 1, "3": 2}},
                "rosterSettings": {"lineupSlotCounts": {"0": 1, "1": 1, "2": 1, "3": 1, "4": 1, "5": 1, "6": 1, "11": 3, "12": 3, "13": 1},
                                   "lineupSlotStatLimits": {"15": {"limitValue": 5.714285714285714, "statId": 42}}},
                "scoringSettings": {
                    "scoringType": "H2H_MOST_CATEGORIES" if self.kategorien else "H2H_POINTS",
                    "scoringItems": [{"statId": s, "isReverseItem": s == 11, "points": 1.0}
                                     for s in (0, 6, 3, 2, 1, 17, 19, 20, 11)]}},
            "teams": [{"id": i, "name": n, "abbrev": k, "divisionId": i % 2, "playoffSeed": folge.index(i) + 1,
                       "rankCalculatedFinal": self.endstand.get(i, 0),
                       "record": {"overall": {"wins": rekord[i][0], "losses": rekord[i][1], "ties": 0}},
                       "transactionCounter": {"trades": sum(any(i in w[:2] for w in wege) for tag, wege in self.trades if tag <= self.trades_bis)},
                       "roster": {"entries": [self._eintrag(p, 0, []) for p in self.kader_tag[self.heute][i]]}}
                      for i, (n, k) in enumerate(TEAMS, 1)],
        }

    def get_league_draft(self):
        picks = []
        for runde in range(13):
            for i in range(10):
                team = i + 1 if runde % 2 == 0 else 10 - i
                picks.append({"overallPickNumber": runde * 10 + i + 1, "roundId": runde + 1, "roundPickNumber": i + 1,
                              "teamId": team, "playerId": self.kader[team][runde]})
        return {"draftDetail": {"picks": picks}}

    def verletzungsliste(self):
        """Ersetzt report.verletzungsliste: Rückkehr am ersten Tag nach dem Ausfall."""
        return {pid: {"status": "OUT", "zurueck": (START + dt.timedelta(max(p["raus"]))).isoformat()}
                for pid, p in self.spieler.items() if self.heute in p["raus"]}

    def get_pro_schedule(self):
        return {"settings": {"proTeams": [{"id": 0}] + [
            {"id": t, "proGamesByScoringPeriod": {str(d): [s] for d, s in plan.items()}} for t, plan in self.spielplan.items()]}}

    def _karte(self, pid):
        tage = [t for t in range(1, self.heute) if tage_ok(self, pid, t)]
        gesamt = self._summe([self.leistung[pid, t] for t in tage]) if tage else {}
        stats = [{"id": f"00{SAISON}", "scoringPeriodId": 0, "seasonId": SAISON, "statSourceId": 0, "statSplitTypeId": 0,
                  "stats": gesamt, "appliedTotal": sum(self.punkte(self.leistung[pid, t]) for t in tage)}]
        stats.append({"id": f"10{SAISON}", "scoringPeriodId": 0, "seasonId": SAISON, "statSourceId": 1, "statSplitTypeId": 0,
                      "stats": {"0": 1500.0, "42": 60.0}, "appliedAverage": self.spieler[pid]["staerke"],
                      "appliedTotal": self.spieler[pid]["staerke"] * 60})
        if pid % 7:  # jeder siebte ist ein Rookie ohne Vorsaison
            stats.append({"id": f"00{SAISON - 1}", "scoringPeriodId": 0, "seasonId": SAISON - 1, "statSourceId": 0, "statSplitTypeId": 0,
                          "stats": {"0": 1400.0, "42": 70.0}, "appliedTotal": self.spieler[pid]["staerke"] * 66})
        stats += [self._stat(pid, t) for t in range(1, self.heute) if t in self.spielplan[self.spieler[pid]["club"]]]
        return {"id": pid, "player": {"id": pid, "fullName": self.spieler[pid]["name"], "stats": stats,
                                      "proTeamId": self.spieler[pid]["club"], "eligibleSlots": [pid % 5, 5 if pid % 5 < 2 else 6, 11, 12, 13],
                                      "injuryStatus": "OUT" if self.heute in self.spieler[pid]["raus"] else "ACTIVE"}}

    def get_player_card(self, ids, _, zusatz=()):
        return {"players": [self._karte(p) for p in ids]}

    def get(self, params=None, headers=None, extend=""):
        """ESPNs Wocheneinteilung."""
        wochen = {}
        for tag in range(1, TAGE + 1):
            wochen.setdefault(self.espn_woche(tag), []).append(tag)
        return {"segments": [{"periodTypes": [{"id": 2, "periods": [
            {"id": w, "scoringPeriodStart": t[0], "scoringPeriodEnd": t[-1]} for w, t in wochen.items()]}]}]}

    def league_get(self, params=None, headers=None, extend=""):
        filt = json.loads(headers["x-fantasy-filter"])
        if "communication" in extend:
            if filt["topics"]["offset"]:
                return {"topics": []}
            return {"topics": [{"date": ms(START + dt.timedelta(tag - 1), 12), "messages": [
                {"messageTypeId": 244, "from": v, "to": n, "targetId": p} for v, n, p in wege]}
                for tag, wege in reversed(self.trades) if tag <= self.trades_bis]}
        if params["view"] == "kona_player_info":
            vergeben = {p for x in self.kader_tag[self.heute].values() for p in x}
            return {"players": [self._karte(p) for p in self.spieler if p not in vergeben]}
        woche, tag = filt["schedule"]["filterMatchupPeriodIds"]["value"][0], params["scoringPeriodId"]
        return {"schedule": [self._match(m["id"], woche, (m["home"]["teamId"], m.get("away", {}).get("teamId")), tag, m["playoffTierType"])
                             for m in self.schedule if m["matchupPeriodId"] == woche]}


def tage_ok(welt, pid, tag):
    return (pid, tag) in welt.leistung


if __name__ == "__main__":
    kat = "kategorien" in sys.argv
    welt = BeispielESPN(kategorien=kat, tage_melden="ohne-tage" not in sys.argv)
    report.EspnFantasyRequests = lambda *a, **k: welt
    report.verletzungsliste = welt.verletzungsliste
    os.environ.update(LEAGUE_ID="1", SEASON=str(SAISON), ALLES_NEU="1")
    report.main(beispiel=True)
