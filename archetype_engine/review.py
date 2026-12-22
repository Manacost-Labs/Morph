"""The review queue: uncertain decks waiting for `discover`, one JSON object per line."""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .cards import DeckView
from .corpus import bag

MAX_BYTES = 20 * 1024 * 1024
DECK_SIZES = range(30, 41)  # complete decks only: fragments and junk cannot reveal an archetype


def read_codes(path: Path | str) -> list[str]:
    """Deck codes, one per line, or JSON lines with a "code" field. Damaged lines are skipped."""
    codes, damaged = [], 0
    with open(path, encoding="utf-8", errors="replace") as lines:
        for line in map(str.strip, lines):
            if not line:
                continue
            if not line.startswith("{"):
                codes.append(line)
                continue
            try:
                codes.append(str(json.loads(line)["code"]))
            except (ValueError, KeyError):
                damaged += 1
    if damaged:
        print(f"{path}: skipped {damaged} damaged lines", file=sys.stderr)
    return codes


def identity(view: DeckView) -> tuple:
    """The same for every way of writing one deck as a code."""
    return view.deck.format, view.hero_class, bag(view)


class ReviewQueue:
    def __init__(self, path: Path, views, formats=("standard", "wild")):
        """`views` turns a code into a DeckView, or None when the code is unreadable."""
        self.path, self.views, self.formats = path, views, formats
        self.counts: Counter[str] = Counter()
        self._load()

    def _load(self) -> None:
        self.seen: set[int] = set()
        self.size = 0
        if self.path.exists():
            self.size = self.path.stat().st_size
            for view in map(self.views, read_codes(self.path)):
                if view:
                    self.seen.add(hash(identity(view)))

    def add(self, code: str, view: DeckView, guess: str | None) -> None:
        if view.deck.format not in self.formats or sum(view.copies.values()) + len(view.unknown) not in DECK_SIZES:
            return
        try:
            size = self.path.stat().st_size if self.path.exists() else 0
            if size < self.size:  # processed and removed or truncated by the operator
                self._load()
            key = hash(identity(view))
            if key in self.seen:
                return
            if size > MAX_BYTES:
                self.counts["queue_full"] += 1
                return
            row = {"code": code, "class": view.hero_class, "guess": guess,
                   "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            with self.path.open("ab+") as out:
                broken = False
                if size:
                    out.seek(-1, 2)
                    broken = out.read(1) != b"\n"  # finish a line cut short by a crash
                out.write((b"\n" if broken else b"") + json.dumps(row, ensure_ascii=False).encode() + b"\n")
            self.size = self.path.stat().st_size
            self.seen.add(key)
        except OSError as error:
            self.counts["queue_errors"] += 1
            print(f"queue: {error}", file=sys.stderr)
