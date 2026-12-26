"""
Zusatzauswertungen für den Wochenreport. Alle Funktionen bekommen nur Daten bis zum Stichtag.
"""

import datetime as dt
from collections import Counter, defaultdict

BANK, VERLETZT = 12, 13
POSITIONEN = ("PG", "SG", "SF", "PF", "C")


def laenge(woche):
    """1 für eine normale Woche, 2 für eine Doppelwoche (All-Star-Pause, Finale)."""
    tage = (dt.date.fromisoformat(woche["bis"]) - dt.date.fromisoformat(woche["von"])).days + 1
    return max(1, round(tage / 7))


def karussell(rechner, kader, trades, datum, tag):
    """Spieler, die mindestens zweimal getauscht wurden, mit allen Stationen."""
    wege = defaultdict(list)
    for t in sorted(trades, key=lambda t: t["tag"]):
        for von, zu, pid in t["wege"]:
            wege[pid].append((t["tag"], von, zu))
    besitzer = {p: t for t, ids in kader.items() for p in ids}
    raus = []
    for pid, w in wege.items():
        if len(w) < 2 or pid not in rechner.spieler:
            continue
        stationen, start = [], 0
        for i, (wann, von, zu) in enumerate(w + [(tag, w[-1][2], None)]):
            werte = [v for d, v in rechner.spieler[pid]["tage"].items() if start < d <= wann]
            stationen.append({"team": von, "seit": datum(start).isoformat() if start else None,
                              "spiele": len(werte), "schnitt": round(sum(werte) / len(werte), 1) if werte else None})
            start = wann
        raus.append({"name": rechner.spieler[pid]["name"], "trades": len(w), "stationen": stationen,
                     "nochDa": besitzer.get(pid) == w[-1][2]})
    raus.sort(key=lambda x: (-x["trades"], x["name"]))
    beteiligt = Counter(t for x in trades for t in {i for w in x["wege"] for i in w[:2]})
    return {"spieler": raus, "teams": [{"id": t, "trades": n} for t, n in beteiligt.most_common()], "gesamt": len(trades)}


def spielplan_tausch(wochen, teams):
    """Wie viele Siege hätte jedes Team mit dem Spielplan der anderen?"""
    punkte, gegner = [], []
    for w in wochen:
        p, g = {}, {}
        for m in w["matchups"]:
            a, b = m["a"], m["b"]
            p[a["id"]], p[b["id"]] = a["score"], b["score"]
            g[a["id"]], g[b["id"]] = b["id"], a["id"]
        punkte.append(p)
        gegner.append(g)
    zeilen = []
    for t in teams:
        siege = {}
        for plan in teams:
            n = 0
            for p, g in zip(punkte, gegner):
                if t not in p or plan not in g:
                    continue
                gegen = g[plan] if g[plan] != t else plan  # gegen sich selbst geht nicht: dann ist es das Duell der beiden
                n += (p[t] > p[gegen]) + (p[t] == p[gegen]) / 2
            siege[plan] = n
        andere = {k: v for k, v in siege.items() if k != t}
        gut, schlecht = max(andere, key=andere.get), min(andere, key=andere.get)
        zeilen.append({"id": t, "echt": siege[t], "best": andere[gut], "bestPlan": gut,
                       "schlecht": andere[schlecht], "schlechtPlan": schlecht})
    return sorted(zeilen, key=lambda z: (-z["echt"], -z["best"]))


def traumteam(rechner, starter):
    """Beste fünf der Woche nach Punkten und schwächste fünf nach Schnitt. starter: {team: {id: {...}}}"""
    alle = {pid: (t, x) for t, liste in starter.items() for pid, x in liste.items() if pid in rechner.spieler}
    plaetze = list(range(5))

    def elf(reihe):
        belegt = rechner.aufstellung(reihe, plaetze)
        return [{"pos": POSITIONEN[i], "name": alle[p][1]["name"], "team": alle[p][0], "spiele": alle[p][1]["spiele"],
                 "punkte": round(alle[p][1]["punkte"], 1), "schnitt": round(alle[p][1]["punkte"] / alle[p][1]["spiele"], 1)}
                for i, p in sorted(belegt.items())]

    oft = [p for p, (_, x) in alle.items() if x["spiele"] >= 3]
    if len(oft) < 15:  # kurze Wochen
        oft = [p for p, (_, x) in alle.items() if x["spiele"] >= 2]
    return {"traum": elf(sorted(alle, key=lambda p: -alle[p][1]["punkte"])),
            "gurken": elf(sorted(oft, key=lambda p: alle[p][1]["punkte"] / alle[p][1]["spiele"]))}


def aufstellungs_check(rechner, tagesdaten, woche, davor):
    """
    Wie viel wäre mit der besten Aufstellung an jedem Tag drin gewesen?
    tagesdaten: {tag: {team: [(id, slot, wert)]}} nur mit Spielern, die gespielt haben
    """
    moeglich, spiele = Counter(), Counter()
    limit = rechner.limit and rechner.limit * laenge(woche)
    for _, teams in sorted(tagesdaten.items()):
        for t, liste in teams.items():
            if limit and spiele[t] >= limit:
                continue
            werte = {p: w for p, slot, w in liste if slot != VERLETZT and p in rechner.spieler and w > 0}
            start = rechner.aufstellung(sorted(werte, key=lambda p: -werte[p])).values()
            moeglich[t] += sum(werte[p] for p in start)
            spiele[t] += len(start)
    summe = {z["id"]: z for z in (davor or {}).get("teams", [])}
    teams, gekippt = [], []
    for m in woche["matchups"]:
        for x in (m["a"], m["b"]):
            best = max(moeglich[x["id"]], x["score"])
            alt = summe.get(x["id"], {"echtGesamt": 0, "bestGesamt": 0})
            echt_g, best_g = alt["echtGesamt"] + x["score"], alt["bestGesamt"] + best
            teams.append({"id": x["id"], "echt": x["score"], "best": round(best, 1), "quote": round(x["score"] / best, 4) if best else 1,
                          "echtGesamt": round(echt_g, 1), "bestGesamt": round(best_g, 1),
                          "quoteGesamt": round(echt_g / best_g, 4) if best_g else 1})
        a, b = m["a"], m["b"]
        if not m["unentschieden"] and moeglich[b["id"]] > a["score"]:
            gekippt.append({"id": b["id"], "gegen": a["id"], "best": round(moeglich[b["id"]], 1), "gegner": a["score"]})
    teams.sort(key=lambda z: -z["quote"])
    return {"teams": teams, "gekippt": gekippt}


def draft_rueckblick(rechner, picks, tag, anzahl=5):
    """Schnäppchen und Flops: Punkte der Saison im Vergleich zu den acht Picks davor und danach."""
    liste = []
    for p in picks:
        s = rechner.spieler.get(p["playerId"])
        if s:
            werte = [v for d, v in s["tage"].items() if d <= tag]
            liste.append({"pick": p["overallPickNumber"], "runde": p["roundId"], "team": p["teamId"], "name": s["name"],
                          "punkte": round(sum(werte), 1), "spiele": len(werte)})
    if len(liste) < 20:
        return None
    rang = sorted(liste, key=lambda x: -x["punkte"])
    for i, x in enumerate(rang, 1):
        x["rang"] = i
    liste.sort(key=lambda x: x["pick"])
    for i, x in enumerate(liste):
        umfeld = [y["punkte"] for y in liste[max(0, i - 8):i] + liste[i + 1:i + 9]]
        x["mehr"] = round(x["punkte"] - sum(umfeld) / len(umfeld), 1)
    gut = sorted(liste, key=lambda x: -x["mehr"])
    teams = Counter()
    for x in liste:
        teams[x["team"]] += x["mehr"]
    return {"gut": gut[:anzahl], "flop": gut[::-1][:anzahl],
            "teams": [{"id": t, "mehr": round(m, 1)} for t, m in teams.most_common()]}


def conferences(wochen, teams):
    """Bilanz der beiden Conferences gegeneinander. teams: {team: (id, name)}"""
    namen = dict(teams.values())
    if len(namen) != 2:
        return None
    x, y = sorted(namen)
    siege, woche, punkte, n = Counter(), Counter(), Counter(), Counter()
    for i, w in enumerate(wochen):
        for m in w["matchups"]:
            for t in (m["a"], m["b"]):
                punkte[teams[t["id"]][0]] += t["score"]
                n[teams[t["id"]][0]] += 1
            a, b = teams[m["a"]["id"]][0], teams[m["b"]["id"]][0]
            if a != b and not m["unentschieden"]:
                siege[a] += 1
                woche[a] += i == len(wochen) - 1
    return [{"name": namen[c], "siege": siege[c], "woche": woche[c], "schnitt": round(punkte[c] / max(n[c], 1), 1),
             "teams": [t for t, (d, _) in teams.items() if d == c]} for c in (x, y)]


def rekorde(wochen):
    """Bestmarken der Saison bis zu dieser Woche. Doppelwochen zählen nur bei Einzelspielen und Serien mit."""
    raus, letzte = [], wochen[-1]["nr"]
    einfach = [w for w in wochen if laenge(w) == 1]
    alle = [(t, w, m) for w in wochen for m in w["matchups"] for t in (m["a"], m["b"])]
    seiten = [(t, w, m) for w in einfach for m in w["matchups"] for t in (m["a"], m["b"])]
    siege = [(w, m) for w in einfach for m in w["matchups"] if not m["unentschieden"]]

    def karte(titel, wert, wer, woche, art="punkte", gegen=None):
        raus.append({"titel": titel, "wert": round(wert, 1), "wer": wer, "gegen": gegen, "woche": woche, "art": art, "neu": woche == letzte})

    t, w, _ = max(seiten, key=lambda x: x[0]["score"])
    karte("Höchster Score", t["score"], t["id"], w["nr"])
    t, w, _ = min(seiten, key=lambda x: x[0]["score"])
    karte("Niedrigster Score", t["score"], t["id"], w["nr"])
    if siege:
        diff = lambda x: x[1]["a"]["score"] - x[1]["b"]["score"]
        w, m = max(siege, key=diff)
        karte("Höchster Sieg", diff((w, m)), m["a"]["id"], w["nr"], gegen=m["b"]["id"])
        w, m = min(siege, key=diff)
        karte("Knappster Sieg", diff((w, m)), m["a"]["id"], w["nr"], gegen=m["b"]["id"])
        w, m = max(siege, key=lambda x: x[1]["b"]["score"])
        karte("Bitterste Niederlage", m["b"]["score"], m["b"]["id"], w["nr"], gegen=m["a"]["id"])
    t, w, _ = max((x for x in alle if x[0]["bestes"]), key=lambda x: x[0]["bestes"]["punkte"])
    karte("Bestes Einzelspiel", t["bestes"]["punkte"], t["bestes"]["name"], w["nr"], gegen=t["id"], art="spieler")
    t, w, _ = max((x for x in seiten if x[0]["top"]), key=lambda x: x[0]["top"][0]["punkte"])
    karte("Beste Spieler-Woche", t["top"][0]["punkte"], t["top"][0]["name"], w["nr"], gegen=t["id"], art="spieler")

    lauf, best = {}, {True: (0, None, 0), False: (0, None, 0)}
    for w in (w for w in wochen if not w["playoffs"]):
        for m in w["matchups"]:
            for t, gewonnen in ((m["a"]["id"], True), (m["b"]["id"], False)):
                if m["unentschieden"]:
                    lauf[t] = (None, 0)
                    continue
                art, n = lauf.get(t, (None, 0))
                lauf[t] = (gewonnen, n + 1 if art == gewonnen else 1)
                if lauf[t][1] > best[gewonnen][0]:
                    best[gewonnen] = (lauf[t][1], t, w["nr"])
    for gewonnen, titel in ((True, "Längste Siegesserie"), (False, "Längste Pleitenserie")):
        n, t, nr = best[gewonnen]
        if n >= 2:
            karte(titel, n, t, nr, art="serie")
    return raus


def tipp_rueckblick(wochen):
    """Was aus den Tipps der Vorwoche wurde: Siegchance des späteren Siegers, unwahrscheinlichster Sieg zuerst."""
    def vergleiche(alt, neu):
        chancen = {frozenset((d["a"]["id"], d["b"]["id"])): (d["a"]["id"], d["chance"])
                   for d in (alt.get("vorschau") or {}).get("duelle", [])}
        for m in neu["matchups"]:
            tipp = chancen.get(frozenset((m["a"]["id"], m["b"]["id"])))
            if tipp and not m["unentschieden"]:
                chance = tipp[1] if tipp[0] == m["a"]["id"] else 1 - tipp[1]
                yield {"sieger": m["a"]["id"], "verlierer": m["b"]["id"], "chance": round(chance, 3),
                       "richtig": tipp[0] == m["a"]["id"], "woche": neu["nr"]}

    alle = [list(vergleiche(alt, neu)) for alt, neu in zip(wochen, wochen[1:])]
    if not alle or not alle[-1]:
        return None
    return {"duelle": sorted(alle[-1], key=lambda d: d["chance"]),
            "saison": min((d for woche in alle for d in woche), key=lambda d: d["chance"])}


def verlauf(wochen, teams):
    """Für die Team-Seiten: jede Woche mit Gegner, Ergebnis, Power-Ranking und Tabellenplatz."""
    raus = {t: [] for t in teams}
    for w in wochen:
        spiel = {}
        for m in w["matchups"]:
            for ich, er, e in ((m["a"], m["b"], 1), (m["b"], m["a"], -1)):
                spiel[ich["id"]] = {"gegner": er["id"], "punkte": ich["score"], "gegen": er["score"], "spiele": ich["spiele"],
                                    "gegenSpiele": er["spiele"], "ergebnis": 0 if m["unentschieden"] else e,
                                    **({"name": m["name"]} if m.get("name") else {})}
        power = {z["id"]: z for z in w["power"]["liste"]}
        platz = {z["id"]: z["platz"] for z in w["tabelle"]}
        for t in teams:
            raus[t].append({"nr": w["nr"], **spiel.get(t, {"gegner": None}),
                            "rang": power[t]["platz"], "power": power[t]["power"], "tabelle": platz[t]})
    return raus


def kaderliste(rechner, ids, trades, team, tag, datum):
    """Kader nach Saisonschnitt, mit Ausfällen und dem Tag, an dem jemand per Trade kam."""
    liste = []
    for p in ids:
        s = rechner.spieler[p]
        werte = [v for d, v in s["tage"].items() if d <= tag]
        aus = None
        if rechner.ausfaelle is not None:
            a = rechner.ausfaelle.get(p)
            if a and a["zurueck"] and a["zurueck"] > tag + 1:
                aus = {"bis": datum(a["zurueck"]).isoformat()}
            elif a and a["status"] == "OUT":
                aus = {"bis": None}
        elif rechner.verpasst(p, tag) >= 3:
            aus = {"spiele": rechner.verpasst(p, tag)}
        kam = max((t["tag"] for t in trades for _, zu, pid in t["wege"] if pid == p and zu == team), default=None)
        liste.append({"name": s["name"], "spiele": len(werte), "schnitt": round(sum(werte) / len(werte), 1) if werte else None,
                      "aus": aus, "trade": datum(kam).isoformat() if kam else None})
    return sorted(liste, key=lambda x: -(x["schnitt"] or 0))
