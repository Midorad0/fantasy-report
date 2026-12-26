"""
Weekly Report für eine ESPN-Fantasy-Basketball-Liga.

Holt die Daten bei ESPN, rechnet Matchup-Stats, Spiele-Vorteil und Trade-Noten aus
und schreibt alles als JSON nach docs/data. Die Website (docs/index.html) zeigt es an.

Braucht drei Umgebungsvariablen (auf GitHub als "Secrets" hinterlegt):
  LEAGUE_ID   Zahl aus der Adresse der Liga (…?leagueId=123456)
  ESPN_S2     Cookie "espn_s2" von espn.com
  SWID        Cookie "SWID" von espn.com
Optional:
  SEASON      Saison als Endjahr, 2027 = Saison 2026/27 (sonst automatisch)
  ALLES_NEU   "1" = alle Wochen neu berechnen, nicht nur die fehlenden
"""

import datetime as dt
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests
from espn_api.requests.espn_requests import (
    ESPNAccessDenied,
    ESPNInvalidLeague,
    ESPNUnknownError,
    EspnFantasyRequests,
)

import ausblick
import extras
import melden
import postseason
import power

DATEN = Path(os.environ.get("DATEN_ORDNER", Path(__file__).parent / "docs" / "data"))
OSTKUESTE = ZoneInfo("America/New_York")  # ESPN rechnet in US-Ostküstenzeit
BANK, VERLETZT = 12, 13  # Slots, die nicht zählen

STAT_NAMEN = {
    0: "PTS", 1: "BLK", 2: "STL", 3: "AST", 4: "OREB", 5: "DREB", 6: "REB", 7: "EJ",
    8: "FF", 9: "PF", 10: "TF", 11: "TO", 12: "DQ", 13: "FGM", 14: "FGA", 15: "FTM",
    16: "FTA", 17: "3PM", 18: "3PA", 19: "FG%", 20: "FT%", 21: "3P%", 22: "AFG%",
    23: "FGMI", 24: "FTMI", 25: "3PMI", 26: "APG", 27: "BPG", 28: "MPG", 29: "PPG",
    30: "RPG", 31: "SPG", 32: "TOPG", 33: "3PG", 34: "PPM", 35: "A/TO", 36: "STR",
    37: "DD", 38: "TD", 39: "QD", 40: "MIN", 41: "GS", 42: "GP", 43: "TW", 44: "FTR",
}
QUOTEN = {19, 20, 21, 22, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 44}

# Nur für Kategorien-Ligen: macht aus einer Statline eine einzelne Vergleichszahl.
GEWICHTE = {"0": 1, "6": 1.2, "3": 1.5, "2": 3, "1": 3, "11": -1, "17": 0.5}

# Trade-Noten: Anteil am Gesamtwert des Trades, ab dem es die Note gibt.
NOTEN = [(0.65, 1), (0.54, 2), (0.46, 3), (0.38, 4), (0.28, 5), (0, 6)]
VERSION = 7  # Hochzählen, wenn sich die Auswertung ändert: dann werden alle Wochen neu gerechnet

VORLAUF = 5  # Bis zu so vielen möglichen Spielen hilft der Schnitt von vor dem Trade aus
ERSATZ = 0.85  # Vergleichswert: dieser Anteil vom Schnitt der zehn besten freien Spieler


# ---------------------------------------------------------------- Kleinkram

def zahl(x, stellen=1):
    """1234.5 -> 1.234,5 (ohne ,0 am Ende)"""
    s = f"{x:,.{stellen}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    return re.sub(r",0+$", "", s) if "," in s else s


def menge(x, eins, viele):
    return f"{zahl(x)} {eins if zahl(x) == '1' else viele}"


def rund(x):
    return round(float(x), 2)


def abbruch(text):
    print(f"::error::{text}")
    sys.exit(1)


def schreibe(pfad, inhalt):
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(json.dumps(inhalt, ensure_ascii=False, indent=1), encoding="utf-8")


def lies(pfad):
    return json.loads(pfad.read_text(encoding="utf-8")) if pfad.exists() else None


def saison_heute():
    heute = dt.datetime.now(OSTKUESTE)
    return heute.year + (1 if heute.month >= 10 else 0)


# ---------------------------------------------------------------- ESPN

class Liga:
    def __init__(self, liga_id, saison, s2, swid):
        self.saison = saison
        cookies = {"espn_s2": s2, "SWID": swid} if s2 and swid else None
        self.espn = EspnFantasyRequests("nba", saison, liga_id, cookies)
        self.roh = self.espn.get_league()

        self.status = self.roh["status"]
        self.heute = self.roh["scoringPeriodId"]
        self.letzter_tag = self.status["finalScoringPeriod"]
        wertung = self.roh["settings"]["scoringSettings"]
        self.punkte_liga = "CATEGOR" not in (wertung.get("scoringType") or "")
        self.kategorien = {
            i["statId"]: bool(i.get("isReverseItem"))
            for i in wertung.get("scoringItems", [])
        }
        self.name = self.roh["settings"].get("name", "Unsere Liga")
        self.teams = {t["id"]: t for t in self.roh["teams"]}
        self.plan = {}  # Club -> Tage mit Spiel
        self.versatz = self._versatz()
        self.wochen_tage = self._wochen_tage()
        self.kartei = {}      # Spieler-ID -> Spielerkarte
        self.kader_ende = {}  # Woche -> Kader am letzten Tag
        self.starter = {}     # Woche -> {Team: {Spieler-ID: Punkte und Spiele in der Startaufstellung}}
        self.tagesdaten = {}  # Woche -> {Tag: {Team: [(Spieler-ID, Slot, Wert)]}}

    # ---- Kalender: ESPN zählt Tage durch (Tag 1 = Saisonstart)

    def _versatz(self):
        treffer = Counter()
        for team in self.espn.get_pro_schedule()["settings"]["proTeams"]:
            spielplan = team.get("proGamesByScoringPeriod") or {}
            self.plan[team["id"]] = {int(tag) for tag in spielplan}
            for tag, spiele in spielplan.items():
                for spiel in spiele[:1]:
                    treffer[self.datum_us(spiel["date"]).toordinal() - int(tag)] += 1
        return treffer.most_common(1)[0][0]

    def _wochen_tage(self):
        """ESPNs eigene Einteilung: Woche -> Tage. Um die All-Star-Pause ist eine Woche doppelt so lang."""
        art = self.roh["settings"]["scheduleSettings"].get("periodTypeId", 2)
        try:
            daten = self.espn.get(params={"view": "chui_default_platformsettings"})
            return {p["id"]: list(range(p["scoringPeriodStart"], p["scoringPeriodEnd"] + 1))
                    for typ in daten["segments"][0]["periodTypes"] if typ["id"] == art for p in typ["periods"]}
        except (requests.RequestException, ESPNUnknownError, KeyError, IndexError, ValueError) as fehler:
            print(f"::warning::Wocheneinteilung nicht lesbar ({type(fehler).__name__}), es gilt Montag bis Sonntag.")
            return {}

    @staticmethod
    def datum_us(ms):
        return dt.datetime.fromtimestamp(ms / 1000, OSTKUESTE).date()

    def datum(self, tag):
        return dt.date.fromordinal(self.versatz + tag)

    def tag(self, datum):
        return datum.toordinal() - self.versatz

    def kalendertage(self, mp):
        """Alle Tage eines Matchups, auch für die Zukunft."""
        wochen = self.roh["settings"]["scheduleSettings"].get("matchupPeriods", {}).get(str(mp), [])
        if wochen and all(w in self.wochen_tage for w in wochen):
            return sorted(tag for w in wochen for tag in self.wochen_tage[w])
        start = (self.datum(1).toordinal() - 1) // 7
        return [tag for tag in range(1, self.letzter_tag + 1)
                if (self.datum(tag).toordinal() - 1) // 7 - start + 1 in wochen]

    def fertige_matchups(self):
        aktuell = self.status["currentMatchupPeriod"]
        paarungen = defaultdict(list)
        for m in self.roh["schedule"]:
            if m.get("home") and m.get("away"):
                paarungen[m["matchupPeriodId"]].append(m.get("winner") or "UNDECIDED")
        fertig = {}
        for mp, sieger in sorted(paarungen.items()):
            tage = self.kalendertage(mp)
            # Nach dem Finale zählt ESPN nicht weiter: Dann stehen aber alle Sieger fest.
            vorbei = mp < aktuell or (mp == aktuell and (self.heute > self.letzter_tag or "UNDECIDED" not in sieger))
            if vorbei and tage:
                fertig[mp] = tage
        return fertig

    # ---- Abfragen

    def box(self, matchup, tag):
        time.sleep(float(os.environ.get("PAUSE", 0.3)))  # ESPN nicht überrennen
        return self.espn.league_get(
            params={"view": ["mMatchupScore", "mScoreboard"], "scoringPeriodId": tag},
            headers={"x-fantasy-filter": json.dumps(
                {"schedule": {"filterMatchupPeriodIds": {"value": [matchup]}}})},
        )["schedule"]

    def spielerkarten(self, ids):
        fehlt = sorted(set(ids) - set(self.kartei))
        for i in range(0, len(fehlt), 40):
            for k in self.espn.get_player_card(
                    fehlt[i:i + 40], self.letzter_tag, [f"00{self.saison - 1}"])["players"]:
                self.kartei[k.get("id") or k["player"]["id"]] = k
        return {i: self.kartei[i] for i in ids if i in self.kartei}

    def freie_spieler(self):
        return self.espn.league_get(
            params={"view": "kona_player_info", "scoringPeriodId": min(self.heute, self.letzter_tag)},
            headers={"x-fantasy-filter": json.dumps({"players": {
                "filterStatus": {"value": ["FREEAGENT", "WAIVERS"]},
                "limit": 60,
                "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
            }})},
        ).get("players", [])

    def draft(self):
        return (self.espn.get_league_draft().get("draftDetail") or {}).get("picks") or []

    def conferences(self):
        namen = {d["id"]: d["name"] for d in self.roh["settings"]["scheduleSettings"].get("divisions") or []}
        return {t: (x.get("divisionId"), namen.get(x.get("divisionId"), "")) for t, x in self.teams.items()}

    def trade_meldungen(self):
        """Alle Trades der Saison: [{datum(ms), wege: [(von, nach, spieler_id)]}]"""
        trades, start = [], 0
        while True:
            themen = self.espn.league_get(
                extend="/communication/",
                params={"view": "kona_league_communication"},
                headers={"x-fantasy-filter": json.dumps({"topics": {
                    "filterType": {"value": ["ACTIVITY_TRANSACTIONS"]},
                    "limit": 25, "limitPerMessageSet": {"value": 25}, "offset": start,
                    "sortMessageDate": {"sortPriority": 1, "sortAsc": False},
                    "sortFor": {"sortPriority": 2, "sortAsc": False},
                    "filterIncludeMessageTypeIds": {"value": [244]},
                }})},
            ).get("topics", [])
            for thema in themen:
                wege = []
                for m in thema.get("messages", []):
                    if m.get("messageTypeId") != 244 or m.get("to") not in self.teams:
                        continue
                    von = next((m.get(k) for k in ("from", "for")
                                if m.get(k) in self.teams and m.get(k) != m["to"]), None)
                    wege.append([von, m["to"], m["targetId"]])
                beteiligt = {w[1] for w in wege} | {w[0] for w in wege if w[0]}
                for w in wege:  # Absender fehlt: bei zwei Teams ist es das andere
                    if w[0] is None and len(beteiligt) == 2:
                        w[0] = (beteiligt - {w[1]}).pop()
                if wege and all(w[0] for w in wege):
                    trades.append({"datum": thema["date"], "wege": [tuple(w) for w in wege]})
            if len(themen) < 25:
                break
            start += 25

        # Fehlen Trades in den Meldungen, stehen sie noch auf den Spielerkarten.
        gezaehlt = sum(t.get("transactionCounter", {}).get("trades", 0) for t in self.teams.values())
        if sum(len({x for w in t["wege"] for x in w[:2]}) for t in trades) < gezaehlt:
            bekannt = {frozenset(w[2] for w in t["wege"]) for t in trades}
            kader = {e["playerId"] for t in self.teams.values()
                     for e in (t.get("roster") or {}).get("entries", [])}
            for karte in self.spielerkarten(kader).values():
                for x in karte.get("transactions") or []:
                    if x.get("type") != "TRADE_ACCEPT" or x.get("status") != "EXECUTED":
                        continue
                    wege = [(i["fromTeamId"], i["toTeamId"], i["playerId"])
                            for i in x.get("items") or [] if i.get("type") == "TRADE"]
                    schluessel = frozenset(w[2] for w in wege)
                    if wege and schluessel not in bekannt:
                        bekannt.add(schluessel)
                        datum = x.get("processDate") or x.get("acceptedDate") or x.get("proposedDate")
                        trades.append({"datum": datum, "wege": wege})
        return sorted(trades, key=lambda t: t["datum"])

    def plaetze(self):
        """Startplätze der Aufstellung und das Limit an Spielen pro Woche."""
        regeln = self.roh["settings"].get("rosterSettings") or {}
        plaetze = [int(p) for p, n in (regeln.get("lineupSlotCounts") or {}).items()
                   if int(p) not in (BANK, VERLETZT) for _ in range(n)]
        limits = [x["limitValue"] * 7 for x in (regeln.get("lineupSlotStatLimits") or {}).values()
                  if x.get("statId") == 42 and 2 < x.get("limitValue", 0) < 15]
        return sorted(plaetze) or [0, 1, 2, 3, 4, 5, 6, 11, 11, 11], round(limits[0]) if limits else None

    # ---- Eine Statline lesen

    def gespielt(self, s):
        werte = s.get("stats") or {}
        for schluessel in ("42", "40"):  # Spiele, sonst Minuten
            if schluessel in werte:
                return werte[schluessel] > 0
        return any(werte.values()) or bool(s.get("appliedTotal"))

    def wert(self, s):
        if self.punkte_liga:
            return s.get("appliedTotal") or 0
        werte = s.get("stats") or {}
        return sum(werte.get(k, 0) * g for k, g in GEWICHTE.items())

    def teamname(self, tid):
        t = self.teams[tid]
        return (t.get("name") or f"{t.get('location', '')} {t.get('nickname', '')}").strip()


# ---------------------------------------------------------------- Eine Woche auswerten

def kategorien_vergleich(liga, a, b, pro_spiel=False):
    """Wie viele Kategorien gewinnt a, wie viele b?"""
    siege_a = siege_b = 0
    for stat, weniger_ist_besser in liga.kategorien.items():
        x, y = a["stats"].get(stat, 0), b["stats"].get(stat, 0)
        if pro_spiel and stat not in QUOTEN:
            x, y = x / max(a["spiele"], 1), y / max(b["spiele"], 1)
        if abs(x - y) < 1e-9:
            continue
        if (x > y) != weniger_ist_besser:
            siege_a += 1
        else:
            siege_b += 1
    return siege_a, siege_b


def duell(liga, a, b, pro_spiel=False):
    """1 = a gewinnt, -1 = b gewinnt, 0 = unentschieden"""
    if liga.punkte_liga:
        x, y = (a["schnitt"], b["schnitt"]) if pro_spiel else (a["score"], b["score"])
    else:
        x, y = kategorien_vergleich(liga, a, b, pro_spiel)
    return (x > y) - (x < y)


def werte_woche_aus(liga, mp, tage):
    seiten = {}
    for tag in tage:
        for m in liga.box(mp, tag):
            for ort in ("home", "away"):
                s = m.get(ort)
                if not s:
                    continue
                t = seiten.setdefault(s["teamId"], {"spieler": {}, "bank": 0, "bestes": None})
                t["roh"] = s
                kader = (s.get("rosterForCurrentScoringPeriod") or {}).get("entries", [])
                if tag == tage[-1]:
                    liga.kader_ende.setdefault(mp, {})[s["teamId"]] = [e["playerId"] for e in kader]
                for e in kader:
                    p = e["playerPoolEntry"]["player"]
                    stat = next((x for x in p.get("stats", [])
                                 if x.get("statSourceId") == 0 and x.get("scoringPeriodId") == tag), None)
                    if not stat or not liga.gespielt(stat) or e["lineupSlotId"] == VERLETZT:
                        continue
                    wert = liga.wert(stat)
                    liga.tagesdaten.setdefault(mp, {}).setdefault(tag, {}).setdefault(s["teamId"], []).append(
                        (p["id"], e["lineupSlotId"], wert))
                    if e["lineupSlotId"] == BANK:
                        t["bank"] += wert
                        continue
                    name = re.sub(r"\s+", " ", p["fullName"])
                    x = t["spieler"].setdefault(p["id"], {"name": name, "punkte": 0, "spiele": 0})
                    x["punkte"] += wert
                    x["spiele"] += 1
                    if not t["bestes"] or wert > t["bestes"]["punkte"]:
                        t["bestes"] = {"name": name, "punkte": wert}

    liga.starter[mp] = {tid: t["spieler"] for tid, t in seiten.items()}

    teams = {}
    for tid, t in seiten.items():
        roh = t["roh"]
        gezaehlt = sum(
            (st.get("stats") or {}).get("42", 0)
            for e in (roh.get("rosterForMatchupPeriod") or {}).get("entries", [])
            for st in e["playerPoolEntry"]["player"].get("stats", [])[:1]
        )
        tagesspiele = sum(x["spiele"] for x in t["spieler"].values())
        spiele = int(gezaehlt or tagesspiele)
        tagessumme = sum(x["punkte"] for x in t["spieler"].values())
        kum = roh.get("cumulativeScore") or {}
        team = {
            "id": tid,
            "spiele": spiele,
            "bank": rund(t["bank"]),
            "bestes": t["bestes"] and {"name": t["bestes"]["name"], "punkte": rund(t["bestes"]["punkte"])},
            "top": [{"name": x["name"], "punkte": rund(x["punkte"]), "spiele": x["spiele"]}
                    for x in sorted(t["spieler"].values(), key=lambda x: -x["punkte"])[:3]],
        }
        if liga.punkte_liga:
            team["score"] = rund(roh.get("totalPoints") or tagessumme)
            if abs(team["score"] - tagessumme) > 1:
                print(f"  Hinweis: {liga.teamname(tid)}: ESPN sagt {team['score']}, "
                      f"Summe der Tage ist {rund(tagessumme)}.")
        else:
            team["stats"] = {int(k): v.get("score") or 0 for k, v in (kum.get("scoreByStat") or {}).items()}
            team["score"] = kum.get("wins", 0)
            team["unentschieden"] = kum.get("ties", 0)
        if gezaehlt and gezaehlt != tagesspiele:
            print(f"  Hinweis: {liga.teamname(tid)}: ESPN zählt {int(gezaehlt)} Spiele, Tagessumme {tagesspiele}.")
        team["schnitt"] = rund((team["score"] if liga.punkte_liga else tagessumme) / max(spiele, 1))
        teams[tid] = team

    matchups = []
    playoffs = False
    for m in liga.roh["schedule"]:
        if m["matchupPeriodId"] != mp or not m.get("away") or not m.get("home"):
            continue
        playoffs |= m.get("playoffTierType", "NONE") not in ("NONE", None)
        a, b = teams[m["home"]["teamId"]], teams[m["away"]["teamId"]]
        ergebnis = {"HOME": 1, "AWAY": -1, "TIE": 0}.get(m.get("winner"))
        if ergebnis is None:
            ergebnis = duell(liga, a, b)
        if ergebnis < 0:
            a, b = b, a
        mehr = a if a["spiele"] > b["spiele"] else b if b["spiele"] > a["spiele"] else None
        gleich = duell(liga, a, b, pro_spiel=True)
        matchups.append({
            "a": a, "b": b,  # a ist immer der Sieger
            "unentschieden": ergebnis == 0,
            "mehrSpiele": mehr and mehr["id"],
            "kippt": ergebnis != 0 and gleich < 0,  # bei gleicher Spielzahl hätte b gewonnen
        })
    if playoffs:
        namen = postseason.benennen(liga, mp)
        for m in matchups:
            m["art"], m["name"] = namen[frozenset((m["a"]["id"], m["b"]["id"]))]
    matchups.sort(key=lambda m: (postseason.FOLGE.get(m.get("art"), 0), m.get("name", ""), abs(m["a"]["score"] - m["b"]["score"])))

    # Jeder gegen jeden: Wie wäre die Woche gegen alle anderen gelaufen?
    alle = {}
    dabei = [t for m in matchups for t in (m["a"], m["b"])]
    for t in dabei:
        r = [duell(liga, t, u) for u in dabei if u is not t]
        alle[t["id"]] = {"siege": r.count(1), "niederlagen": r.count(-1), "unentschieden": r.count(0)}

    woche = {
        "nr": mp,
        "von": liga.datum(tage[0]).isoformat(),
        "bis": liga.datum(tage[-1]).isoformat(),
        "playoffs": playoffs,
        "matchups": matchups,
        "alle": alle,
    }
    woche["titel"] = titel(liga, woche)
    woche["schlagzeile"], woche["text"], held = erzaehle(liga, woche)
    woche["hauptspiel"] = matchups.index(held)  # dieses Matchup kommt aufs Spielfeld
    if not liga.punkte_liga:
        for m in matchups:  # Kategorien mit Namen für die Website
            m["kategorien"] = [
                {"name": STAT_NAMEN.get(k, str(k)), "a": rund(m["a"]["stats"].get(k, 0)),
                 "b": rund(m["b"]["stats"].get(k, 0)), "weniger": weniger, "quote": k in QUOTEN}
                for k, weniger in liga.kategorien.items()]
        for m in matchups:
            for t in (m["a"], m["b"]):
                t.pop("stats", None)
    return woche


def titel(liga, w):
    """Die Titel der Woche als Liste von Karten."""
    n = liga.teamname
    einheit = "Punkte" if liga.punkte_liga else "Wertpunkte"
    ms = [m for m in w["matchups"] if not m["unentschieden"]]
    dabei = [t for m in w["matchups"] for t in (m["a"], m["b"])]
    andere = len(dabei) - 1
    raus = []

    def karte(art, name, wer, wert, text):
        raus.append({"art": art, "titel": name, "wer": wer, "wert": wert, "text": text})

    staerke = (lambda t: t["score"]) if liga.punkte_liga else (lambda t: w["alle"][t["id"]]["siege"])
    best = max(dabei, key=staerke)
    if liga.punkte_liga:
        karte("team", "Team der Woche", n(best["id"]), f"{zahl(best['score'])}", f"Punkte, {zahl(best['schnitt'])} pro Spiel")
    else:
        karte("team", "Team der Woche", n(best["id"]), f"{staerke(best)} von {andere}",
              "So viele Gegner wären geschlagen worden")

    mit_top = [t for t in dabei if t["top"]]

    def spieler(art, name, teams):
        teams = [t for t in teams if t["top"]]
        if teams:
            t = max(teams, key=lambda t: t["top"][0]["punkte"])
            p = t["top"][0]
            karte(art, name, p["name"], zahl(p["punkte"]),
                  f"{einheit} in {p['spiele']} {'Spiel' if p['spiele'] == 1 else 'Spielen'} für {n(t['id'])}")

    if w["playoffs"]:  # Glück und Pech im Spielplan gibt es in der Postseason nicht mehr
        runde = postseason.runde(liga, w["nr"])
        titelspiele = [m for m in w["matchups"] if m["art"] == "titel"]
        spieler("mvp", "Finals-MVP" if runde == "Finale" else f"MVP im {runde}",
                [m["a"] for m in titelspiele] if runde == "Finale" else [m[k] for m in titelspiele for k in "ab"])
        spieler("trost", "Star der Consolation Ladder", [m[k] for m in w["matchups"] if m["art"] == "trost" for k in "ab"])
    verlierer = [m["b"] for m in ms]
    if verlierer and not w["playoffs"]:
        pech = max(verlierer, key=staerke)
        haette = w["alle"][pech["id"]]["siege"]
        if haette >= andere / 2:
            karte("pech", "Pechvogel", n(pech["id"]), f"{haette} von {andere}",
                  "So viele Gegner wären schlagbar gewesen, nur der eigene nicht")
        glueck = min((m["a"] for m in ms), key=staerke)
        haette = w["alle"][glueck["id"]]["siege"]
        if haette <= andere / 2:
            karte("glueck", "Glückspilz", n(glueck["id"]), f"{haette} von {andere}",
                  "So wenige Gegner wären schlagbar gewesen, einer reicht")
    if verlierer:
        diff = lambda m: m["a"]["score"] - m["b"]["score"]
        eng, klatsche = min(ms, key=diff), max(ms, key=diff)
        was = ("Punkt", "Punkte") if liga.punkte_liga else ("Kategorie", "Kategorien")
        for art, name, m in (("krimi", "Krimi der Woche", eng), ("klatsche", "Klatsche der Woche", klatsche)):
            karte(art, name, f"{n(m['a']['id'])} gegen {n(m['b']['id'])}",
                  zahl(diff(m)), f"{was[zahl(diff(m)) != '1']} Unterschied")

    if not w["playoffs"]:
        spieler("spieler", "Spieler der Woche", dabei)
    if mit_top:
        t = max(mit_top, key=lambda t: t["bestes"]["punkte"])
        karte("spiel", "Bestes Einzelspiel", t["bestes"]["name"], zahl(t["bestes"]["punkte"]),
              f"{einheit} an einem Abend für {n(t['id'])}")
    t = max(dabei, key=lambda t: t["bank"])
    if t["bank"] > 0:
        karte("bank", "Vergoldete Bank", n(t["id"]), zahl(t["bank"]), f"{einheit} auf der Bank liegen lassen")
    return raus


def erzaehle(liga, w):
    """Schlagzeile, zwei bis drei Sätze und das Matchup, um das es geht."""
    n = lambda t: liga.teamname(t["id"])
    ms = [m for m in w["matchups"] if not m["unentschieden"]]
    if not ms:
        return "Alles unentschieden", "Kein einziger Sieger in dieser Woche.", w["matchups"][0]
    dabei = [t for m in w["matchups"] for t in (m["a"], m["b"])]
    diff = lambda m: m["a"]["score"] - m["b"]["score"]
    eng, klatsche = min(ms, key=diff), max(ms, key=diff)
    rang = sorted(dabei, key=lambda t: -w["alle"][t["id"]]["siege"])
    pech = next((m["b"] for m in ms if m["b"] is rang[1]), None)
    stand = lambda m: " zu ".join(
        zahl(m[k]["score"]) if m["a"]["score"] % 1 == m["b"]["score"] % 1 == 0
        else f"{m[k]['score']:,.1f}".translate(str.maketrans(",.", ".,")) for k in "ab")
    kippt = [m for m in ms if m["kippt"]]
    held = next(m for m in w["matchups"] if rang[0] in (m["a"], m["b"]))
    if w["playoffs"]:
        return postseason.erzaehle(liga, w, stand)
    abstand = lambda m: (menge(diff(m), "Punkt", "Punkten") if liga.punkte_liga
                         else menge(diff(m), "Kategorie", "Kategorien"))

    if liga.punkte_liga and diff(eng) <= 0.015 * eng["a"]["score"]:
        kopf = f"Nur {menge(diff(eng), 'Punkt', 'Punkte')} zwischen {n(eng['a'])} und {n(eng['b'])}"
        saetze = [f"Am Ende steht es {stand(eng)}."]
        held = eng
    elif pech:
        kopf = f"Zweitstärkstes Team der Woche und trotzdem verloren: {n(pech)}"
        saetze = [f"Einzig {n(rang[0])} war noch stärker, und genau das war der Gegner."
                  if any(m["a"] is rang[0] and m["b"] is pech for m in ms) else "Der Spielplan kann grausam sein."]
        held = next(m for m in ms if m["b"] is pech)
    elif liga.punkte_liga and diff(klatsche) >= 0.35 * klatsche["b"]["score"]:
        kopf = f"Klatsche der Woche: {n(klatsche['a'])} gegen {n(klatsche['b'])}, {stand(klatsche)}"
        saetze = []
        held = klatsche
    elif len(kippt) >= 2:
        kopf = f"Mehr Spiele, mehr Siege: {len(kippt)} von {len(ms)} Matchups hingen am Spielplan"
        saetze = []
    elif liga.punkte_liga:
        kopf = f"{zahl(rang[0]['score'])} Punkte: An {n(rang[0])} kam niemand vorbei"
        saetze = []
    else:
        kopf = f"Stärkstes Team der Woche: {n(rang[0])}"
        saetze = []

    if held is not klatsche:
        saetze.append(f"Am deutlichsten wurde es bei {n(klatsche['a'])} gegen {n(klatsche['b'])} "
                      f"mit {abstand(klatsche)} Unterschied.")
    elif eng is not klatsche:
        saetze.append(f"Am engsten war es bei {n(eng['a'])} gegen {n(eng['b'])} "
                      f"mit {abstand(eng)} Unterschied.")
    if len(kippt) == 1:
        saetze.append(f"Bei gleicher Spielzahl hätte {n(kippt[0]['b'])} gegen {n(kippt[0]['a'])} gewonnen.")
    elif kippt and "Mehr Spiele" in kopf:
        saetze.append("Pro Spiel gerechnet hätte dort jeweils die andere Seite gewonnen.")
        held = kippt[0]
    elif kippt:
        saetze.append(f"{len(kippt)} von {len(ms)} Matchups wären bei gleicher Spielzahl andersherum ausgegangen.")
    else:
        saetze.append("An der Zahl der Spiele lag es diesmal nirgends.")
    return kopf, " ".join(saetze), held


# ---------------------------------------------------------------- Was wusste man damals?
#
# Jede Woche ist so gerechnet, als wäre es der Montag danach. Spielerwerte zählen nur bis
# zum letzten Tag der Woche. Was sich nicht zurückrechnen lässt (Verletzungsliste mit
# Rückkehrterminen, ESPN-Prognosen), wird am Montag in stand-XX.json festgehalten. Für Wochen,
# die erst später berechnet wurden, gelten stattdessen verpasste Spiele und die Vorsaison.

def verletzungsliste():
    """ESPNs Verletzungsliste: {spieler_id: {"status", "zurueck"}}. Leer, wenn sie nicht erreichbar ist."""
    liste = {}
    try:
        antwort = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries", timeout=20)
        for club in antwort.json().get("injuries", []):
            for x in club.get("injuries", []):
                treffer = re.search(r"/id/(\d+)", json.dumps(x.get("athlete", {}).get("links", [])))
                if treffer:
                    liste[int(treffer.group(1))] = {
                        "status": "OUT" if x.get("status", "").lower().startswith("out") else "DAY_TO_DAY",
                        "zurueck": (x.get("details") or {}).get("returnDate")}
    except (requests.RequestException, ValueError) as fehler:
        print(f"::warning::Verletzungsliste nicht erreichbar ({type(fehler).__name__}), es zählt nur der Status.")
    return liste


def tageswerte(liga, karte):
    werte = {}
    for s in karte["player"].get("stats", []):
        if (s.get("statSourceId") == 0 and s.get("scoringPeriodId", 0) > 0
                and s.get("seasonId", liga.saison) == liga.saison and liga.gespielt(s)):
            werte[s["scoringPeriodId"]] = liga.wert(s)
    return werte


def saisonschnitt(liga, spieler, saison, quelle=0, mindestens=1):
    """Schnitt pro Spiel über eine ganze Saison. quelle 0 = echte Werte, 1 = ESPN-Prognose"""
    for s in spieler.get("stats", []):
        if s.get("statSourceId") == quelle and s.get("statSplitTypeId") == 0 and s.get("seasonId") == saison:
            spiele = (s.get("stats") or {}).get("42") or 0
            if spiele >= mindestens:
                return liga.wert(s) / spiele
            if quelle == 1:
                return s.get("appliedAverage") or None
    return None


def prognose(liga, spieler):
    return saisonschnitt(liga, spieler, liga.saison, quelle=1)


def kader_am_ende(liga, nr, bis, meldungen):
    """Kader am letzten Tag der Woche, Trades vom Wochenende eingerechnet."""
    kader = {t: list(ids) for t, ids in liga.kader_ende[nr].items()}
    for t, team in liga.teams.items():  # Teams ohne Matchup (Freilos in den Playoffs)
        kader.setdefault(t, [e["playerId"] for e in (team.get("roster") or {}).get("entries", [])])
    for t in meldungen:
        if 0 <= bis - liga.tag(liga.datum_us(t["datum"])) <= 1:
            for von, nach, pid in t["wege"]:
                if pid in kader[von] and pid not in kader[nach]:
                    kader[von].remove(pid)
                    kader[nach].append(pid)
    return kader


def festhalten(liga, nr, bis, meldungen, live):
    kader = kader_am_ende(liga, nr, bis, meldungen)
    stand = {"kader": {str(t): ids for t, ids in kader.items()}, "ausfaelle": None, "prognose": {}}
    if live:
        alle = {p for ids in kader.values() for p in ids} | {w[2] for t in meldungen for w in t["wege"]}
        liste, stand["ausfaelle"] = verletzungsliste(), {}
        for pid, karte in liga.spielerkarten(alle).items():
            p = karte["player"]
            if p.get("injuryStatus") in ("OUT", "DAY_TO_DAY"):
                stand["ausfaelle"][str(pid)] = {"status": p["injuryStatus"],
                                                "zurueck": liste.get(pid, {}).get("zurueck")}
            wert = prognose(liga, p)
            if wert:
                stand["prognose"][str(pid)] = rund(wert)
    return stand


def kaderrechner(liga, stand):
    spieler = {}
    for pid, karte in liga.kartei.items():
        p = karte["player"]
        start = (stand["prognose"].get(str(pid)) or saisonschnitt(liga, p, liga.saison - 1, mindestens=20)
                 or prognose(liga, p))
        spieler[pid] = {"name": re.sub(r"\s+", " ", p["fullName"]), "club": p.get("proTeamId"),
                        "slots": p.get("eligibleSlots") or [], "prognose": start, "tage": tageswerte(liga, karte)}
    ausfaelle = stand.get("ausfaelle")
    if ausfaelle is not None:
        ausfaelle = {int(p): {"status": a["status"], "zurueck": liga.tag(dt.date.fromisoformat(a["zurueck"])) if a["zurueck"] else None}
                     for p, a in ausfaelle.items()}
    return power.Kaderrechner(spieler, liga.plan, *liga.plaetze(), ausfaelle)


def leistungen(liga, wochen):
    return [{t["id"]: t["score"] if liga.punkte_liga else t["schnitt"] * t["spiele"]
             for m in w["matchups"] for t in (m["a"], m["b"])} for w in wochen]


def rueckblick(liga, wochen, stand, meldungen):
    """Alles, was mehr als diese eine Woche braucht, mit dem Wissen vom Ende der letzten Woche in der Liste."""
    w = wochen[-1]
    tag = liga.tag(dt.date.fromisoformat(w["bis"]))
    rechner = kaderrechner(liga, stand)
    kader = {int(t): [p for p in ids if p in rechner.spieler] for t, ids in stand["kader"].items()}
    rechner.ersatz = ersatzniveau(rechner, kader, tag)
    davor = wochen[-2] if len(wochen) > 1 else {}
    trades = [{"tag": liga.tag(liga.datum_us(t["datum"])), "wege": t["wege"]} for t in meldungen]
    trades = [t for t in trades if t["tag"] <= tag]

    regulaer = [x for x in wochen if not x["playoffs"]]  # Tabelle und Spielplan enden mit der regulären Saison
    w["regulaer"] = len(regulaer)
    w["check"] = spiele_check(wochen)
    w["trades"] = bewerte_trades(liga, wochen, meldungen, rechner, tag)
    w["tabelle"] = tabelle(liga, regulaer)

    mitten = [(liga.tag(dt.date.fromisoformat(x["von"])) + liga.tag(dt.date.fromisoformat(x["bis"]))) / 2 for x in wochen]
    verlauf = [{"punkte": p, "mitte": m} for p, m in zip(leistungen(liga, wochen), mitten)]
    liste = power.rangliste(rechner, kader, tag, verlauf, trades, liga.datum)
    plaetze = {z["id"]: z["platz"] for z in davor.get("power", {}).get("liste", [])}
    for z in liste:
        z["vorher"] = plaetze.get(z["id"])
    w["power"] = {"stand": w["bis"], "liste": liste}

    w["vorschau"] = vorschau(liga, wochen, rechner, kader, tag, {z["id"]: z["form"] for z in liste})
    w["playoffs_chancen"] = playoff_chancen(liga, w, liste, davor)

    w["tipps"] = extras.tipp_rueckblick(wochen)
    w["verlauf"] = extras.verlauf(wochen, list(liga.teams))
    w["kader"] = {t: extras.kaderliste(rechner, ids, trades, t, tag, liga.datum) for t, ids in kader.items()}
    if w["playoffs"]:
        w["post"] = postseason.ueberblick(liga, wochen)
        b = postseason.breakout(rechner, liga.starter[w["nr"]], liga.tag(dt.date.fromisoformat(w["von"])))
        if b:
            w["text"] += f" Breakout der Woche: {b['name']} mit {zahl(b['schnitt'])} pro Spiel, vorher waren es {zahl(b['vorher'])}."
            w["titel"].insert(2, {"art": "breakout", "titel": "Breakout der Woche", "wer": b["name"], "wert": f"+{zahl(b['mehr'])}",
                                  "text": f"pro Spiel über dem eigenen Schnitt, für {liga.teamname(b['team'])}"})

    w["karussell"] = extras.karussell(rechner, kader, trades, liga.datum, tag)
    w["traumteam"] = extras.traumteam(rechner, liga.starter[w["nr"]])
    w["draft"] = extras.draft_rueckblick(rechner, liga.picks, tag)
    if liga.punkte_liga:
        w["tausch"] = extras.spielplan_tausch(regulaer, list(liga.teams))
        w["aufstellung"] = extras.aufstellungs_check(rechner, liga.tagesdaten[w["nr"]], w, davor.get("aufstellung"))
        w["conferences"] = extras.conferences(regulaer, liga.conferences())
        w["rekorde"] = extras.rekorde(wochen)


# ---------------------------------------------------------------- Trades benoten

def ersatzniveau(rechner, kader, tag):
    """Was ein ordentlicher freier Spieler damals brachte. Nur was darüber liegt, ist im Trade etwas wert."""
    vergeben = {p for ids in kader.values() for p in ids}
    beste = sorted((rechner.niveau(p, tag) for p, s in rechner.spieler.items()
                    if p not in vergeben and sum(d <= tag for d in s["tage"]) >= 3), reverse=True)[:10]
    return ERSATZ * sum(beste) / len(beste) if beste else 0


def bewerte_trades(liga, wochen, meldungen, rechner, heute):
    """Alle Trades bis zum Tag heute, benotet mit den Leistungen bis zum Tag heute."""
    ersatz = rechner.ersatz
    trades = []
    for t in meldungen:
        datum = liga.datum_us(t["datum"])
        tag = liga.tag(datum)
        if tag > heute:
            continue
        spieler = {}
        for _, _, pid in t["wege"]:
            s = rechner.spieler.get(pid)
            if not s:
                spieler[pid] = {"name": "Unbekannt", "vorher": 0, "prognose": False,
                                "seit": None, "spiele": 0, "moeglich": 0, "wert": 0, "ruf": 0}
                continue
            davor = [v for d, v in s["tage"].items() if d <= tag]
            danach = [v for d, v in s["tage"].items() if tag < d <= heute]
            geschaetzt = len(davor) < 3
            vorher = rechner.niveau(pid, tag) if geschaetzt else sum(davor) / len(davor)
            # Wer nicht spielt, bringt nichts: Es zählen die echten Punkte aus echten Spielen.
            # Nur direkt nach dem Trade füllt der Schnitt von vorher die fehlenden Spiele auf.
            moeglich = max(len(danach), sum(tag < d <= heute for d in rechner.plan.get(s["club"], ())))
            puffer = max(0, VORLAUF - moeglich)
            spieler[pid] = {
                "name": s["name"],
                "vorher": rund(vorher),
                "prognose": geschaetzt,
                "seit": rund(sum(danach) / len(danach)) if danach else None,
                "spiele": len(danach),
                "moeglich": moeglich,
                "wert": max(0, sum(danach) + puffer * vorher - ersatz * (len(danach) + puffer)),
                "ruf": max(0, vorher - ersatz * 0.5),
            }
        seiten = []
        for tid in sorted({x for w in t["wege"] for x in w[:2]}):
            rein = [spieler[p] for von, nach, p in t["wege"] if nach == tid]
            weg = [spieler[p] for von, nach, p in t["wege"] if von == tid]
            plus, minus = sum(p["wert"] for p in rein), sum(p["wert"] for p in weg)
            anteil = plus / (plus + minus) if plus + minus else 0.5
            seiten.append({
                "id": tid,
                "note": next(note for grenze, note in NOTEN if anteil >= grenze),
                "anteil": round(anteil, 3),
                "bilanz": rund(plus - minus),
                "bekommt": [{k: p[k] for k in ("name", "vorher", "prognose", "seit", "spiele", "moeglich")} for p in rein],
            })
        seiten.sort(key=lambda s: -s["bilanz"])
        trades.append({
            "datum": datum.isoformat(),
            "woche": next(w["nr"] for w in wochen if datum.isoformat() <= w["bis"]),
            "vorlaeufig": heute - tag < 14,
            "groesse": rund(sum(p["ruf"] for p in spieler.values())),
            "seiten": seiten,
            "text": trade_text(liga, seiten, max((p["spiele"] for p in spieler.values()), default=0), spieler.values()),
        })
    trades.sort(key=lambda t: t["datum"], reverse=True)
    if trades:
        max(trades, key=lambda t: t["groesse"])["blockbuster"] = True
    return trades


def trade_text(liga, seiten, spiele, spieler):
    satz = trade_urteil(liga, seiten, spiele)
    # Lange Ausfälle gehören dazu, sonst sieht der Schnitt besser aus, als der Trade war.
    selten = [p for p in spieler if 0 < p["spiele"] < p["moeglich"] / 2 and p["moeglich"] >= VORLAUF]
    if selten and spiele >= 3 and "Pech" not in satz:
        p = max(selten, key=lambda p: p["ruf"])
        satz += f" {p['name']} war seitdem nur in {p['spiele']} von {p['moeglich']} Spielen dabei."
    return satz


def trade_urteil(liga, seiten, spiele):
    oben, unten = seiten[0], seiten[-1]
    a, b = liga.teamname(oben["id"]), liga.teamname(unten["id"])
    if spiele == 0:
        return "Seit dem Trade hat noch niemand gespielt. Die Noten beruhen auf den Leistungen davor."
    if spiele < 3:
        return "Noch zu früh für ein Urteil. Bisher zählen vor allem die Leistungen vor dem Trade."
    ausfall = [p for p in unten["bekommt"] if p["spiele"] < p["moeglich"] / 2 and p["moeglich"] >= VORLAUF]
    if oben["note"] == 3 and unten["note"] == 3:
        return "Fairer Tausch: Beide Seiten bekommen ungefähr das, was sie abgegeben haben."
    if oben["note"] == 1 and ausfall:
        p = max(ausfall, key=lambda p: p["vorher"])
        wann = f"nur in {p['spiele']} von {p['moeglich']} Spielen dabei" if p["spiele"] else "in keinem einzigen Spiel dabei"
        return f"{a} profitiert auch vom Pech der anderen Seite: {p['name']} war seitdem {wann}."
    if oben["note"] == 1 and unten["note"] == 6:
        return f"Das war Diebstahl bei Tageslicht. {a} sagt danke, {b} sollte die Trade-Anfragen erst mal stummschalten."
    if oben["note"] == 1:
        return f"Klarer Gewinner: {a}. Für {b} hat sich der Deal bisher nicht gelohnt."
    if oben["note"] == 2 and unten["note"] >= 5:
        return f"Vorteil {a}. {b} braucht von den neuen Spielern deutlich mehr."
    if oben["note"] == 2:
        return f"Leichter Vorteil für {a}, aber {b} kann das noch drehen."
    return f"Eng beieinander, mit kleinem Vorteil für {a}."


# ---------------------------------------------------------------- Ausblick

def vorschau(liga, wochen, rechner, kader, tag, form):
    """Favoriten für die nächste Woche und wie oft die Vorschau bisher richtig lag."""
    richtig = gesamt = 0
    for alt, neu in zip(wochen, wochen[1:]):
        getippt = {frozenset((d["a"]["id"], d["b"]["id"])): d["a"]["id"]
                   for d in (alt.get("vorschau") or {}).get("duelle", [])}
        for m in neu["matchups"]:
            tipp = getippt.get(frozenset((m["a"]["id"], m["b"]["id"])))
            if tipp and not m["unentschieden"]:
                gesamt += 1
                richtig += tipp == m["a"]["id"]

    nr = wochen[-1]["nr"] + 1
    paare = [(m["home"]["teamId"], m["away"]["teamId"]) for m in liga.roh["schedule"]
             if m["matchupPeriodId"] == nr and m.get("home") and m.get("away")]
    namen, runde = postseason.benennen(liga, nr), postseason.runde(liga, nr)
    tage = liga.kalendertage(nr)
    if not paare or not tage:
        return None
    erwartet = ausblick.naechste_woche(rechner, kader, tag, tage, form)
    laenge = max(1, round(len(tage) / 7))
    duelle = []
    for x, y in paare:
        if x not in erwartet or y not in erwartet:
            continue
        chance = ausblick.siegchance(erwartet[x]["index"], erwartet[y]["index"], laenge)
        if chance < 0.5:
            x, y, chance = y, x, 1 - chance
        art, name = namen.get(frozenset((x, y)), (None, None))
        duelle.append({"chance": round(chance, 3), **({"art": art, "name": name} if art else {}), **{
            k: {"id": t, "spiele": round(erwartet[t]["spiele"]), "punkte": round(erwartet[t]["punkte"])}
            for k, t in (("a", x), ("b", y))}})
    duelle.sort(key=lambda d: (postseason.FOLGE.get(d.get("art"), 0), d.get("name", ""), d["chance"]))
    return {"nr": nr, "runde": runde, "frei": postseason.freilose(liga, nr), "von": liga.datum(tage[0]).isoformat(), "bis": liga.datum(tage[-1]).isoformat(),
            "duelle": duelle, "bilanz": {"richtig": richtig, "gesamt": gesamt}}


def playoff_chancen(liga, w, liste, davor):
    plan = liga.roh["settings"]["scheduleSettings"]
    letzte, plaetze = plan.get("matchupPeriodCount") or 0, plan.get("playoffTeamCount") or 0
    if w["nr"] > letzte or not plaetze:
        return None
    rest = defaultdict(list)
    for m in liga.roh["schedule"]:
        if w["nr"] < m["matchupPeriodId"] <= letzte and m.get("home") and m.get("away"):
            rest[m["matchupPeriodId"]].append((m["home"]["teamId"], m["away"]["teamId"]))
    laengen = plan.get("playoffMatchupPeriodLengthByRound") or {}
    chancen = ausblick.saison_durchspielen(
        # Anfangs die Stärke von heute, später die mit den Rückkehrern
        staerke={z["id"]: [z["power"]] * power.HORIZONT + [z["spaeter"]] for z in liste},
        tabelle={z["id"]: (z["ist"], z["punkte"] / w["nr"]) for z in w["tabelle"]},
        gespielt=w["nr"], rest=[rest[k] for k in sorted(rest)], plaetze=plaetze,
        divisionen={t: x.get("divisionId") for t, x in liga.teams.items()},
        laengen=[laengen[k] for k in sorted(laengen, key=int)], zufall=w["nr"])
    vorher = {z["id"]: z["playoffs"] for z in ((davor.get("playoffs_chancen") or {}).get("liste", []))}
    zeilen = [{"id": t, **c, "vorher": vorher.get(t)} for t, c in chancen.items()]
    zeilen.sort(key=lambda z: (-z["playoffs"], -z["titel"]))
    return {"plaetze": plaetze, "restwochen": letzte - w["nr"], "liste": zeilen}


# ---------------------------------------------------------------- Saison

def spiele_check(wochen):
    """Wie oft gewinnt das Team mit mehr Spielen? Gesamt und nach Größe des Vorsprungs."""
    stufen = [["1 bis 2 Spiele mehr", 1, 2, 0, 0], ["3 bis 4 Spiele mehr", 3, 4, 0, 0], ["5 oder mehr", 5, 999, 0, 0]]
    gesamt = gewonnen = 0
    for w in wochen:
        for m in w["matchups"]:
            if m["unentschieden"] or not m["mehrSpiele"]:
                continue
            vorsprung = abs(m["a"]["spiele"] - m["b"]["spiele"])
            sieg = m["mehrSpiele"] == m["a"]["id"]
            gesamt += 1
            gewonnen += sieg
            for s in stufen:
                if s[1] <= vorsprung <= s[2]:
                    s[3] += 1
                    s[4] += sieg
    return {"gesamt": gesamt, "gewonnen": gewonnen,
            "stufen": [{"name": s[0], "gesamt": s[3], "gewonnen": s[4]} for s in stufen]}


def tabelle(liga, wochen):
    """Tabelle nach diesen Wochen: Siege, dann Gesamtpunkte (Kategorien-Ligen: gewonnene Kategorien)."""
    zeilen = []
    for tid in liga.teams:
        ist = soll = punkte = niederlagen = 0
        for w in wochen:
            for m in w["matchups"]:
                if tid not in (m["a"]["id"], m["b"]["id"]):
                    continue
                sieger = m["a"]["id"] == tid
                ist += 0.5 if m["unentschieden"] else sieger
                niederlagen += not m["unentschieden"] and not sieger
                punkte += (m["a"] if sieger else m["b"])["score"]
                r = w["alle"].get(tid) or w["alle"].get(str(tid))
                soll += (r["siege"] + r["unentschieden"] / 2) / max(sum(r.values()), 1)
        zeilen.append({"id": tid, "ist": ist, "niederlagen": niederlagen, "soll": rund(soll),
                       "glueck": rund(ist - soll), "punkte": rund(punkte)})
    zeilen.sort(key=lambda z: (-z["ist"], z["niederlagen"], -z["punkte"]))
    for i, z in enumerate(zeilen, 1):
        z["platz"] = i
    return zeilen


# ---------------------------------------------------------------- Ablauf

def zugang():
    liga_id = os.environ.get("LEAGUE_ID", "").strip()
    treffer = re.search(r"leagueId=(\d+)", liga_id) or re.fullmatch(r"\D*(\d+)\D*", liga_id)
    s2 = os.environ.get("ESPN_S2", "").strip().strip("\"'")
    swid = os.environ.get("SWID", "").strip().strip("\"'")
    if s2 and "%" not in s2:
        s2 = quote(s2, safe="")
    if swid and not swid.startswith("{"):
        swid = "{" + swid.strip("{}") + "}"
    return (int(treffer.group(1)) if treffer else None), s2, swid


def main(beispiel=False):
    liga_id, s2, swid = zugang()
    if not liga_id:
        if os.environ.get("LEAGUE_ID", "").strip():
            abbruch("LEAGUE_ID enthält keine Zahl. Gemeint ist die Zahl hinter leagueId= in der Adresse eurer Liga.")
        print("::notice::Noch keine Zugangsdaten hinterlegt. Die Beispieldaten bleiben stehen.")
        return
    saison = int(os.environ.get("SEASON") or saison_heute())
    alt = lies(DATEN / "index.json")
    pause = alt and not alt.get("beispiel") and alt["saison"] < saison and alt["wochen"]
    try:
        liga = Liga(liga_id, saison, s2, swid)
    except ESPNAccessDenied:
        abbruch("ESPN lässt uns nicht rein. Meistens sind die Cookies abgelaufen: "
                "ESPN_S2 und SWID neu aus dem Browser kopieren und die Secrets aktualisieren.")
    except ESPNInvalidLeague:
        if pause:
            print(f"::notice::Die Liga ist für {saison} noch nicht angelegt. Die Saison {alt['saison']} bleibt stehen.")
            return
        abbruch(f"ESPN kennt diese Liga in der Saison {saison} nicht. Stimmt die LEAGUE_ID?")

    if alt and alt.get("beispiel") and not beispiel:
        for datei in DATEN.rglob("*.json"):
            datei.unlink()
        print("Beispieldaten entfernt.")

    ordner = DATEN / str(saison)
    fertig = liga.fertige_matchups()
    if pause and not fertig:
        print(f"::notice::In der neuen Saison ist noch keine Woche vorbei. Die Saison {alt['saison']} bleibt stehen.")
        return
    trade_fehler, meldungen = False, []
    try:
        meldungen = liga.trade_meldungen()
    except ESPNAccessDenied:
        trade_fehler = True
        print("::warning::Die Trades sind nur mit gültigen Cookies lesbar, der Rest ist fertig.")

    # 1. Welche Wochen fehlen? Fertige bleiben, wie sie sind. Nur direkt nach dem Wochenende
    #    wird die letzte noch einmal geholt, weil ESPN Stats manchmal nachträglich korrigiert.
    wochen, offen, neu, alte = [], {}, set(), {}
    for mp, tage in fertig.items():
        woche, stand = lies(ordner / f"woche-{mp:02d}.json"), lies(ordner / f"stand-{mp:02d}.json")
        frisch = mp == max(fertig) and liga.heute - tage[-1] <= 3
        if (neu or woche is None or stand is None or frisch or woche.get("version") != VERSION
                or os.environ.get("ALLES_NEU") == "1"):
            print(f"Woche {mp}: {liga.datum(tage[0])} bis {liga.datum(tage[-1])}")
            alte[mp] = woche
            woche = werte_woche_aus(liga, mp, tage)
            woche["version"] = VERSION
            offen[mp] = (stand, frisch)
            neu.add(mp)
        wochen.append(woche)

    # 2. Spielerkarten für alle, die irgendwo gebraucht werden
    if neu:
        liga.picks = liga.draft()
        gebraucht = {p for k in liga.kader_ende.values() for ids in k.values() for p in ids}
        gebraucht |= {p for k in liga.starter.values() for x in k.values() for p in x}
        gebraucht |= {p["playerId"] for p in liga.picks}
        gebraucht |= {w[2] for t in meldungen for w in t["wege"]}
        gebraucht |= {p.get("id") or p["player"]["id"] for p in liga.freie_spieler()}
        gebraucht |= {e["playerId"] for t in liga.teams.values() for e in (t.get("roster") or {}).get("entries", [])}
        liga.spielerkarten(gebraucht)

    # 3. Der Reihe nach auswerten, jede Woche nur mit dem Wissen von damals
    for i, w in enumerate(wochen):
        if w["nr"] not in neu:
            continue
        stand, frisch = offen[w["nr"]]
        bis = liga.tag(dt.date.fromisoformat(w["bis"]))
        if stand is None:
            stand = festhalten(liga, w["nr"], bis, meldungen, live=frisch)
        rueckblick(liga, wochen[:i + 1], stand, meldungen)
        # Tipps gelten so, wie sie zuerst online standen. Sonst ließe sich die Trefferquote nachträglich schönrechnen.
        damals = ((alte.get(w["nr"]) or {}).get("vorschau") or {}).get("duelle")
        if damals and w["vorschau"]:
            w["vorschau"]["duelle"] = damals
        schreibe(ordner / f"woche-{w['nr']:02d}.json", w)
        schreibe(ordner / f"stand-{w['nr']:02d}.json", stand)

    schreibe(DATEN / "index.json", {
        "beispiel": beispiel,
        "liga": liga.name,
        "saison": saison,
        "stand": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "typ": "punkte" if liga.punkte_liga else "kategorien",
        "teams": {str(i): {"name": liga.teamname(i), "kurz": t.get("abbrev", "")} for i, t in liga.teams.items()},
        "wochen": [{"nr": w["nr"], "von": w["von"], "bis": w["bis"],
                    **({"runde": w["post"]["runde"]} if w["playoffs"] else {})} for w in wochen],
        "tradeFehler": trade_fehler,
        "push": melden.app_id(),  # öffentlich, die Website braucht sie für die Glocke
    })
    bericht = f"Fertig: {len(wochen)} Wochen ({len(neu)} neu berechnet), {len(wochen[-1]['trades']) if wochen else 0} Trades."
    print(bericht)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(bericht + "\n")


if __name__ == "__main__":
    for warten in (60, 180, None):  # ESPN hat manchmal Aussetzer: dann noch zweimal versuchen
        try:
            main()
            break
        except (requests.RequestException, ESPNUnknownError) as fehler:
            if warten is None:
                abbruch(f"ESPN antwortet gerade nicht ({type(fehler).__name__}). Der nächste Lauf holt es nach.")
            print(f"::warning::ESPN antwortet nicht ({type(fehler).__name__}), neuer Versuch in {warten} Sekunden.")
            time.sleep(warten)
