"""Command line: python3 -m archetype_engine <command> --help"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .deckcode import DeckCodeError
from .engine import Detector
from .review import read_codes
from .store import Store, write_json

PROPOSALS = Store().state / "proposals.json" if Store().state != Store().data else Path("proposals.json")


def detect(args) -> None:
    detector = Detector()
    for code in args.codes:
        print(json.dumps(detector.detect(code).to_dict(), ensure_ascii=False, indent=2))


def discover(args) -> None:
    from .knowledge import proposal
    from .learn import discover as find

    detector, codes = Detector(), read_codes(args.decks)
    items = [proposal(detector, found) for found in find(detector, codes, args.min_size)]
    print(f"{len(set(codes))} decks, {len(items)} groups look like a new archetype")
    for i, item in enumerate(items, 1):
        like = item["looks_like"] or "nothing known"
        print(f"\n{i}. {item['class']}: {len(item['decks'])} decks, {item['reason']}, closest to {like}"
              f"\n   suggested name: {item['suggested_ru']}"
              f"\n   common cards: {', '.join(item['core'][:12])}"
              f"\n   rules cover {item['covers']} of {len(item['decks'])}: {json.dumps(item['rules'], ensure_ascii=False)}"
              f"\n   example: {item['decks'][0]}")
    if items:
        write_json(args.out, items)
        print(f"\nsaved to {args.out}; confirm with: accept <number> --name \"X Druid\" --ru \"...\"")


def accept(args) -> None:
    from .knowledge import accept as learn

    items = json.loads(args.proposals.read_text(encoding="utf-8"))
    if not 1 <= args.number <= len(items):
        sys.exit(f"there are {len(items)} proposals")
    item = items[args.number - 1]
    result = learn(item, args.name, args.ru, force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def forget(args) -> None:
    from .knowledge import forget as drop

    drop(args.name)


def check(args) -> None:
    from .knowledge import check as inspect

    problems = inspect(codes=read_codes(args.decks) if args.decks else ())
    print(f"knowledge {Store().version()}: " + (f"{len(problems)} problems" if problems else "no problems"))
    for problem in problems:
        print(" -", problem)
    sys.exit(bool(problems))


def update_cards(args) -> None:
    from .update import update

    changes = update(en=args.en, ru=args.ru)
    print("\n".join(changes) or "cards have not changed")


def serve(args) -> None:
    from .server import serve as run

    run(args.host, args.port, args.queue)


def main() -> None:
    parser = argparse.ArgumentParser(prog="archetype_engine", description="Hearthstone archetype detection")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("detect", help="name decks by their codes")
    p.add_argument("codes", nargs="+")
    p.set_defaults(run=detect)

    p = commands.add_parser("discover", help="find new archetypes among unlabelled decks")
    p.add_argument("decks", help="file with deck codes, or the service's queue")
    p.add_argument("--min-size", type=int, default=4)
    p.add_argument("--out", type=Path, default=PROPOSALS)
    p.set_defaults(run=discover)

    p = commands.add_parser("accept", help="confirm a proposal and teach the engine")
    p.add_argument("number", type=int)
    p.add_argument("--name", required=True, help='English name, for example "Chef Druid"')
    p.add_argument("--ru", help="Russian name; by default the known or the suggested one")
    p.add_argument("--proposals", type=Path, default=PROPOSALS)
    p.add_argument("--force", action="store_true", help="accept even if known decks change their name")
    p.set_defaults(run=accept)

    p = commands.add_parser("forget", help="undo an accepted archetype")
    p.add_argument("name")
    p.set_defaults(run=forget)

    p = commands.add_parser("check", help="look for dead rules, missing names and a changed format")
    p.add_argument("--decks", help="fresh decks to compare the format with")
    p.set_defaults(run=check)

    p = commands.add_parser("update-cards", help="download current cards and show what the patch changed")
    p.add_argument("--en", type=Path, help="use this file instead of downloading")
    p.add_argument("--ru", type=Path)
    p.set_defaults(run=update_cards)

    p = commands.add_parser("serve", help="run the HTTP service")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--queue", type=Path, help="append uncertain decks to this file")
    p.set_defaults(run=serve)

    argv = sys.argv[1:]
    if argv and argv[0].startswith("AAE"):  # a bare deck code means detect
        argv = ["detect", *argv]
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (DeckCodeError, ValueError, OSError) as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
