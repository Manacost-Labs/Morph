"""Known decks: what each archetype looks like, and how close a new deck is to it."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .cards import DeckView
from .deckcode import decode

RARE = 0.02  # a card is foreign to an archetype when at most this share of its decks play it


def bag(view: DeckView) -> frozenset:
    """Deck contents with copies, comparable across reprints. Unknown cards count as different."""
    known = {(name, i) for name, copies in view.copies.items() for i in range(copies)}
    return frozenset(known | {(dbf, 0) for dbf in view.unknown})


def similarity(a: frozenset, b: frozenset) -> float:
    common = len(a & b)
    return common / ((len(a) + len(b) - common) or 1)


@dataclass(frozen=True)
class KnownDeck:
    archetype: str
    view: DeckView
    bag: frozenset


class Corpus:
    def __init__(self):
        self.decks: dict[tuple[str, str], list[KnownDeck]] = defaultdict(list)
        self._profiles: dict[tuple, tuple[Counter, int]] = {}

    @classmethod
    def load(cls, folder: Path, view, only_class: str | None = None) -> Corpus:
        corpus = cls()
        for path in sorted(folder.glob("*.jsonl")):
            with path.open(encoding="utf-8") as lines:
                for line in lines:
                    row = json.loads(line)
                    if not only_class or row["class"] == only_class.upper():
                        corpus.add(view(decode(row["code"])), row["archetype"], row["class"])
        return corpus

    def add(self, view: DeckView, archetype: str, hero_class: str | None = None) -> None:
        key = (view.deck.format, hero_class or view.hero_class)
        self.decks[key].append(KnownDeck(archetype, view, bag(view)))
        self._profiles.pop((key, archetype), None)

    def profile(self, key, archetype: str) -> tuple[Counter, int]:
        """How many known decks of the archetype play each card, and how many decks there are."""
        cached = self._profiles.get((key, archetype))
        if cached is None:
            decks = [d for d in self.decks.get(key, ()) if d.archetype == archetype]
            cached = Counter(name for d in decks for name in {name for name, _ in d.bag}), len(decks)
            self._profiles[key, archetype] = cached
        return cached

    def closest(self, view: DeckView, key) -> dict[str, float]:
        """Best similarity to a known deck, per archetype."""
        mine, best = bag(view), {}
        for deck in self.decks.get(key, ()):
            score = similarity(mine, deck.bag)
            if score > best.get(deck.archetype, 0):
                best[deck.archetype] = score
        return best

    def foreign_cards(self, view: DeckView, key, archetype: str) -> list[str]:
        """Cards of this deck that the archetype has practically never played."""
        plays, total = self.profile(key, archetype)
        return [name for name in view.cards if plays[name] <= RARE * total]
