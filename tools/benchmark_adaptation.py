"""How well does the engine cope with an archetype it has never seen?

Each archetype in turn is erased: its rules and known decks are removed. Half of the class's decks then
arrive without labels. We check whether the engine admits it does not know the hidden decks and whether
discovery finds them. A simulated editor then names every group that is mostly the hidden archetype, for up
to three rounds, and we measure how the engine does on the other half, which nobody has shown it.
"""
import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from archetype_engine.corpus import Corpus, KnownDeck, bag  # noqa: E402
from archetype_engine.engine import Detector  # noqa: E402
from archetype_engine.learn import discover, suggest_rules  # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--min-decks", type=int, default=20)
ap.add_argument("--format", default="standard", choices=("standard", "wild"))
ap.add_argument("--all", action="store_true", help="old decks too; archetypes changed names over time")
ap.add_argument("--verbose", action="store_true")
args = ap.parse_args()

det = Detector()
classes = defaultdict(list)
for line in (x for path in sorted((ROOT / "data/decks").glob("*.jsonl")) for x in open(path, encoding="utf-8")):
    row = json.loads(line)
    if not row["recent"] and not args.all:
        continue
    view = det.view_code(row["code"])
    if det.key(view)[0] != args.format:
        continue
    arrives = int(hashlib.md5(row["code"].encode()).hexdigest(), 16) % 2 == 0
    classes[row["class"]].append((row["archetype"], row["code"], view, arrives))

ROUNDS = 3
rows, false_alarms = [], 0
for cls, decks in sorted(classes.items()):
    key = (args.format, cls)
    ruleset, all_rules = det.rulesets[key], det.rulesets[key].rules
    known = [(a, KnownDeck(a, v, bag(v))) for a, _, v, arrives in decks if not arrives]
    unseen = [(a, code) for a, code, _, arrives in decks if not arrives]
    stream = [code for _, code, _, arrives in decks if arrives]
    label = {code: a for a, code, _, _ in decks}

    def setup(hidden):
        ruleset.rules = [r for r in all_rules if r.archetype != hidden]
        det.known = Corpus()
        det.learned = set()
        det.known.decks[key] = [d for a, d in known if a != hidden]

    setup(None)
    false_alarms += len(discover(det, stream))
    for hidden, n in Counter(a for a, *_ in decks).items():
        mine = [code for code in stream if label[code] == hidden]
        if n < args.min_decks or len(mine) < 4:
            continue
        setup(hidden)
        admits = sum(det.detect(c).needs_review for c in mine) / len(mine)
        before = {code: det.detect(code).plan for code in stream if label[code] != hidden}
        confirmed, history = [], []
        for _ in range(ROUNDS):
            new = [code for found in discover(det, stream) for code, _, _ in found.group.decks
                   if sum(label[c] == hidden for c, _, _ in found.group.decks) >= 0.7 * len(found.group.decks)]
            new = [code for code in new if code not in confirmed]
            if new:
                confirmed += new
                drafts = suggest_rules(det, key, hidden, [det.view_code(c) for c in confirmed])
                det.learn(hidden, hidden, key, [d.when for d in drafts], new)
            after = [det.detect(code) for a, code in unseen if a == hidden]
            history.append(sum(r.plan == hidden for r in after) / len(after))
        # Counted on decks nobody labelled for the engine, not on the ones the rules were checked against.
        before = {code: old for code, old in before.items() if code not in confirmed}
        harmed = sum(det.detect(code).plan == hidden and old == label[code] for code, old in before.items())
        rules = [r.when for r in ruleset.rules if r.id.startswith("learned:")]
        rows.append((hidden, len(mine), admits, bool(confirmed), history, harmed / max(1, len(before)), rules))
    ruleset.rules = all_rules

n = len(rows)
found = [r for r in rows if r[3]]
print(f"hidden archetypes: {n}")
print(f"decks the engine admits it is unsure about: {sum(r[2] for r in rows) / n:.0%}")
print(f"archetypes noticed by discovery:            {len(found) / n:.0%}")
print("unseen decks named correctly after round:   "
      + ", ".join(f"{i + 1}: {sum(r[4][i] for r in rows) / n:.0%}" for i in range(ROUNDS))
      + f"  (noticed ones: {sum(r[4][-1] for r in found) / max(1, len(found)):.0%})")
print(f"other archetypes' decks taken by mistake:   {sum(r[5] for r in rows) / n:.2%}")
print(f"false groups when nothing new arrived:      {false_alarms} over {len(classes)} classes")
if args.verbose:
    for name, size, admits, hit, history, harmed, rules in sorted(rows, key=lambda r: r[4][-1]):
        print(f"  {'found ' if hit else 'MISSED'} {name:26} decks {size:4} unsure {admits:4.0%} "
              f"named {' '.join(f'{h:4.0%}' for h in history)} harm {harmed:.1%} {json.dumps(rules, ensure_ascii=False)}")
