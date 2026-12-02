"""Vorsichtige Neuberechnung von C1: Dienstanforderungen aus ALLEN verbleibenden Modulen, bis zum Fixpunkt.

Ein Dienst gilt als angefordert, wenn ein verbleibendes Modul seinen Namen als Attribut (x.name), als Zeichenkette
('name') oder in get/getattr/is_registered nennt – auch wenn es ein allgemeines Wort ist (lieber zu viel behalten).
Module eines angeforderten Dienstes und alles, was sie importieren, bleiben; deren Anforderungen zählen wieder mit.
"""
import ast
import json
import re
import sys
from collections import deque
from pathlib import Path

REPO = Path(sys.argv[1]).resolve()
AN = Path(sys.argv[2])
RESULT = Path(sys.argv[3])
sys.argv = [sys.argv[0], str(REPO), str(AN / "static.json")]
exec(open(REPO / "tools/verschlankung/graph.py").read().split("\nproduct = reach")[0])  # graph, modules, resolve
static = json.load(open(AN / "static.json"))
classes = json.load(open(AN / "classes.json"))
regs = json.load(open(AN / "registry.json"))["regs"]
names = set(regs)
CTX = "eagleeye_pro.core.app_context"

# Abhängigkeiten der Dienste vorsichtig: jeder Dienstname, der in der Registerzeile vorkommt
ctx_text = (REPO / "eagleeye_pro/core/app_context.py").read_text(encoding="utf-8")
reg_line = {}
for line in ctx_text.splitlines():
    m = re.search(r"registry\.register\('(\w+)'", line)
    if m:
        reg_line[m.group(1)] = line
deps = {n: {d for d in re.findall(r"'(\w+)'", line) if d in names and d != n} | set(re.findall(r"owner\.(\w+)", line)) & names
        for n, line in reg_line.items()}


def requests_of(module: str) -> set[str]:
    path = REPO / static[module]["path"]
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in names:
            out.add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in names:
            out.add(node.value)
    return out


# app_context selbst: nur Teile außerhalb der Registerzeilen und der reinen Namenslisten
ctx_tree = ast.parse(ctx_text)
ctx_req = set()
for fn in ast.walk(ctx_tree):
    if isinstance(fn, ast.FunctionDef) and fn.name in {"_bootstrap_defaults", "_attach_privacy_gate", "_initialize_database", "__getattr__", "__init__"}:
        for node in ast.walk(fn):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in names:
                ctx_req.add(node.value)
            if isinstance(node, ast.Attribute) and node.attr in names:
                ctx_req.add(node.attr)

keep = {m for m, c in classes.items() if c.startswith(("C2", "D"))}
live_services = set()
work_modules = deque(keep)
done_modules = set()
pending_services = deque(ctx_req)
while work_modules or pending_services:
    while work_modules:
        m = work_modules.popleft()
        if m in done_modules or m == CTX or m not in static:
            continue
        done_modules.add(m)
        for s in requests_of(m):
            pending_services.append(s)
        for n in graph.get(m, ()):
            if n in modules and n not in keep:
                keep.add(n)
                work_modules.append(n)
            elif n in modules and n not in done_modules:
                work_modules.append(n)
    while pending_services:
        s = pending_services.popleft()
        if s in live_services or s not in regs:
            continue
        live_services.add(s)
        pending_services.extend(deps.get(s, ()))
        for p in regs[s]["paths"]:
            for m in resolve(p.split(":")[0]):
                if m not in keep:
                    keep.add(m)
                    work_modules.append(m)
                elif m not in done_modules:
                    work_modules.append(m)

dead_services = sorted(names - live_services)
delete = sorted(m for m, c in classes.items() if m not in keep and c[0] in "ABC")
rescued = sorted(m for m, c in classes.items() if c.startswith("C1") and m in keep)
lines = sum(static[m]["lines"] for m in delete)
json.dump({"delete": delete, "dead_services": dead_services, "live_services": sorted(live_services), "rescued": rescued},
          open(RESULT, "w"), indent=1)
print(f"lebende Dienste {len(live_services)}, tote Dienste {len(dead_services)}")
print(f"zu löschende Module {len(delete)} ({lines} Zeilen); aus C1 gerettet {len(rescued)}")
from collections import Counter
print(Counter(classes[m][:2] for m in delete))
