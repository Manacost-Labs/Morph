"""Card database lookups. Rules refer to cards by English name, never by dbfId,
so reprints and Core copies of a card behave the same."""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .deckcode import Deck
from .store import DATA


@dataclass(frozen=True)
class Card:
    id: int
    name: str
    name_ru: str
    cost: int
    type: str
    set: str
    classes: tuple[str, ...]
    keywords: frozenset[str]
    races: frozenset[str]
    school: str | None
    runes: tuple[int, int, int]
    legendary: bool = False


class CardDB:
    def __init__(self, path: Path = DATA / "cards.json"):
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.heroes = {int(k): v for k, v in raw["heroes"].items()}
        self.by_id: dict[int, Card] = {}
        for c in raw["cards"]:
            self.by_id[c["id"]] = Card(
                c["id"], c["name"], c["ru"], c["cost"], c["type"], c["set"], tuple(c["classes"]),
                frozenset(c["keywords"]), frozenset(c["races"]), c.get("school"), tuple(c.get("runes", (0, 0, 0))),
                c.get("legendary", False),
            )
        self.by_name = {c.name: c for c in self.by_id.values()}
        self.names = set(self.by_name)


class DeckView:
    """A deck resolved against the card database: unique cards by name, with copies."""

    def __init__(self, deck: Deck, db: CardDB):
        self.deck = deck
        self.cards: dict[str, Card] = {}
        self.copies: Counter[str] = Counter()
        self.unknown: list[int] = []
        for dbf, count in deck.cards:
            card = db.by_id.get(dbf)
            if card is None:
                self.unknown.append(dbf)
                continue
            self.cards.setdefault(card.name, card)
            self.copies[card.name] += count
        self.sideboard = {db.by_id[d].name for d, _, _ in deck.sideboard if d in db.by_id}
        self.unknown_sideboard = [d for d, _, _ in deck.sideboard if d not in db.by_id]
        self.hero_class = db.heroes.get(deck.hero) or self._class_from_cards()
        self.runes = tuple(max((c.runes[i] for c in self.cards.values()), default=0) for i in range(3))

    def _class_from_cards(self) -> str | None:
        votes = Counter(
            c.classes[0] for c in self.cards.values() if len(c.classes) == 1 and c.classes[0] != "NEUTRAL"
        )
        return votes.most_common(1)[0][0] if votes else None
