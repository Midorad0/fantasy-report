"""Prüft den Versand der Push-Nachrichten, ohne wirklich etwas zu verschicken."""

import datetime as dt
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import melden  # noqa: E402

APP = "11111111-2222-4333-8444-555555555555"
WOCHE = {"nr": 9, "von": "2026-12-14", "bis": "2026-12-20"}
INDEX = {"beispiel": False, "saison": 2027, "wochen": [WOCHE]}


class Antwort:
    def __init__(self, status, daten):
        self.status_code, self.ok, self.daten = status, status < 400, daten

    def json(self):
        return self.daten


def mit(antworten):
    """Spielt OneSignal und merkt sich die Anfragen."""
    anfragen, folge = [], iter(antworten)
    melden.requests.post = lambda url, json, headers, timeout: (anfragen.append((json, headers)), next(folge))[1]
    return anfragen


# Montag und Dienstag: gleiche Woche, gleiche Kennung. Eine Woche später gibt es nichts Neues.
montag, dienstag = (melden.nachricht(INDEX, dt.date(2026, 12, t)) for t in (21, 22))
assert montag == dienstag and montag[0] == "Der Report zu Woche 9 ist da" and montag[1]
assert melden.nachricht(INDEX, dt.date(2026, 12, 28)) is None
assert melden.nachricht(INDEX | {"beispiel": True}, dt.date(2026, 12, 21)) is None
halb = melden.nachricht(INDEX | {"wochen": [WOCHE | {"runde": "Halbfinale"}]}, dt.date(2026, 12, 21))
assert halb[0] == "Der Report zum Halbfinale ist da"

assert melden.app_id() is None
os.environ.update(ONESIGNAL_APP_ID=f" {APP}\n", ONESIGNAL_KEY=" geheim ")
assert melden.app_id() == APP
anfragen = mit([Antwort(400, {"errors": ["Segment not found"]}), Antwort(200, {"id": "x"})])
assert melden.sende(*montag, "https://seite/") == "Nachricht verschickt." and len(anfragen) == 2
inhalt, kopf = anfragen[0]
assert kopf["Authorization"] == "Key geheim" and inhalt["idempotency_key"] == montag[2] and inhalt["url"] == "https://seite/"
leer = Antwort(200, {"id": "", "errors": ["All included players are not subscribed"]})
anfragen = mit([leer] * len(melden.AN_ALLE))
assert "niemand" in melden.sende(*montag, "https://seite/") and len(anfragen) == len(melden.AN_ALLE)
# Eine leere Gruppe darf nicht das Ende sein, und die Kennung bleibt gleich, damit nichts doppelt ankommt
anfragen = mit([leer, Antwort(200, {"id": "x"})])
assert melden.sende(*montag, "https://seite/") == "Nachricht verschickt." and len({a["idempotency_key"] for a, _ in anfragen}) == 1
anfragen = mit([Antwort(403, {"errors": ["Access denied"]})])
try:
    melden.sende(*montag, "https://seite/")
    raise SystemExit("Falscher Schlüssel wurde nicht bemerkt")
except RuntimeError as fehler:
    assert "denied" in str(fehler) and len(anfragen) == 1
print("In Ordnung: Jede Woche genau eine Nachricht, Fehler werden gemeldet.")
