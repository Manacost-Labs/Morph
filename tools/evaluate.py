"""Score the rules against labelled decks.

evaluate.py [--class ROGUE] [--decks file.jsonl ...] [--errors 20] [--full]
--full also uses the similar-deck fallback, leaving out the deck being scored.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from archetype_engine.corpus import bag  # noqa: E402
from archetype_engine.deckcode import decode  # noqa: E402
from archetype_engine.engine import Detector  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--class", dest="cls")
ap.add_argument("--format", default="standard", choices=("standard", "wild"), help="whose rules to score")
ap.add_argument("--decks", nargs="+", type=Path, default=sorted((ROOT / "data/decks").glob("*.jsonl")))
ap.add_argument("--errors", type=int, default=0, help="print this many wrong decks")
ap.add_argument("--full", action="store_true")
args = ap.parse_args()

det = Detector(similar=args.full, only_class=args.cls)
rows = [json.loads(line) for path in args.decks for line in open(path, encoding="utf-8")]
rows = [r for r in rows if not args.cls or r["class"] == args.cls.upper()]
rows = [r for r in rows if det.key(det.view_code(r["code"]))[0] == args.format]
known = det.known.decks
stats, trust = defaultdict(Counter), defaultdict(Counter)
known = {key: list(decks) for key, decks in known.items()}
confusion, per_rule, wrong, recall = Counter(), defaultdict(Counter), [], defaultdict(Counter)
for r in rows:
    if args.full:
        key = (args.format, r["class"])
        mine = bag(det.view(decode(r["code"])))
        det.known.decks[key] = [k for k in known[key] if k.bag != mine]
    res = det.detect(r["code"])
    outcome = "ok" if res.plan == r["archetype"] else "none" if res.archetype is None else "wrong"
    if r["recent"]:
        recall[r["class"], r["archetype"]][outcome] += 1
        trust[res.confidence][outcome] += 1
    for scope in (r["class"], "TOTAL"):
        for when in ("recent", "all") if r["recent"] else ("all",):
            stats[scope][when, outcome] += 1
            stats[scope][when, "n"] += 1
            stats[scope][when, "games"] += r["games"]
            stats[scope][when, "games_ok"] += r["games"] * (outcome == "ok")
    if res.rule:
        per_rule[res.rule][outcome] += 1
    if outcome != "ok":
        confusion[r["archetype"], res.plan, res.rule, r["recent"]] += 1
        wrong.append((r, res))

print(f"{'class':12} {'recent':>7} {'ok':>7} {'wrong':>6} {'none':>6} {'by games':>9}   {'all':>6} {'ok':>7}")
for scope in sorted(stats, key=lambda s: (s == "TOTAL", s)):
    s = stats[scope]
    n, a, g = s["recent", "n"] or 1, s["all", "n"], s["recent", "games"] or 1
    print(f"{scope:12} {s['recent','n']:7} {s['recent','ok']/n:7.2%} {s['recent','wrong']:6} {s['recent','none']:6} "
          f"{s['recent','games_ok']/g:9.2%}   {a:6} {s['all','ok']/a:7.2%}")
macro = [c["ok"] / sum(c.values()) for c in recall.values()] or [0]
print(f"average over {len(macro)} recent archetypes, rare ones count as much as popular: {sum(macro) / len(macro):.2%}")
if args.full:
    print("\nconfidence on recent decks")
    for level in ("high", "medium", "low", "none"):
        c = trust[level]
        print(f"  {level:7} {sum(c.values()):6} decks, right {c['ok']}, wrong {c['wrong']}, no answer {c['none']}")
if args.cls:
    print("\nexpected -> got (rule) x count  [recent decks are the target]")
    for (want, got, rule, recent), n in sorted(confusion.items(), key=lambda kv: (-kv[0][3], -kv[1]))[:40]:
        print(f"  {'recent' if recent else 'old   '} {n:4}  {want} -> {got} ({rule})")
    print("\nrules (ok/wrong on all decks)")
    for hc, rs in det.rulesets.items():
        if hc == (args.format, args.cls.upper()):
            for rule in rs.rules:
                c = per_rule[rule.id]
                print(f"  {c['ok']:5} {c['wrong']:4}  {rule.id} -> {rule.archetype}")
wrong.sort(key=lambda w: (-w[0]["recent"], -w[0]["games"]))
for r, res in wrong[: args.errors]:
    view = det.view(decode(r["code"]))
    print(f"\n{r['archetype']} -> {res.plan} ({res.rule}) recent={r['recent']} games={r['games']}\n  {r['code']}\n  "
          + ", ".join(f"{n}x{c}" if c > 1 else n for n, c in view.copies.items()))
