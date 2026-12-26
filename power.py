"""
Power-Ranking: Wie stark sind die Teams gerade?

Zur Hälfte zählt der Kader (was die Spieler nach NBA-Daten bringen, wer fehlt, wer an
welchen Tagen überhaupt aufgestellt werden kann), zur Hälfte die Ergebnisse der letzten
drei Wochen. Beides als Index: 100 ist der Schnitt der Liga, 110 ist 10 % besser.

Die Mischung ist an den Wochen 1 bis 9 der Saison 2026/27 getestet: Sie sagt die Punkte
der Folgewoche besser voraus als nur die letzte Woche oder nur der Kader. Heiße Phasen
einzelner Spieler bringen dagegen nichts, deshalb zählt bei Spielern der Saisonschnitt.
"""

ANTEIL_KADER = 0.5
WOCHEN = (3, 2, 1)  # Gewicht der letzten drei Wochen, neueste zuerst
VORSPRUNG = 10      # So viele Spiele zählt der Startwert (ESPN-Prognose oder Vorsaison) beim Niveau mit
HORIZONT = 3        # Kader über so viele Wochen Spielplan mitteln, damit er kein Glück ist

# Wer die letzten n Clubspiele verpasst hat, spielt danach mit dieser Wahrscheinlichkeit
SPIELT = {0: 0.9, 1: 0.65, 2: 0.4}
SPIELT_LANGE_RAUS = 0.15


class Kaderrechner:
    """spieler: {id: {name, club, slots, tage: {tag: wert}, prognose, status}}, plan: {club: {tage}}"""

    def __init__(self, spieler, plan, plaetze, spiele_limit=None):
        self.spieler, self.plan, self.plaetze, self.limit = spieler, plan, plaetze, spiele_limit

    def niveau(self, pid, tag):
        s = self.spieler[pid]
        werte = [v for d, v in s["tage"].items() if d <= tag]
        prognose = s["prognose"] or (sum(werte) / len(werte) if werte else 0)
        return (sum(werte) + VORSPRUNG * prognose) / (len(werte) + VORSPRUNG)

    def spielt(self, pid, tag, status=None):
        """Wahrscheinlichkeit, dass der Spieler demnächst aufläuft."""
        s, verpasst = self.spieler[pid], 0
        for d in sorted((d for d in self.plan.get(s["club"], ()) if d <= tag), reverse=True):
            if d in s["tage"]:
                break
            verpasst += 1
        p = SPIELT.get(verpasst, SPIELT_LANGE_RAUS)
        if status in ("OUT", "INJURY_RESERVE", "SUSPENSION"):
            return min(p, 0.35)
        if status == "DAY_TO_DAY":
            return min(max(p, 0.4), 0.7)
        if status == "ACTIVE":
            return max(p, 0.5)
        return p

    def aufstellung(self, kandidaten):
        """Bestmögliche Aufstellung: der Reihe nach, solange sich noch ein passender Platz findet."""
        belegt = {}

        def setzen(pid, gesehen):
            for i, platz in enumerate(self.plaetze):
                if platz in self.spieler[pid]["slots"] and i not in gesehen:
                    gesehen.add(i)
                    if i not in belegt or setzen(belegt[i], gesehen):
                        belegt[i] = pid
                        return True
            return False

        return [p for p in kandidaten if setzen(p, set())]

    def punkte(self, kader, tag, tage, status=None):
        """Erwartete Punkte und Spiele an diesen Tagen, mit dem Wissen vom Tag tag."""
        status = status or {}
        chance = {p: self.spielt(p, tag, status.get(p)) for p in kader}
        erwartet = {p: self.niveau(p, tag) * chance[p] for p in kader}
        limit = self.limit and self.limit * max(1, round(len(tage) / 7))
        summe = spiele = 0
        for d in tage:
            if limit and spiele >= limit:
                break
            dabei = sorted((p for p in kader if d in self.plan.get(self.spieler[p]["club"], ())),
                           key=lambda p: -erwartet[p])
            for p in self.aufstellung(dabei):
                summe += erwartet[p]
                spiele += chance[p]
        return summe, spiele

    def pro_woche(self, kader, tag, status=None):
        """Erwartete Punkte pro Woche, gemittelt über die nächsten Wochen."""
        return sum(self.punkte(kader, tag, range(tag + 1 + 7 * w, tag + 8 + 7 * w), status)[0]
                   for w in range(HORIZONT)) / HORIZONT


def ergebnis_index(punkte_je_woche, team):
    """Punkte der letzten drei Wochen, jeweils im Vergleich zum Ligaschnitt der Woche."""
    summe = gewicht = 0
    for g, woche in zip(WOCHEN, reversed(punkte_je_woche)):
        schnitt = sum(woche.values()) / len(woche)
        if team in woche and schnitt:
            summe += g * woche[team] / schnitt * 100
            gewicht += g
    return summe / gewicht if gewicht else 100


def rangliste(rechner, kader, tag, punkte_je_woche, status=None):
    """kader: {team: [spieler_ids]}, punkte_je_woche: [{team: punkte}] bis zu dieser Woche"""
    stark = {t: rechner.pro_woche(ids, tag, status) for t, ids in kader.items()}
    schnitt = sum(stark.values()) / len(stark)
    zeilen = []
    for t, ids in kader.items():
        k = stark[t] / schnitt * 100 if schnitt else 100  # am Saisonende gibt es keine Spiele mehr
        e = ergebnis_index(punkte_je_woche, t)
        # Wer fehlt? Nur nennen, wer sonst in der Startaufstellung stünde.
        reihe = sorted(ids, key=lambda p: -rechner.niveau(p, tag))
        fehlt = [p for p in reihe[:9] if rechner.spielt(p, tag, (status or {}).get(p)) <= 0.35]
        fit = [p for p in reihe if p not in fehlt]
        zeilen.append({
            "id": t,
            "power": round(ANTEIL_KADER * k + (1 - ANTEIL_KADER) * e, 1),
            "kader": round(k, 1), "form": round(e, 1),
            "fehlt": [rechner.spieler[p]["name"] for p in fehlt],
            "stuetze": fit and {"name": rechner.spieler[fit[0]]["name"], "schnitt": round(rechner.niveau(fit[0], tag), 1)},
        })
    for feld in ("kader", "form"):
        for i, z in enumerate(sorted(zeilen, key=lambda z: -z[feld]), 1):
            z[feld + "Platz"] = i
    zeilen.sort(key=lambda z: -z["power"])
    for i, z in enumerate(zeilen, 1):
        z["platz"] = i
        z["urteil"] = urteil(z, len(zeilen))
    return zeilen


def urteil(z, n):
    k, f = z["kaderPlatz"], z["formPlatz"]
    oben, unten = max(2, round(n * 0.3)), n - max(2, round(n * 0.3))
    if z["platz"] == 1 and k == f == 1:
        satz = "Bester Kader, beste Ergebnisse: die klare Nummer 1."
    elif z["platz"] == 1:
        satz = f"Die Nummer 1, vor allem dank {'des Kaders' if k < f else 'der Ergebnisse'}."
    elif k <= oben and f <= oben:
        satz = "Stark besetzt, und die Ergebnisse stimmen auch."
    elif k > unten and f > unten:
        satz = "Kader und Ergebnisse gehören gerade beide zu den schwächsten."
    elif f - k >= 3:
        satz = "Der Kader kann mehr, als die letzten Wochen zeigen."
    elif k - f >= 3:
        satz = "Zuletzt lief es besser, als der Kader erwarten lässt."
    elif z["power"] >= 100:
        satz = "Gut dabei, zur Spitze fehlt noch ein Stück."
    else:
        satz = f"Im Moment {'etwas' if z['power'] >= 92 else 'klar'} unter dem Schnitt der Liga."
    f = z["fehlt"]
    if len(f) == 1:
        satz += f" Es fehlt {f[0]}."
    elif len(f) == 2:
        satz += f" Es fehlen {f[0]} und {f[1]}."
    elif f:
        satz += f" Es fehlen {f[0]}, {f[1]} und {'ein weiterer' if len(f) == 3 else f'{len(f) - 2} weitere'}."
    return satz.replace("..", ".")  # Namen wie Jaren Jackson Jr.
