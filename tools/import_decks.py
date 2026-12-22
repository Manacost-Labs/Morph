"""Bring labelled decks up to current archetype names.

import_decks.py new.jsonl --out data/decks/more.jsonl     clean a new batch (code, class, archetype, recent, games)
import_decks.py data/decks/*.jsonl                        apply data/renames.json to existing files in place

The original label is kept in "was". A label is stored as the plan alone: the engine
computes modifiers such as XL itself. Decks labelled only with a class are dropped.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from archetype_engine.engine import Detector  # noqa: E402
from archetype_engine.rules import match  # noqa: E402
from archetype_engine.store import write_text  # noqa: E402

CLASSES = "DK|DH|Death Knight|Demon Hunter|Druid|Hunter|Mage|Paladin|Priest|Rogue|Shaman|Warlock|Warrior|Neutral"
UNNAMED = re.compile(f"^({CLASSES})$")


def current_name(label: str, renames: dict) -> str:
    """The plan: without what the deck itself shows (runes, 40 cards, no duplicates) and under its current name."""
    if label in renames["names"]:
        return renames["names"][label]
    plan = re.sub(renames["drop_prefix"], "", label)
    for pattern, spelling in renames["spelling"]:
        plan = re.sub(pattern, spelling, plan)
    return renames["names"].get(plan, plan)


def redefined(name: str, code: str, renames: dict, detector: Detector) -> str:
    """The name such a deck has now, when the source kept both names but moved the line between them."""
    changes = [c for c in renames["redefined"] if name in c["was"]]
    if changes:
        view = detector.view_code(code)
        for change in changes:
            if detector.key(view) == (change["format"], change["class"]) and match(change["when"], view, {}) is not None:
                return change["now"]
    return name


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("decks", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, help="write everything here instead of changing the files")
    args = ap.parse_args()
    renames = json.loads((ROOT / "data/renames.json").read_text(encoding="utf-8"))
    detector, result = Detector(similar=False), {}
    for path in args.decks:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        kept, renamed = [], 0
        for row in rows:
            label = row.get("was", row["archetype"])
            name = redefined(current_name(label, renames), row["code"], renames, detector)
            if UNNAMED.match(name):
                continue
            row.pop("was", None)
            row["archetype"] = name
            if name != label:
                row["was"] = label
                renamed += 1
            kept.append(row)
        print(f"{path}: {len(kept)} decks, {renamed} renamed, {len(rows) - len(kept)} without a real name")
        result.setdefault(args.out or path, []).extend(kept)
    for path, rows in result.items():
        write_text(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


if __name__ == "__main__":
    main()
