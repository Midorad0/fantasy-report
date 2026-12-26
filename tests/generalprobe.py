"""
Generalprobe: tut mit den echten ESPN-Daten so, als wäre die laufende Woche schon vorbei.

Rechnet erst den Montag danach, dann den Dienstag. Schreibt nur in einen Wegwerf-Ordner,
die Website bleibt unverändert. Das Ergebnis steht gepackt im Protokoll des Laufs.
"""

import base64
import gzip
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import report  # noqa: E402

ordner = Path(tempfile.mkdtemp()) / "data"
shutil.copytree(report.DATEN, ordner)
report.DATEN = ordner


class Morgen(report.Liga):
    spaeter = 0  # Tage nach dem Montag

    def __init__(self, *a):
        super().__init__(*a)
        echt = self.status["currentMatchupPeriod"]
        self.echt_heute = self.heute
        self.heute = self.kalendertage(echt)[-1] + 1 + self.spaeter
        self.status["currentMatchupPeriod"] = echt + 1
        print(f"Heute ist Tag {self.echt_heute}, geprobt wird Tag {self.heute} ({self.datum(self.heute)}), Woche {echt} gilt als vorbei.")


def packe(name, inhalt):
    print(f"PAKET {name} {base64.b64encode(gzip.compress(json.dumps(inhalt).encode())).decode()}")


report.Liga = Morgen
for Morgen.spaeter, tag in enumerate(("montag", "dienstag")):
    print(f"--- {tag} ---")
    report.main()
    index = json.loads((ordner / "index.json").read_text())
    nr = index["wochen"][-1]["nr"]
    packe(f"{tag}-index", index)
    for art in ("woche", "stand"):
        packe(f"{tag}-{art}-{nr:02d}", json.loads((ordner / str(index["saison"]) / f"{art}-{nr:02d}.json").read_text()))
if os.environ.get("NACHSEHEN"):
    import nachsehen  # noqa: F401
