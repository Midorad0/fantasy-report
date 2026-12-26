"""
Postseason: Runden, Setzplätze, wer weiter ist, wer raus ist und der Text dazu.

ESPN führt drei Arten von Partien:
  WINNERS_BRACKET             um den Titel, Freilose haben keinen Gegner
  WINNERS_CONSOLATION_LADDER  Playoff-Teams, die schon verloren haben
  LOSERS_CONSOLATION_LADDER   alle, die die Playoffs verpasst haben
"""

ARTEN = {"WINNERS_BRACKET": "titel", "WINNERS_CONSOLATION_LADDER": "platz", "LOSERS_CONSOLATION_LADDER": "trost"}
FOLGE = {"titel": 0, "platz": 1, "trost": 2}
RUNDEN = {1: "Finale", 2: "Halbfinale", 4: "Viertelfinale", 8: "Achtelfinale"}


def partien(liga, nr):
    """[{art, teams}] eines Playoff-Matchups, bei einem Freilos nur mit einem Team."""
    return [{"art": ARTEN[m["playoffTierType"]], "teams": [m[o]["teamId"] for o in ("home", "away") if m.get(o)]}
            for m in liga.roh["schedule"] if m["matchupPeriodId"] == nr and m.get("playoffTierType") in ARTEN]


def runde(liga, nr):
    n = sum(p["art"] == "titel" for p in partien(liga, nr))
    return RUNDEN.get(n, "Playoffs") if n else None


def benennen(liga, nr):
    """Name für jede Partie: {frozenset(teams): (art, name)}"""
    name, davor = runde(liga, nr), {t for p in partien(liga, nr - 1) if p["art"] == "titel" for t in p["teams"]}
    raus = {}
    for p in partien(liga, nr):
        titel = name if p["art"] == "titel" else "Consolation Ladder"
        if p["art"] == "platz":
            titel = "Platzierungsspiel"
            if name == "Finale":
                titel = "Spiel um Platz 3" if set(p["teams"]) <= davor else "Spiel um Platz 5"
        raus[frozenset(p["teams"])] = (p["art"], titel)
    return raus


def freilose(liga, nr):
    return [p["teams"][0] for p in partien(liga, nr) if p["art"] == "titel" and len(p["teams"]) == 1]


def setzliste(liga):
    return {t: x.get("playoffSeed") or 99 for t, x in liga.teams.items()}


def ueberblick(liga, wochen):
    """Stand der Postseason nach der letzten Woche in der Liste."""
    w = wochen[-1]
    setz, name = setzliste(liga), runde(liga, w["nr"])
    runden = [x for x in wochen if x["playoffs"]]
    erste = {t for p in partien(liga, runden[0]["nr"]) if p["art"] == "titel" for t in p["teams"]}
    status = {t: "titel" if t in erste else "trost" for t in liga.teams}
    weg = {t: [] for t in liga.teams}
    for x in runden:
        frei = freilose(liga, x["nr"])
        gespielt = {}
        for m in x["matchups"]:
            for ich, er, sieg in ((m["a"], m["b"], True), (m["b"], m["a"], False)):
                gespielt[ich["id"]] = {"art": m["art"], "sieg": sieg or m["unentschieden"], "gegner": er["id"],
                                       "punkte": ich["score"], "gegen": er["score"]}
                if m["art"] == "titel" and not sieg:
                    status[ich["id"]] = "raus"
        for t in weg:
            weg[t].append(gespielt.get(t) or ({"art": "frei"} if t in frei else None))
    platz = {}
    if name == "Finale":
        finale = next(m for m in w["matchups"] if m["art"] == "titel")
        platz = {finale["a"]["id"]: 1, finale["b"]["id"]: 2}
        for m in w["matchups"]:
            if m["name"] == "Spiel um Platz 3":
                platz |= {m["a"]["id"]: 3, m["b"]["id"]: 4}
        status[finale["a"]["id"]] = "meister"
        # ESPN legt den Endstand bis zum letzten Platz fest, manchmal erst am Tag danach
        espn = {t: x.get("rankCalculatedFinal") or 0 for t, x in liga.teams.items()}
        if sorted(espn.values()) == list(range(1, len(espn) + 1)) and all(espn[t] == p for t, p in platz.items()):
            platz = espn
    return {"runde": name, "runden": [{"nr": x["nr"], "name": runde(liga, x["nr"])} for x in runden],
            "teams": [{"id": t, "setz": setz[t], "status": status[t], "weg": weg[t], "platz": platz.get(t)}
                      for t in sorted(liga.teams, key=lambda t: (t not in erste, setz[t]))]}


def erzaehle(liga, w, stand):
    """Schlagzeile, Text und das wichtigste Matchup. stand(m) = "1.200 zu 1.100" """
    n, setz = lambda t: liga.teamname(t["id"]), setzliste(liga)
    name = runde(liga, w["nr"])
    titel = [m for m in w["matchups"] if m["art"] == "titel"]
    diff = lambda m: m["a"]["score"] - m["b"]["score"]
    eng = min(titel, key=diff)
    # Nummer 5 gegen Nummer 4 ist keine Überraschung, erst zwei Setzplätze Unterschied zählen
    schock = [m for m in titel if setz[m["a"]["id"]] - setz[m["b"]["id"]] >= 2]
    held = max(schock, key=lambda m: setz[m["a"]["id"]] - setz[m["b"]["id"]]) if schock else eng
    saetze = []
    if name == "Finale":
        kopf = f"Der Titel geht an {n(eng['a'])}"
        saetze.append(f"Das Finale gegen {n(eng['b'])} endet {stand(eng)}.")
        dritter = next((m for m in w["matchups"] if m["name"] == "Spiel um Platz 3"), None)
        if dritter:
            saetze.append(f"Platz 3 holt sich {n(dritter['a'])} gegen {n(dritter['b'])}.")
        saetze.append(f"{n(eng['a'])} ging als Nummer {setz[eng['a']['id']]} in die Playoffs.")
    elif name == "Halbfinale":
        kopf = f"Das Finale steht: {n(titel[0]['a'])} gegen {n(titel[1]['a'])}"
        saetze += [f"{n(m['a'])} gewinnt das Halbfinale gegen {n(m['b'])} {stand(m)}." for m in titel]
        if schock:
            saetze.append(f"Damit ist Nummer {setz[held['b']['id']]} raus und Nummer {setz[held['a']['id']]} im Finale.")
    else:
        if schock:
            kopf = f"Überraschung im {name}: Aus für {n(held['b'])} gegen {n(held['a'])}"
            saetze.append(f"Nummer {setz[held['a']['id']]} schlägt Nummer {setz[held['b']['id']]} mit {stand(held)}.")
        else:
            kopf = f"{' und '.join(n(m['a']) for m in titel)} überstehen das {name}"
        saetze += [f"{n(m['a'])} setzt sich gegen {n(m['b'])} mit {stand(m)} durch." for m in titel if m is not held or not schock]
        frei = freilose(liga, w["nr"])
        dann = [p["teams"] for p in partien(liga, w["nr"] + 1) if p["art"] == "titel" and len(p["teams"]) == 2]
        if dann:
            nach = " und ".join(f"{liga.teamname(x)} gegen {liga.teamname(y)}" for x, y in dann)
            saetze.append(f"Im {runde(liga, w['nr'] + 1)} heißt es {nach}.")
        elif frei:
            saetze.append(f"Jetzt steigen auch {' und '.join(liga.teamname(t) for t in frei)} ein, die ein Freilos hatten.")
    trost = [m for m in w["matchups"] if m["art"] == "trost"]
    if trost:
        saetze.append(f"In der Consolation Ladder {'gewinnt' if len(trost) == 1 else 'gewinnen'} "
                      f"{' und '.join(n(m['a']) for m in trost)}.")
    return kopf, " ".join(saetze), held


def breakout(rechner, starter, von):
    """Wer ist am weitesten über den eigenen Saisonschnitt hinausgewachsen? starter: {team: {id: {name, punkte, spiele}}}"""
    beste = None
    for team, liste in starter.items():
        for pid, x in liste.items():
            davor = [v for d, v in rechner.spieler.get(pid, {"tage": {}})["tage"].items() if d < von]
            if x["spiele"] < 2 or len(davor) < 10:
                continue
            vorher, jetzt = sum(davor) / len(davor), x["punkte"] / x["spiele"]
            if not beste or jetzt - vorher > beste["mehr"]:
                beste = {"name": x["name"], "team": team, "schnitt": jetzt, "vorher": vorher, "spiele": x["spiele"], "mehr": jetzt - vorher}
    return beste
