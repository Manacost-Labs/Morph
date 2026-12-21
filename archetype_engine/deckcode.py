"""Hearthstone deck code decoding."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field

MAX_COPIES, MAX_CARDS = 30, 100  # far above any real deck; keeps hostile codes cheap
FORMATS = {1: "wild", 2: "standard", 3: "classic", 4: "twist"}


class DeckCodeError(ValueError):
    pass


@dataclass(frozen=True)
class Deck:
    format: str
    hero: int
    cards: tuple[tuple[int, int], ...]  # (dbfId, copies)
    sideboard: tuple[tuple[int, int, int], ...] = field(default=())  # (dbfId, copies, owner)


def _varints(raw: bytes):
    value = shift = 0
    for byte in raw:
        value |= (byte & 0x7F) << shift
        if byte & 0x80:
            shift += 7
            if shift > 35:
                raise DeckCodeError("number in deck code is too large")
        else:
            yield value
            value = shift = 0
    if shift:
        raise DeckCodeError("deck code is truncated")


def decode(code: str) -> Deck:
    code = code.strip()
    try:
        raw = base64.b64decode(code + "=" * (-len(code) % 4), validate=True)
    except (binascii.Error, ValueError) as error:
        raise DeckCodeError("deck code is not valid base64") from error
    numbers = _varints(raw)
    try:
        if next(numbers) != 0 or next(numbers) != 1:
            raise DeckCodeError("unknown deck code version")
        fmt = FORMATS.get(next(numbers))
        if fmt is None:
            raise DeckCodeError("unknown format")
        heroes = [next(numbers) for _ in range(next(numbers))]
        if len(heroes) != 1:
            raise DeckCodeError("expected exactly one hero")
        cards = []
        for copies in (1, 2, None):
            for _ in range(next(numbers)):
                dbf = next(numbers)
                cards.append((dbf, copies or next(numbers)))
                if len(cards) > MAX_CARDS:
                    raise DeckCodeError("impossible number of cards")
        sideboard = []
        if next(numbers, 0) == 1:
            for copies in (1, 2, None):
                for _ in range(next(numbers)):
                    dbf = next(numbers)
                    count = copies or next(numbers)
                    sideboard.append((dbf, count, next(numbers)))
    except StopIteration:
        raise DeckCodeError("deck code is truncated") from None
    if not cards:
        raise DeckCodeError("deck is empty")
    counts = [n for _, n in cards] + [n for _, n, _ in sideboard]
    if not all(1 <= n <= MAX_COPIES for n in counts) or sum(counts) > MAX_CARDS:
        raise DeckCodeError("impossible number of cards")
    return Deck(fmt, heroes[0], tuple(cards), tuple(sideboard))
