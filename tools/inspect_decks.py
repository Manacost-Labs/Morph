"""Explore labelled decks of one class while writing rules.

inspect_decks.py ROGUE                      archetypes with deck counts
inspect_decks.py ROGUE "Mill Rogue"         cards typical for it and rare elsewhere in the class
inspect_decks.py ROGUE "A" --vs "B"         the same, compared with one other archetype
inspect_decks.py ROGUE --card "Aya, ..."    how archetypes split among decks with these cards (repeatable)
inspect_decks.py ROGUE --info "Aya, ..."    card details: keywords, races, cost
Add --format wild for Wild. Add --all to include old decks (default: recent only).
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from archetype_engine.deckcode import decode  # noqa: E402
from archetype_engine.engine import Detector  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("cls")
ap.add_argument("archetype", nargs="?")
ap.add_argument("--format", default="standard", choices=("standard", "wild"))
ap.add_argument("--vs")
ap.add_argument("--card", action="append", default=[])
ap.add_argument("--info")
ap.add_argument("--all", action="store_true")
ap.add_argument("--top", type=int, default=30)
args = ap.parse_args()
det = Detector(similar=False, only_class="none")
if args.info:
    sys.exit("\n".join(str(c) for c in det.db.by_id.values() if c.name == args.info) or "no such card")
rows, dates = [], defaultdict(set)
for line in (x for p in sorted((ROOT / "data/decks").glob("*.jsonl")) for x in open(p, encoding="utf-8")):
    r = json.loads(line)
    if r["class"] == args.cls.upper() and (args.all or r["recent"]):
        view = det.view(decode(r["code"]))
        if det.key(view)[0] != args.format:
            continue
        rows.append((r["archetype"], view))
        dates[r["archetype"]].update({r["month"]} if "month" in r else ())
if args.card:
    rows = [r for r in rows if all(c in r[1].cards for c in args.card)]
if not args.archetype:
    for name, n in Counter(a for a, _ in rows).most_common():
        print(f"{n:5}  {name}  ({min(dates[name])} .. {max(dates[name])})" if dates[name] else f"{n:5}  {name}")
    sys.exit()
mine = [v for a, v in rows if a == args.archetype]
other = [v for a, v in rows if a != args.archetype and (not args.vs or a == args.vs)]
print(f"{len(mine)} decks vs {len(other)} others; columns: share here, share there")


def table(title, inside, outside):
    print(title)
    diff = {k: inside[k] / max(1, len(mine)) - outside[k] / max(1, len(other)) for k in inside | outside}
    for k in sorted(diff, key=lambda k: -abs(diff[k]))[: args.top]:
        print(f"  {inside[k]/max(1,len(mine)):6.1%} {outside[k]/max(1,len(other)):6.1%}  {k}")


table("cards", Counter(n for v in mine for n in v.cards), Counter(n for v in other for n in v.cards))


def traits(v):
    out = {f"runes {v.runes}"} if any(v.runes) else set()
    count = Counter()
    for c in v.cards.values():
        count.update([f"keyword {k}" for k in c.keywords] + [f"race {r}" for r in c.races] + [f"type {c.type}"])
    return out | {f"{k} >= {n}" for k, m in count.items() for n in range(3, m + 1)}


args.top //= 2
table("traits (unique cards)", Counter(t for v in mine for t in traits(v)), Counter(t for v in other for t in traits(v)))
