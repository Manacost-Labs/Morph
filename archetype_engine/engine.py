"""Archetype detection: hand-written rules first, similar known decks second, otherwise unknown."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .cards import CardDB, DeckView
from .corpus import Corpus
from .deckcode import Deck, decode
from .modifiers import Modifiers
from .rules import Rule, RuleSet, validate
from .store import Store

# Without a rule, a neighbour must share this much of the deck and beat the next archetype by the margin.
MIN_SIMILARITY = 0.70
MIN_MARGIN = 0.10

# Trust in a rule's answer. "Foreign" cards are ones the archetype has never been seen with: they reveal
# a brand-new archetype better than similarity alone (see tools/benchmark_adaptation.py).
MEDIUM = {"similarity": 0.70, "foreign": 2}
LOW = {"similarity": 0.50, "foreign": 4}


def _is_below(level: dict, similarity: float, foreign: int) -> bool:
    return similarity < level["similarity"] or foreign >= level["foreign"]


@dataclass
class Result:
    archetype: str | None
    archetype_ru: str | None
    hero_class: str | None
    format: str
    source: str  # rule | similar | unknown | outdated
    confidence: str = "none"  # high | medium | low | none
    needs_review: bool = True
    plan: str | None = None  # the archetype without modifiers
    modifiers: list[str] = field(default_factory=list)
    rule: str | None = None
    evidence: list[str] = field(default_factory=list)
    similarity: float | None = None
    foreign_cards: list[str] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)
    unknown_cards: list[int] = field(default_factory=list)
    outdated_cards: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class Detector:
    def __init__(self, store: Store | Path | None = None, similar: bool = True, only_class: str | None = None,
                 learned: bool = True, cards: Path | None = None):
        """`learned=False` leaves only the hand-written knowledge; `cards` tries another card file."""
        self.store = store = store if isinstance(store, Store) else Store(store)
        data = store.data
        self.db = CardDB(cards or data / "cards.json")
        self.rulesets: dict[tuple[str, str], RuleSet] = {}
        for path in sorted((data / "rules").glob("*/*.json")):
            if not only_class or path.stem == only_class.lower():
                ruleset = RuleSet(path, self.db)
                self.rulesets[ruleset.format, ruleset.hero_class] = ruleset
        self.legal: dict[str, set[str]] = {}
        self.rotated: dict[str, set[str]] = {}
        formats = store.read("formats.json")
        for fmt, spec in formats.items():
            rotated = self.rotated[fmt] = set(spec["rotated_sets"])
            self.legal[fmt] = {c.name for c in self.db.by_id.values() if c.set not in rotated} | set(spec["still_legal"])
        self.modifiers = Modifiers(formats, self.legal)
        self.names: dict[str, str] = {}
        for path in sorted((data / "names").glob("*.json")):
            self.names.update({name: entry["ru"] for name, entry in json.loads(path.read_text(encoding="utf-8")).items()})
        self.known = Corpus.load(data / "decks", self.view, self.key, only_class) if similar else Corpus()
        self.learned: set[str] = set()
        # Oldest first: each new archetype goes above the earlier ones, exactly as when it was checked.
        for name, entry in store.learned().items() if learned else ():
            if not only_class or entry["class"] == only_class.upper():
                self.learn(name, entry["ru"], (entry["format"], entry["class"]), entry["rules"], entry["decks"])

    def learn(self, archetype: str, name_ru: str, key: tuple[str, str], conditions: list[dict], codes: list[str]) -> None:
        """Teach the engine a confirmed archetype. Its rules replace earlier learned ones and go first:
        they were checked against every known deck of the class."""
        ruleset, prefix = self.rulesets[key], f"learned:{archetype}:"
        self.learned.add(archetype)
        for i, when in enumerate(conditions):
            validate(when, self.db, ruleset.groups, f"{prefix}{i + 1}")
        kept = [r for r in ruleset.rules if not r.id.startswith(prefix)]
        ruleset.rules = [Rule(f"{prefix}{i + 1}", archetype, when) for i, when in enumerate(conditions)] + kept
        self.names[archetype] = name_ru
        for code in codes:
            self.known.add(self.view_code(code), archetype, key)

    def archetypes(self) -> set[str]:
        """Every plan an answer can carry: named by a rule or taken from a similar known deck."""
        return ({rule.archetype for ruleset in self.rulesets.values() for rule in ruleset.rules}
                | {deck.archetype for decks in self.known.decks.values() for deck in decks})

    def view(self, deck: Deck) -> DeckView:
        return DeckView(deck, self.db)

    def view_code(self, code: str) -> DeckView:
        return self.view(decode(code))

    def detect(self, code: str) -> Result:
        return self.detect_view(self.view_code(code))

    def key(self, view: DeckView) -> tuple[str, str]:
        """Whose rules and known decks to use: a Wild deck of Standard cards is judged as a Standard one."""
        return self.modifiers.rules_of(self.modifiers.of(view), view.deck.format), view.hero_class

    def detect_view(self, view: DeckView) -> Result:
        found = self.modifiers.of(view)
        fmt = self.modifiers.rules_of(found, view.deck.format)
        result = self._decide(view, (fmt, view.hero_class))
        if result.archetype is None and fmt != view.deck.format:
            result = self._decide(view, (view.deck.format, view.hero_class))
        result.plan = result.archetype
        if result.plan:
            used = self.modifiers.names(found, result.plan)
            result.modifiers = [spec["name"] for spec in used]
            result.archetype = " ".join([*result.modifiers, result.plan])
            result.archetype_ru = self.names.get(result.archetype) or self._russian(used, result.plan)
        return result

    def _russian(self, used: list[dict], plan: str) -> str | None:
        name = self.names.get(plan)
        return " ".join([*(spec["ru"] for spec in used if spec["ru"]), name]) if name else None

    def _decide(self, view: DeckView, key: tuple[str, str]) -> Result:
        base = dict(hero_class=view.hero_class, format=view.deck.format, unknown_cards=view.unknown)
        legal = self.legal.get(view.deck.format)
        outdated = [name for name in [*view.cards, *sorted(view.sideboard - view.cards.keys())] if name not in legal] if legal else []
        if outdated:
            return Result(None, None, source="outdated", needs_review=False, outdated_cards=outdated, **base)
        ruleset = self.rulesets.get(key)
        hits = list(ruleset.matches(view)) if ruleset else []
        if hits:
            rule, evidence = hits[0]
            others = [r.archetype for r, _ in hits[1:] if r.archetype != rule.archetype]
            closest = self.known.closest(view, key)
            similarity = closest.get(rule.archetype, 0.0)
            newcomer = max(self.learned & set(closest), key=closest.get, default=None)
            if newcomer and newcomer != rule.archetype and closest[newcomer] >= max(MIN_SIMILARITY, similarity + MIN_MARGIN):
                # An older rule caught a deck that is plainly closer to a recently confirmed archetype.
                return self._similar(view, key, base)
            foreign = self.known.foreign_cards(view, key, rule.archetype)
            strange = len(foreign) + len(view.unknown)
            # A deck clearly closer to another archetype: the rule is still the better guess, but only just.
            rival = max(closest, key=closest.get, default=None)
            doubtful = rival is not None and rival != rule.archetype and closest[rival] >= similarity + MIN_MARGIN
            if doubtful:
                others.insert(0, rival)
            confidence = ("low" if doubtful or _is_below(LOW, similarity, strange)
                          else "medium" if _is_below(MEDIUM, similarity, strange) else "high")
            return Result(rule.archetype, self.names.get(rule.archetype), source="rule", rule=rule.id,
                          confidence=confidence, needs_review=confidence == "low", evidence=evidence,
                          similarity=round(similarity, 3), foreign_cards=foreign,
                          alternatives=list(dict.fromkeys(others))[:3], **base)
        return self._similar(view, key, base)

    def _similar(self, view: DeckView, key, base) -> Result:
        best = self.known.closest(view, key)
        top = sorted(best, key=best.get, reverse=True)[:4]
        margin = best[top[0]] - (best[top[1]] if len(top) > 1 else 0) if top else 0
        if top and best[top[0]] >= MIN_SIMILARITY and margin >= MIN_MARGIN:
            return Result(top[0], self.names.get(top[0]), source="similar", confidence="medium",
                          needs_review=False, similarity=round(best[top[0]], 3),
                          alternatives=top[1:], **base)
        return Result(None, None, source="unknown", similarity=round(best[top[0]], 3) if top else None,
                      alternatives=top[:3], **base)

