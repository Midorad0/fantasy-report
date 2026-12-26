"""
Prüft das Versprechen des Archivs: Eine Woche sieht später genauso aus wie damals.

Rechnet die Beispiel-Liga einmal mit Stand Mitte November und einmal mit Stand Ende Dezember
und vergleicht die gemeinsamen Wochen Zeile für Zeile.
"""

import datetime as dt
import json
import os
import tempfile
from pathlib import Path

os.environ.update(LEAGUE_ID="1", PAUSE="0", SEASON="2027")
import beispiel_espn as b  # noqa: E402
import report  # noqa: E402


def rechne(heute):
    b.HEUTE = heute
    welt = b.BeispielESPN()
    report.EspnFantasyRequests = lambda *a, **k: welt
    report.verletzungsliste = welt.verletzungsliste
    report.DATEN = Path(tempfile.mkdtemp())
    report.main(beispiel=True)
    return {p.name: json.loads(p.read_text()) for p in sorted((report.DATEN / "2027").glob("woche-*.json"))}


frueh, spaet = rechne(dt.date(2026, 11, 20)), rechne(dt.date(2026, 12, 26))
assert len(frueh) == 4 and len(spaet) == 9, (len(frueh), len(spaet))
for name, woche in frueh.items():
    for feld in woche:
        assert woche[feld] == spaet[name][feld], f"{name}: {feld} kennt die Zukunft"
print(f"In Ordnung: {len(frueh)} Wochen sind mit und ohne spätere Daten gleich.")
