"""
Blick nach vorn: Siegchancen für die nächste Woche und Playoff-Chancen.

Die Streuung ist an den Wochen 1 bis 9 der Saison 2026/27 gemessen: Die Punkte eines Teams
weichen im Schnitt rund 11 % von der Erwartung ab.
"""

import math
import random

import power

STREUUNG = 11      # Tagesform, Pech, Verletzungen: Prozentpunkte pro Team und Woche
UNGEWISS = 10      # Wie weit die wahre Stärke in den nächsten Monaten vom Power-Wert abweichen kann
DURCHLAEUFE = 5000


def naechste_woche(rechner, kader, tag, tage, form):
    """Erwartung pro Team: halb Kader mit dem echten Spielplan der Woche, halb Ergebnisse (form)."""
    roh = {t: rechner.punkte(ids, tag, tage) for t, ids in kader.items()}
    schnitt = sum(p for p, _ in roh.values()) / len(roh)
    erwartet = {}
    for t, (punkte, spiele) in roh.items():
        kaderwert = punkte / schnitt * 100 if schnitt else 100
        index = power.ANTEIL_KADER * kaderwert + (1 - power.ANTEIL_KADER) * form[t]
        erwartet[t] = {"index": index, "spiele": spiele, "punkte": schnitt * index / 100}
    return erwartet


def siegchance(a, b, wochen=1):
    """Über zwei Wochen gleicht sich Pech teilweise aus, deshalb schrumpft die Streuung."""
    streuung = STREUUNG / math.sqrt(wochen)
    return 0.5 * (1 + math.erf((a - b) / (streuung * math.sqrt(2)) / math.sqrt(2)))


def saison_durchspielen(staerke, tabelle, gespielt, rest, plaetze, divisionen, laengen, zufall):
    """
    staerke: {team: [Index für Woche +1, +2, ...]}, der letzte Wert gilt für alle weiteren
    tabelle: {team: (siege, punkte pro Woche)}, rest: [[(heim, gast), ...] pro Woche]
    Gesetzt wird wie bei ESPN: Divisionssieger zuerst, dann Siege, bei Gleichstand Gesamtpunkte.
    """
    r = random.Random(zufall)
    teams = list(staerke)
    niveau = sum(p for _, p in tabelle.values()) / len(tabelle) or 1
    drin, titel = dict.fromkeys(teams, 0), dict.fromkeys(teams, 0)
    runden = max(1, math.ceil(math.log2(plaetze)))
    laengen = (list(laengen) + [1] * runden)[:runden]

    for _ in range(DURCHLAEUFE):
        glueck = {t: r.gauss(0, UNGEWISS) for t in teams}
        siege = {t: tabelle[t][0] for t in teams}
        punkte = {t: tabelle[t][1] / niveau * 100 * gespielt for t in teams}
        for i, woche in enumerate(rest):
            for a, b in woche:
                x = r.gauss(staerke[a][min(i, len(staerke[a]) - 1)] + glueck[a], STREUUNG)
                y = r.gauss(staerke[b][min(i, len(staerke[b]) - 1)] + glueck[b], STREUUNG)
                punkte[a] += x
                punkte[b] += y
                siege[a if x > y else b] += 1
        folge = sorted(teams, key=lambda t: (-siege[t], -punkte[t]))
        if len(set(divisionen.values())) > 1:
            erste = [next(t for t in folge if divisionen[t] == d) for d in set(divisionen.values())]
            folge.sort(key=lambda t: t not in erste)  # stabil: Reihenfolge sonst unverändert
        feld = folge[:plaetze]
        for t in feld:
            drin[t] += 1

        # K.-o.-Baum: Die Besten bekommen ein Freilos, gespielt wird immer Erster gegen Letzter
        echt = {t: staerke[t][-1] + glueck[t] for t in feld}
        baum = [0]
        while len(baum) < 2 ** runden:
            baum = [x for s in baum for x in (s, 2 * len(baum) - 1 - s)]
        baum = [feld[s] if s < len(feld) else None for s in baum]
        for wochen in laengen:
            weiter = []
            for a, b in zip(baum[::2], baum[1::2]):
                if a is None or b is None:
                    weiter.append(a or b)
                else:
                    s = STREUUNG / math.sqrt(wochen)
                    weiter.append(a if r.gauss(echt[a], s) > r.gauss(echt[b], s) else b)
            baum = weiter
        titel[baum[0]] += 1

    return {t: {"playoffs": round(drin[t] / DURCHLAEUFE, 4), "titel": round(titel[t] / DURCHLAEUFE, 4)} for t in teams}
