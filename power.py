"""
Power-Ranking: Wie stark sind die Teams gerade?

Zur Hälfte zählt der Kader, zur Hälfte zählen die Ergebnisse der letzten drei Wochen.
Beides als Index: 100 ist der Schnitt der Liga, 110 ist 10 % besser.

Was in den Kader einfließt:
  - Niveau jedes Spielers: Saisonschnitt, am Anfang gestützt durch Prognose oder Vorsaison
  - Ausfälle: montags mit ESPNs Rückkehrterminen, im alten Archiv nach verpassten Spielen
  - der Spielplan der nächsten drei Wochen, die Startplätze, die Bank und das Spielelimit
  - freie Plätze an spielarmen Tagen, die man mit freien Spielern füllen kann

Ergebnisse von vor einem Trade stammen von einem anderen Kader. Sie werden deshalb um den
Unterschied korrigiert, den der Trade bei gesunden Spielern ausmacht.

Die Mischung ist an den Wochen 1 bis 9 der Saison 2026/27 getestet: Sie sagt die Punkte
der Folgewoche besser voraus als nur die letzte Woche oder nur der Kader. Heiße Phasen
einzelner Spieler bringen dagegen nichts, deshalb zählt der Saisonschnitt.
"""

import datetime as dt

ANTEIL_KADER = 0.5
WOCHEN = (3, 2, 1)  # Gewicht der letzten drei Wochen, neueste zuerst
VORSPRUNG = 10      # So viele Spiele zählt der Startwert (ESPN-Prognose oder Vorsaison) beim Niveau mit
HORIZONT = 3        # Kader über so viele Wochen Spielplan mitteln, damit er kein Glück ist

# Wer die letzten n Clubspiele verpasst hat, spielt danach mit dieser Wahrscheinlichkeit
SPIELT = {0: 0.9, 1: 0.65, 2: 0.4}
SPIELT_LANGE_RAUS = 0.15
FIT = 0.9
WIEDER_DA = 0.85
ERHOLUNG = 0.12     # So viel vom Rückstand holt ein Ausfall ohne Termin pro Woche auf

MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember")


class Kaderrechner:
    """
    spieler: {id: {name, club, slots, tage: {tag: wert}, prognose}}, plan: {club: {tage}}
    ausfaelle: {id: {"status": "OUT", "zurueck": tag oder None}} oder None, wenn unbekannt
    """

    def __init__(self, spieler, plan, plaetze, spiele_limit=None, ausfaelle=None):
        self.spieler, self.plan, self.plaetze, self.limit = spieler, plan, plaetze, spiele_limit
        self.ausfaelle, self.ersatz = ausfaelle, 0

    def niveau(self, pid, tag):
        s = self.spieler[pid]
        werte = [v for d, v in s["tage"].items() if d <= tag]
        prognose = s["prognose"] or (sum(werte) / len(werte) if werte else 0)
        return (sum(werte) + VORSPRUNG * prognose) / (len(werte) + VORSPRUNG)

    def verpasst(self, pid, tag):
        s, n = self.spieler[pid], 0
        for d in sorted((d for d in self.plan.get(s["club"], ()) if d <= tag), reverse=True):
            if d in s["tage"]:
                break
            n += 1
        return n

    def spielt(self, pid, tag, am=None):
        """Wahrscheinlichkeit, dass der Spieler am Tag am aufläuft, mit dem Wissen vom Tag tag."""
        am = am or tag + 1
        p = SPIELT.get(self.verpasst(pid, tag), SPIELT_LANGE_RAUS)
        if self.ausfaelle is not None:
            a = self.ausfaelle.get(pid)
            if a is None:  # nicht auf der Verletzungsliste
                p = max(p, 0.75)
            elif a["zurueck"]:
                if am < a["zurueck"]:
                    return 0
                return 0.6 if am < a["zurueck"] + 7 else WIEDER_DA  # Termine rutschen gern nach hinten
            else:
                p = min(p, 0.35) if a["status"] == "OUT" else min(max(p, 0.4), 0.7)
        wochen = (am - tag - 1) // 7
        return p + max(0, WIEDER_DA - p) * min(1, ERHOLUNG * wochen)

    def aufstellung(self, kandidaten, plaetze=None):
        """Bestmögliche Aufstellung {platz_nr: spieler}: der Reihe nach, solange sich ein Platz findet."""
        plaetze = self.plaetze if plaetze is None else plaetze
        belegt = {}

        def setzen(pid, gesehen):
            for i, platz in enumerate(plaetze):
                if platz in self.spieler[pid]["slots"] and i not in gesehen:
                    gesehen.add(i)
                    if i not in belegt or setzen(belegt[i], gesehen):
                        belegt[i] = pid
                        return True
            return False

        for p in kandidaten:
            setzen(p, set())
        return belegt

    def punkte(self, kader, tag, tage, gesund=False):
        """Erwartete Punkte und Spiele an diesen Tagen, mit dem Wissen vom Tag tag."""
        niveau = {p: self.niveau(p, tag) for p in kader}
        limit = self.limit and self.limit * max(1, round(len(tage) / 7))
        summe = spiele = 0
        for d in tage:
            if limit and spiele >= limit:
                break
            chance = {p: FIT if gesund else self.spielt(p, tag, d) for p in kader
                      if d in self.plan.get(self.spieler[p]["club"], ())}
            dabei = sorted((p for p in chance if chance[p] > 0), key=lambda p: -niveau[p] * chance[p])
            start = self.aufstellung(dabei).values()
            summe += sum(niveau[p] * chance[p] for p in start)
            spiele += sum(chance[p] for p in start)
            if len(start) < len(self.plaetze):  # ein freier Platz lässt sich meist mit einem freien Spieler füllen
                summe += self.ersatz
                spiele += 1
        return summe, spiele

    def pro_woche(self, kader, tag, gesund=False, ab_woche=0):
        """Erwartete Punkte pro Woche, gemittelt über drei Wochen."""
        return sum(self.punkte(kader, tag, range(tag + 1 + 7 * w, tag + 8 + 7 * w), gesund)[0]
                   for w in range(ab_woche, ab_woche + HORIZONT)) / HORIZONT


def index(werte):
    schnitt = sum(werte.values()) / len(werte)
    return {t: w / schnitt * 100 if schnitt else 100 for t, w in werte.items()}


def kader_ohne_trades(team, kader, trades, nach):
    """Kader, wie er ohne die Trades nach dem Tag nach aussähe."""
    kader = list(kader)
    for t in sorted(trades, key=lambda t: -t["tag"]):
        if t["tag"] <= nach:
            continue
        for von, zu, pid in t["wege"]:
            if zu == team and pid in kader:
                kader.remove(pid)
            elif von == team and pid not in kader:
                kader.append(pid)
    return kader


def ergebnisse(rechner, kader, tag, wochen, trades):
    """
    Index der letzten drei Wochen, um Trades bereinigt.
    wochen: [{"punkte": {team: punkte}, "mitte": tag}], älteste zuerst
    """
    gesund = {t: rechner.pro_woche(ids, tag, gesund=True) for t, ids in kader.items()}
    schnitt = sum(gesund.values()) / len(gesund) or 1
    raus = {}
    for t, ids in kader.items():
        summe = gewicht = 0
        for g, w in zip(WOCHEN, reversed(wochen)):
            if t not in w["punkte"]:
                continue
            damals = [p for p in kader_ohne_trades(t, ids, trades, w["mitte"]) if p in rechner.spieler]
            korrektur = 0
            if set(damals) != set(ids):
                korrektur = (gesund[t] - rechner.pro_woche(damals, tag, gesund=True)) / schnitt * 100
            summe += g * (index(w["punkte"])[t] + korrektur)
            gewicht += g
        raus[t] = summe / gewicht if gewicht else 100
    return raus, index(gesund)


def rangliste(rechner, kader, tag, wochen, trades, datum):
    """kader: {team: [spieler_ids]}, trades: [{"tag", "wege"}] bis heute, datum: tag -> Datum"""
    jetzt = index({t: rechner.pro_woche(ids, tag) for t, ids in kader.items()})
    form, gesund = ergebnisse(rechner, kader, tag, wochen, trades)
    spaeter = index({t: rechner.pro_woche(ids, tag, ab_woche=HORIZONT) for t, ids in kader.items()})
    mische = lambda k, t: round(ANTEIL_KADER * k[t] + (1 - ANTEIL_KADER) * form[t], 1)

    zeilen = []
    for t, ids in kader.items():
        reihe = sorted(ids, key=lambda p: -rechner.niveau(p, tag))
        fehlt = []
        for p in reihe[:9]:  # nur wer sonst in der Startaufstellung stünde
            if rechner.spielt(p, tag, tag + 4) > 0.35:
                continue
            a = (rechner.ausfaelle or {}).get(p) or {}
            kam = max((x["tag"] for x in trades for _, zu, pid in x["wege"] if pid == p and zu == t), default=None)
            neu = kam is not None and tag - kam < 21 and not any(d > kam and d <= tag for d in rechner.spieler[p]["tage"])
            fehlt.append({"name": rechner.spieler[p]["name"],
                          "zurueck": datum(a["zurueck"]).isoformat() if a.get("zurueck") else None,
                          "seit": datum(kam).isoformat() if neu else None})
        fit = [p for p in reihe if rechner.spielt(p, tag, tag + 4) > 0.35]
        umbau = {p for x in trades if tag - x["tag"] < 14 for _, zu, p in x["wege"] if zu == t and p in ids}
        zeilen.append({
            "id": t, "power": mische(jetzt, t), "spaeter": mische(spaeter, t),
            "kader": round(jetzt[t], 1), "gesund": round(gesund[t], 1), "form": round(form[t], 1),
            "fehlt": fehlt, "umbau": len(umbau),
            "stuetze": fit and {"name": rechner.spieler[fit[0]]["name"], "schnitt": round(rechner.niveau(fit[0], tag), 1)},
        })
    for feld in ("kader", "gesund", "form"):
        for i, z in enumerate(sorted(zeilen, key=lambda z: -z[feld]), 1):
            z[feld + "Platz"] = i
    zeilen.sort(key=lambda z: -z["power"])
    for i, z in enumerate(zeilen, 1):
        z["platz"] = i
        z["urteil"] = urteil(z, len(zeilen))
    return zeilen


def tag_monat(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d.day}. {MONATE[d.month - 1]}"


def aufzaehlen(teile):
    return teile[0] if len(teile) == 1 else ", ".join(teile[:-1]) + " und " + teile[-1]


def urteil(z, n):
    k, f, g = z["kaderPlatz"], z["formPlatz"], z["gesundPlatz"]
    oben, unten = max(2, round(n * 0.3)), n - max(2, round(n * 0.3))
    if z["platz"] == 1 and k == f == 1:
        satz = "Bester Kader, beste Ergebnisse: die klare Nummer 1."
    elif z["platz"] == 1:
        satz = f"Die Nummer 1, vor allem dank {'des Kaders' if k < f else 'der Ergebnisse'}."
    elif k - g >= 3 and z["gesund"] - z["kader"] >= 4:
        satz = f"Gesund wäre dieser Kader {'einer der besten' if g <= oben else 'deutlich stärker'}, im Moment bremsen die Ausfälle."
    elif k <= oben and f <= oben:
        satz = "Stark besetzt, und die Ergebnisse stimmen auch."
    elif k > unten and f > unten:
        satz = "Kader und Ergebnisse gehören gerade beide zu den schwächsten."
    elif abs(f - k) >= 3 and z["umbau"]:
        neue = "ein neuer Spieler" if z["umbau"] == 1 else f"{z['umbau']} neue Spieler"
        satz = f"Frisch umgebaut: {neue} per Trade in den letzten zwei Wochen, alte Ergebnisse sagen deshalb weniger aus."
    elif f - k >= 3:
        satz = "Der Kader kann mehr, als die letzten Wochen zeigen."
    elif k - f >= 3:
        satz = "Holt gerade mehr raus, als der Kader erwarten lässt."
    elif z["power"] >= 104:
        satz = "Gehört zur Verfolgergruppe, zur Spitze fehlt noch ein Stück."
    elif z["power"] >= 97:
        satz = "Solides Mittelfeld."
    else:
        satz = f"Im Moment {'etwas' if z['power'] >= 92 else 'klar'} unter dem Schnitt der Liga."

    bis = lambda s: f" (etwa bis {tag_monat(s['zurueck'])})" if s["zurueck"] else ""
    # Verletzt eingetauscht: Dafür können die alten Ergebnisse nichts, also extra erwähnen
    neu = [s for s in z["fehlt"] if s["seit"]]
    alt = [s for s in z["fehlt"] if not s["seit"]]
    if alt:
        namen = [s["name"] + bis(s) for s in alt[:2]]
        if len(alt) > 2:
            namen.append("ein weiterer" if len(alt) == 3 else f"{len(alt) - 2} weitere")
        satz += f" Es {'fehlt' if len(alt) == 1 else 'fehlen'} {aufzaehlen(namen)}."
    for s in neu[:2]:
        satz += f" {s['name']} kam erst am {tag_monat(s['seit'])} und fehlt noch{bis(s)}."
    return satz.replace("..", ".")  # Namen wie Jaren Jackson Jr.
