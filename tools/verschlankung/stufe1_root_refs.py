"""Welche Dateien im Hauptordner, in tools/ und .github/workflows nennt nichts Verbleibendes mehr?

Kandidaten: Dateien direkt im Hauptordner, tools/*.py (ohne Unterordner mit eigenem Zweck) und Workflows.
Referenz = Dateiname (oder Name ohne Endung bei .py/.yml) kommt in einer verbleibenden Datei vor.
Fixpunkt: Verweise aus Kandidaten, die selbst wegfallen, zählen nicht.
"""
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROTECT = {"README.md", "LIESMICH.md", "LIESMICH_KOMPLETTPAKET.md", "BETRIEBSHANDBUCH_BUERO.md", "pyproject.toml",
           ".gitignore", "SECURITY.md", "LICENSE", "CHANGELOG.md", "CLAUDE.md", "AGENTS.md"}
cands = {}
for p in REPO.iterdir():
    if p.is_file() and p.name not in PROTECT and not p.name.startswith("."):
        cands[p.name] = p
for p in (REPO / "tools").glob("*.py"):
    cands["tools/" + p.name] = p
for p in (REPO / "tools").glob("*.json"):
    cands["tools/" + p.name] = p

others = []
for p in REPO.rglob("*"):
    if not p.is_file() or any(x in p.parts for x in ("__pycache__", ".git", "node_modules")):
        continue
    rel = str(p.relative_to(REPO))
    if rel in cands or p.name in cands and p.parent == REPO:
        continue
    if rel.startswith(("docs/verschlankung/", "tools/verschlankung/")) or rel == "docs/VERSCHLANKUNG_ANALYSE.md":
        continue
    if p.suffix.lower() in {".png", ".jpg", ".pdf", ".zip", ".whl", ".db", ".sqlite", ".gz", ".bz2", ".ico", ".woff", ".woff2", ".ttf"}:
        continue
    if p.stat().st_size > 3_000_000:
        continue
    others.append(p)

def keys(name):
    base = Path(name).name
    out = {base}
    if base.endswith((".py", ".yml")):
        out.add(base.rsplit(".", 1)[0])
    return out

key_of = {c: keys(c) for c in cands}
all_keys = sorted({k for ks in key_of.values() for k in ks}, key=len, reverse=True)
pat = re.compile(r"(?<![\w.-])(" + "|".join(map(re.escape, all_keys)) + r")(?![\w-])")

def refs_in(paths):
    found = {}
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for k in set(pat.findall(text)):
            found.setdefault(k, set()).add(str(p.relative_to(REPO)))
    return found

base_refs = refs_in(others)
cand_refs = {c: refs_in([p]) for c, p in cands.items()}
alive = {c for c in cands if any(k in base_refs for k in key_of[c])}
changed = True
while changed:
    changed = False
    for c in cands:
        if c in alive:
            continue
        for a in list(alive):
            if any(k in cand_refs[a] for k in key_of[c]) and a != c:
                alive.add(c); changed = True; break
dead = sorted(set(cands) - alive)
json.dump({"dead": dead, "alive": sorted(alive),
           "why_alive": {c: sorted({r for k in key_of[c] for r in base_refs.get(k, set())})[:5] for c in sorted(alive)}},
          open(sys.argv[1], "w"), indent=1)
print("Kandidaten", len(cands), "bleiben", len(alive), "entbehrlich", len(dead))
from collections import Counter
print("entbehrlich nach Art:", Counter(Path(d).suffix for d in dead))
print("bleiben (Auszug):", [a for a in sorted(alive) if "/" not in a][:60])
