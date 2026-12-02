"""Baut jeden lebenden Dienst des Registers in einem frischen Arbeitsordner auf und importiert jedes verbleibende Modul.

Aufruf: python services_snapshot.py <fixpoint.json> <ausgabe.json>
Vorher und nachher ausführen: Die Ergebnisse müssen gleich sein.
"""
import importlib
import json
import sys
import tempfile
import traceback
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "src"), str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[2] / "PersonOSINT")]
fp = json.load(open(sys.argv[1]))
out = {"services": {}, "modules": {}}
from eagleeye.interfaces.web.server import create_workspace_app  # noqa: E402

tmp = Path(tempfile.mkdtemp())
app = create_workspace_app(base_dir=tmp)
ctx = app.state.context
reg = ctx.service_registry
for name in fp["live_services"]:
    try:
        reg.get(name)
        out["services"][name] = "ok"
    except Exception as exc:  # noqa: BLE001
        out["services"][name] = f"{type(exc).__name__}: {str(exc)[:120]}"
static = json.load(open(Path(sys.argv[3]) if len(sys.argv) > 3 else Path(sys.argv[1]).parent.parent / "an1" / "static.json"))
gone = set(fp["delete"])
for mod in sorted(m for m in static if m not in gone and static[m]["cat"] == "produkt"):
    try:
        importlib.import_module(mod)
        out["modules"][mod] = "ok"
    except Exception as exc:  # noqa: BLE001
        out["modules"][mod] = f"{type(exc).__name__}: {str(exc)[:120]}"
json.dump(out, open(sys.argv[2], "w"), indent=0, sort_keys=True)
bad_s = {k: v for k, v in out["services"].items() if v != "ok"}
bad_m = {k: v for k, v in out["modules"].items() if v != "ok"}
print("Dienste ok:", len(out["services"]) - len(bad_s), "fehlerhaft:", len(bad_s))
print("Module ok:", len(out["modules"]) - len(bad_m), "fehlerhaft:", len(bad_m))
for k, v in list(bad_s.items())[:10] + list(bad_m.items())[:10]:
    print("  ", k, v)
