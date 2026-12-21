"""Group decks the engine is unsure about, to spot archetypes that have no rule yet.

find_new.py decks.txt [--min-size 3] [--similarity 0.6]
The file holds one deck code per line, or JSON lines with a "code" field.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from archetype_engine.deckcode import DeckCodeError, decode  # noqa: E402
from archetype_engine.engine import Detector, _bag  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("decks")
ap.add_argument("--min-size", type=int, default=3)
ap.add_argument("--similarity", type=float, default=0.6)
args = ap.parse_args()

det = Detector()
unsure, total, bad = {}, 0, 0
for line in open(args.decks, encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    code = json.loads(line)["code"] if line.startswith("{") else line
    total += 1
    try:
        res = det.detect(code)
    except DeckCodeError:
        bad += 1
        continue
    if res.needs_review and res.format == "standard":
        unsure[code] = (res, det.view(decode(code)))

groups = []
for code, (res, view) in unsure.items():
    bag = _bag(view)
    for group in groups:
        scores = [len(bag & other) / len(bag | other) for other in group["bags"]]
        if group["class"] == res.hero_class and sum(scores) / len(scores) >= args.similarity:
            break
    else:
        group = {"class": res.hero_class, "bags": [], "codes": [], "guesses": Counter(), "cards": Counter()}
        groups.append(group)
    group["bags"].append(bag)
    group["codes"].append(code)
    group["cards"].update(view.cards.keys())
    group["guesses"][res.archetype or "no answer"] += 1

print(f"{total} decks, {bad} unreadable, {len(unsure)} need review")
groups = sorted((g for g in groups if len(g["codes"]) >= args.min_size), key=lambda g: -len(g["codes"]))
for g in groups:
    core = [name for name, n in g["cards"].most_common() if n >= 0.8 * len(g["codes"])]
    print(f"\n{g['class']}: {len(g['codes'])} similar decks; engine says {dict(g['guesses'])}")
    print("  common cards:", ", ".join(core))
    print("  example:", g["codes"][0])
if not groups:
    print("no groups of similar decks among them")
