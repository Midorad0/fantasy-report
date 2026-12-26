"""
Schickt eine Push-Nachricht, sobald ein neuer Report online ist.

Braucht zwei Secrets von OneSignal: ONESIGNAL_APP_ID und ONESIGNAL_KEY. Ohne sie passiert nichts.
Jede Woche hat eine feste Kennung. Deshalb kommt auch bei mehreren Läufen nur eine Nachricht an.

  python melden.py          neuer Report
  python melden.py --test   Testnachricht an alle, die die Glocke eingeschaltet haben
"""

import datetime as dt
import json
import os
import sys
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

DATEN = Path(os.environ.get("DATEN_ORDNER", Path(__file__).parent / "docs" / "data"))
API = "https://api.onesignal.com"
ADRESSE = API + "/notifications?c=push"
# Alle Abonnenten. "All" gilt immer, "Total Users" heißt die Standardgruppe im Konto, zur Not geht es über einen Filter.
AN_ALLE = [{"included_segments": ["All"]}, {"included_segments": ["Total Users"]},
           {"filters": [{"field": "session_count", "relation": ">", "value": "0"}]}]

def app_id():
    try:
        return str(uuid.UUID(os.environ.get("ONESIGNAL_APP_ID", "").strip()))
    except ValueError:
        return None


def nachricht(index, heute):
    """Text zur neuesten Woche oder None, wenn sie nicht mehr neu ist."""
    if index.get("beispiel") or not index["wochen"]:
        return None
    w = index["wochen"][-1]
    if (heute - dt.date.fromisoformat(w["bis"])).days > 3:
        return None
    woche = json.loads((DATEN / str(index["saison"]) / f"woche-{w['nr']:02d}.json").read_text(encoding="utf-8"))
    titel = f"Der Report zum {w['runde']} ist da" if w.get("runde") else f"Der Report zu Woche {w['nr']} ist da"
    return titel, woche["schlagzeile"], str(uuid.uuid5(uuid.NAMESPACE_URL, f"fantasy-report/{index['saison']}/{w['nr']}"))


def kopf():
    return {"Authorization": f"Key {os.environ['ONESIGNAL_KEY'].strip()}"}


def diagnose():
    """Schreibt ins Protokoll, wie viele Geräte OneSignal gerade kennt."""
    try:
        antwort = requests.post(API + "/notifications/count-unsaved", headers=kopf(), timeout=30,
                                json={"app_id": app_id(), "included_segments": ["All"], "target_channel": "push"})
        print("Geräte mit eingeschalteter Glocke:", antwort.json().get("count", antwort.text[:200]))
    except (requests.RequestException, ValueError) as fehler:
        print("Geräte nicht gezählt:", fehler)


def sende(titel, text, kennung, seite):
    inhalt = {"app_id": app_id(), "target_channel": "push", "headings": {"en": titel, "de": titel}, "contents": {"en": text, "de": text},
              "url": seite, "chrome_web_icon": seite + "icons/icon-192.png", "chrome_web_badge": seite + "icons/badge-96.png",
              "idempotency_key": kennung}
    fehler, leer = "", False
    for ziel in AN_ALLE:
        antwort = requests.post(ADRESSE, json=inhalt | ziel, headers=kopf(), timeout=30)
        try:
            daten = antwort.json()
        except ValueError:
            daten = {}
        if antwort.ok and daten.get("id"):
            return "Nachricht verschickt."
        meldung = str(daten.get("errors") or f"HTTP {antwort.status_code}")
        print("Versuch", json.dumps(ziel), antwort.status_code, meldung[:300])
        if "not subscribed" in meldung:
            leer = True  # Gruppe ist leer oder unbekannt, die nächste probieren
            continue
        fehler = meldung
        if antwort.status_code in (401, 403):
            break
    if leer:
        return "Noch hat niemand die Glocke eingeschaltet."
    raise RuntimeError(fehler)


def main():
    if not app_id() or not os.environ.get("ONESIGNAL_KEY", "").strip():
        print("Benachrichtigungen sind nicht eingerichtet.")
        return
    seite = os.environ.get("SEITE", "").rstrip("/") + "/"
    diagnose()
    if "--test" in sys.argv:
        was = "Test: Die Glocke funktioniert", "So meldet sich ab jetzt jeden Montag der neue Report.", str(uuid.uuid4())
    else:
        index = json.loads((DATEN / "index.json").read_text(encoding="utf-8"))
        was = nachricht(index, dt.datetime.now(ZoneInfo("Europe/Berlin")).date())
    if not was:
        print("Kein neuer Report, also keine Nachricht.")
        return
    try:
        print(sende(*was, seite))
    except (requests.RequestException, RuntimeError) as fehler:
        print(f"::warning::Benachrichtigung nicht verschickt: {fehler}")


if __name__ == "__main__":
    main()
