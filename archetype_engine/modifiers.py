"""Name parts that follow from the deck itself, not from its plan: "XL HL Exodia Mage" is the plan
"Exodia Mage" with 40 cards and no duplicates. They are computed, so rules only have to know the plan.

Described per format in data/formats.json, in the order they appear in a name:
  when        a rule condition, or {"legal_in": format} when every card, sideboard included, must be legal there
  rules_of    decks with this modifier are judged by the rules of another format
  unless      not used together with this modifier
  already_in  a plan starting with these words says the same, so the modifier is not repeated
"""
from __future__ import annotations

from .cards import DeckView
from .rules import match


class Modifiers:
    def __init__(self, formats: dict, legal: dict[str, set[str]]):
        self.specs = {fmt: spec.get("modifiers", []) for fmt, spec in formats.items()}
        self.legal = legal

    def of(self, view: DeckView) -> list[dict]:
        found: list[dict] = []
        for spec in self.specs.get(view.deck.format, ()):
            if any(spec.get("unless") == other["name"] for other in found):
                continue
            if "legal_in" in spec["when"]:
                known = not view.unknown and not view.unknown_sideboard
                holds = known and view.cards.keys() | view.sideboard <= self.legal[spec["when"]["legal_in"]]
            else:
                holds = match(spec["when"], view, {}) is not None
            if holds:
                found.append(spec)
        return found

    @staticmethod
    def rules_of(found: list[dict], fmt: str) -> str:
        return next((spec["rules_of"] for spec in found if "rules_of" in spec), fmt)

    @staticmethod
    def names(found: list[dict], plan: str) -> list[dict]:
        return [spec for spec in found if not plan.startswith(spec.get("already_in", "\0"))]
