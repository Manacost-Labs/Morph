"""Archetype detection: hand-written rules first, similar known decks second, otherwise unknown."""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .cards import DATA, CardDB, DeckView
from .deckcode import Deck, decode
from .rules import RuleSet

# A neighbour must share this much of the deck, and beat the next archetype by the margin.
MIN_SIMILARITY = 0.70
MIN_MARGIN = 0.10

# A rule's answer is trusted by how close the deck is to known decks of that archetype.
# On held-out rare decks the rules were right 89% of the time above HIGH, 76% above MEDIUM, 48% below.
HIGH, MEDIUM = 0.70, 0.50


@dataclass
class Result:
    archetype: str | None
    archetype_ru: str | None
    hero_class: str | None
    format: str
    source: str  # rule | similar | unknown | outdated
    confidence: str = "none"  # high | medium | low | none
    needs_review: bool = True
    rule: str | None = None
    evidence: list[str] = field(default_factory=list)
    similarity: float | None = None
    alternatives: list[str] = field(default_factory=list)
    unknown_cards: list[int] = field(default_factory=list)
    outdated_cards: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class Detector:
    def __init__(self, data: Path = DATA, similar: bool = True, only_class: str | None = None):
        self.db = CardDB(data / "cards.json")
        self.rulesets: dict[tuple[str, str], RuleSet] = {}
        for path in sorted((data / "rules").glob("*/*.json")):
            if only_class and path.stem != only_class.lower():
                continue
            rs = RuleSet(path, self.db)
            self.rulesets[rs.format, rs.hero_class] = rs
        self.legal: dict[str, set[str]] = {}
        for fmt, spec in json.loads((data / "formats.json").read_text(encoding="utf-8")).items():
            rotated = set(spec["rotated_sets"])
            self.legal[fmt] = {c.name for c in self.db.by_id.values() if c.set not in rotated} | set(spec["still_legal"])
        self.names: dict[str, str] = {}
        for path in sorted((data / "names").glob("*.json")):
            for name, entry in json.loads(path.read_text(encoding="utf-8")).items():
                self.names[name] = entry["ru"]
        self.known: dict[tuple[str, str], list[tuple[str, frozenset]]] = defaultdict(list)
        if similar:
            for path in sorted((data / "decks").glob("*.jsonl")):
                with path.open(encoding="utf-8") as lines:
                    for line in lines:
                        row = json.loads(line)
                        view = self.view(decode(row["code"]))
                        if not (only_class and row["class"] != only_class.upper()):
                            self.known[view.deck.format, row["class"]].append((row["archetype"], _bag(view)))

    def view(self, deck: Deck) -> DeckView:
        return DeckView(deck, self.db)

    def detect(self, code: str) -> Result:
        return self.detect_view(self.view(decode(code)))

    def detect_view(self, view: DeckView) -> Result:
        key = (view.deck.format, view.hero_class)
        base = dict(hero_class=view.hero_class, format=view.deck.format, unknown_cards=view.unknown)
        legal = self.legal.get(view.deck.format)
        outdated = [name for name in view.cards if name not in legal] if legal else []
        if outdated:
            return Result(None, None, source="outdated", needs_review=False, outdated_cards=outdated, **base)
        ruleset = self.rulesets.get(key)
        hits = list(ruleset.matches(view)) if ruleset else []
        if hits:
            rule, evidence = hits[0]
            others = [r.archetype for r, _ in hits[1:] if r.archetype != rule.archetype]
            similarity = self._closest(view, key).get(rule.archetype, 0.0)
            confidence = "high" if similarity >= HIGH else "medium" if similarity >= MEDIUM else "low"
            return Result(rule.archetype, self.names.get(rule.archetype), source="rule", rule=rule.id,
                          confidence=confidence, needs_review=confidence == "low", evidence=evidence,
                          similarity=round(similarity, 3), alternatives=list(dict.fromkeys(others))[:3], **base)
        return self._similar(view, key, base)

    def _closest(self, view: DeckView, key) -> dict[str, float]:
        """Best similarity to a known deck, per archetype."""
        bag, best = _bag(view), {}
        for name, other in self.known.get(key, ()):
            score = len(bag & other) / len(bag | other)
            if score > best.get(name, 0):
                best[name] = score
        return best

    def _similar(self, view: DeckView, key, base) -> Result:
        best = self._closest(view, key)
        top = sorted(best, key=best.get, reverse=True)[:4]
        margin = best[top[0]] - (best[top[1]] if len(top) > 1 else 0) if top else 0
        if top and best[top[0]] >= MIN_SIMILARITY and margin >= MIN_MARGIN:
            return Result(top[0], self.names.get(top[0]), source="similar", confidence="medium",
                          needs_review=False, similarity=round(best[top[0]], 3),
                          alternatives=top[1:], **base)
        return Result(None, None, source="unknown", similarity=round(best[top[0]], 3) if top else None,
                      alternatives=top[:3], **base)


def _bag(view: DeckView) -> frozenset:
    return frozenset((name, i) for name, copies in view.copies.items() for i in range(copies))
