"""Bring labelled decks up to current archetype names.

import_decks.py new.jsonl --out data/decks/more.jsonl     clean a new batch (code, class, archetype, recent, games)
import_decks.py data/decks/*.jsonl                        apply data/renames.json to existing files in place

The original label is kept in "was". Decks with a label that is only a class or a set of runes are dropped.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from archetype_engine.store import write_text  # noqa: E402

UNNAMED = re.compile(r"^([BFU]{1,4} )?(DK|Death Knight|Demon Hunter|Druid|Hunter|Mage|Paladin|Priest|Rogue|Shaman|Warlock|Warrior)$")


def current_name(archetype: str, renames: dict) -> str:
    if archetype in renames["names"]:
        return renames["names"][archetype]
    return re.sub(renames["drop_prefix"], "", archetype)  # runes in front of the name, as in "BUU Egg DK"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("decks", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, help="write everything here instead of changing the files")
    args = ap.parse_args()
    renames = json.loads((ROOT / "data/renames.json").read_text(encoding="utf-8"))
    result = {}
    for path in args.decks:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        kept, renamed = [], 0
        for row in rows:
            label = row.get("was", row["archetype"])
            if UNNAMED.match(label):
                continue
            name = current_name(label, renames)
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
