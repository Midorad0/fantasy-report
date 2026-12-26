# Weekly Report

Eigener Wochenbericht für unsere ESPN-Fantasy-Basketball-Liga. Jeden Montag holt ein Skript die Daten, rechnet Matchups, Spiele-Vorteil und Trade-Noten aus und veröffentlicht die Website.

## Einrichten

1. **Website einschalten:** Settings → Pages → Source: **GitHub Actions**
2. **Zugangsdaten hinterlegen:** Settings → Secrets and variables → Actions → New repository secret

   | Name | Wert |
   |---|---|
   | `LEAGUE_ID` | die Zahl hinter `leagueId=` in der Adresse der Liga |
   | `ESPN_S2` | Cookie `espn_s2` von espn.com |
   | `SWID` | Cookie `SWID` von espn.com, mit geschweiften Klammern |

   Die Cookies stehen in Chrome unter F12 → Application → Cookies → `https://fantasy.espn.com`. Sie wirken wie ein Passwort: nur als Secret eintragen, nie in eine Datei oder einen Chat.
3. **Starten:** Actions → Weekly Report → Run workflow

Ab dann läuft alles von selbst.

## Wenn etwas hakt

- **„ESPN lässt uns nicht rein“:** Die Cookies sind abgelaufen. Neu kopieren und die Secrets überschreiben.
- **Falsche Saison:** Unter Settings → Secrets and variables → Actions → Variables eine Variable `SEASON` anlegen. 2027 steht für die Saison 2026/27.
- **Alte Wochen neu berechnen:** Beim manuellen Start „Alle Wochen neu berechnen“ ankreuzen.

## Das Archiv kennt die Zukunft nicht

Jede Woche wird so gerechnet, als wäre es der Montag danach, und bleibt dann so stehen. In `stand-XX.json` liegt, was sich später nicht mehr nachschlagen lässt: Kader, Verletzungsliste mit Rückkehrterminen und ESPN-Prognosen von diesem Montag. `tests/test_kein_blick_in_die_zukunft.py` prüft, dass spätere Daten an einer alten Woche nichts ändern.

Auch die Tipps der Vorschau bleiben so, wie sie zuerst online standen, selbst wenn sich die Formel später ändert.

Eine neue Woche beginnt beim ersten Öffnen mit einem kurzen Intro: Der Ball springt über die drei wichtigsten Stats, dann geht es mit „Weiter zum Report“ zum ganzen Bericht. Pro Gerät kommt es einmal pro Woche, danach nur noch über „In drei Stats ansehen“.

## Benachrichtigungen

Die Glocke auf der Website läuft über [OneSignal](https://onesignal.com). Einmalig einrichten:

1. Konto anlegen, neue App erstellen, Plattform **Web**, Einbindung **Custom Code**.
2. Site Name: `Weekly Report`, Site URL: die Adresse ohne Unterordner, also `https://<name>.github.io`. Code und Datei aus dem nächsten Schritt sind schon eingebaut.
3. Unter Settings > API keys and IDs die App ID kopieren und einen Schlüssel anlegen (Allowlist leer lassen).
4. Beides hier als Secrets speichern: `ONESIGNAL_APP_ID` und `ONESIGNAL_KEY`.

Beim nächsten Lauf erscheint die Glocke. Eine Testnachricht verschickt der Weekly Report unter Actions mit dem Haken „Testnachricht“. Ohne die beiden Secrets bleibt alles aus.

## Wann der Report kommt

ESPN schließt die Woche in der Nacht zum Montag ab, gegen 9:30 Uhr deutscher Zeit. Der Report startet montags um 12:17 Uhr und noch einmal um 15:47 Uhr, falls beim ersten Mal etwas hakt. Dienstags um 12:17 Uhr holt er Stat-Korrekturen nach. GitHub startet geplante Läufe manchmal mit Verspätung.

Welche Tage zu welcher Woche gehören, kommt von ESPN. Woche 18 (All-Star-Pause) und das Finale dauern zwei Wochen.

## Was wo steht

- `report.py` holt und rechnet. Die Grenzen für die Trade-Noten stehen oben bei `NOTEN`.
- `power.py` berechnet das Power-Ranking (halb Kader, halb Ergebnisse der letzten drei Wochen).
- `ausblick.py` rechnet Playoff-Chancen und die Vorschau auf die nächste Woche.
- `extras.py` enthält Karussell, Spielplan-Tausch, Traumteam, Aufstellungs-Check, Draft-Rückblick, Conference-Duell und Rekordbuch.
- `docs/index.html` ist die Website, `docs/data` sind die Ergebnisse.
- `postseason.py` kennt Runden, Freilose und Consolation Ladder. Sobald ESPN die Playoffs startet, schaltet die Website von selbst in den Postseason-Look.
- `melden.py` verschickt die Push-Nachricht, sobald ein neuer Report online ist.
- `tests/beispiel_espn.py` erfindet eine Liga und erzeugt daraus Beispieldaten.
- `tests/test_ganze_saison.py` spielt damit jeden Montag und Dienstag der Saison durch, samt Playoffs und Sommerpause.
- `tests/generalprobe.py` rechnet mit den echten Daten den nächsten Montag durch, ohne die Website zu ändern (unter Actions: „Generalprobe“).
- Die Schrift Sofia Sans liegt mit im Repo (Lizenz: SIL Open Font License), damit die Seite nichts von fremden Servern lädt.
